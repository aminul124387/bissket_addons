from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .school_config import SHIFTS

# Bangladeshi school week: Saturday to Thursday, Friday is the weekly holiday
WEEKDAYS = [('sat', 'Saturday'), ('sun', 'Sunday'), ('mon', 'Monday'), ('tue', 'Tuesday'),
            ('wed', 'Wednesday'), ('thu', 'Thursday'), ('fri', 'Friday')]
DAY_ORDER = {key: i for i, (key, _label) in enumerate(WEEKDAYS)}
# Python weekday() -> our key
PY_WEEKDAY = {5: 'sat', 6: 'sun', 0: 'mon', 1: 'tue', 2: 'wed', 3: 'thu', 4: 'fri'}


def float_to_time(value):
    hours = int(value)
    minutes = int(round((value - hours) * 60))
    suffix = 'AM' if hours < 12 else 'PM'
    return '%d:%02d %s' % ((hours - 1) % 12 + 1, minutes, suffix)


class IsmPeriod(models.Model):
    _name = 'ism.period'
    _description = 'Class Period'
    _order = 'shift, start_time'

    name = fields.Char(required=True, translate=True)
    shift = fields.Selection(SHIFTS, help='Leave empty if the period is used by every shift.')
    start_time = fields.Float(required=True, aggregator=False)
    end_time = fields.Float(required=True, aggregator=False)
    is_break = fields.Boolean(string='Break / Tiffin', help='No class is held in this period.')
    time_label = fields.Char(compute='_compute_time_label')
    active = fields.Boolean(default=True)

    @api.depends('start_time', 'end_time')
    def _compute_time_label(self):
        for rec in self:
            rec.time_label = '%s - %s' % (float_to_time(rec.start_time), float_to_time(rec.end_time))

    @api.depends('name', 'start_time', 'end_time')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s (%s)' % (rec.name, rec.time_label)

    @api.constrains('start_time', 'end_time')
    def _check_times(self):
        for rec in self:
            if not 0 <= rec.start_time < rec.end_time <= 24:
                raise ValidationError(_('Period %s must end after it starts.', rec.name))


class IsmRoutineLine(models.Model):
    _name = 'ism.routine.line'
    _description = 'Class Routine'
    _order = 'academic_year_id, section_id, day_sequence, start_time'

    academic_year_id = fields.Many2one('ism.academic.year', string='Session', required=True, index=True,
                                       default=lambda self: self.env['ism.academic.year']._get_current())
    section_id = fields.Many2one('ism.section', required=True, index=True, ondelete='cascade')
    class_id = fields.Many2one(related='section_id.class_id', store=True, index=True)
    shift = fields.Selection(related='section_id.shift', store=True)
    day = fields.Selection(WEEKDAYS, required=True, default='sat')
    day_sequence = fields.Integer(compute='_compute_day_sequence', store=True)
    period_id = fields.Many2one('ism.period', required=True, domain="[('is_break', '=', False)]")
    start_time = fields.Float(related='period_id.start_time', store=True, aggregator=False)
    end_time = fields.Float(related='period_id.end_time', store=True, aggregator=False)
    subject_id = fields.Many2one('ism.subject', required=True)
    teacher_id = fields.Many2one('ism.teacher', index=True)
    room = fields.Char()

    _section_slot_uniq = models.Constraint(
        'UNIQUE(academic_year_id, section_id, day, period_id)',
        'A section can have only one class in a period.')

    @api.depends('day')
    def _compute_day_sequence(self):
        for rec in self:
            rec.day_sequence = DAY_ORDER.get(rec.day, 99)

    @api.depends('section_id', 'day', 'period_id', 'subject_id')
    def _compute_display_name(self):
        days = dict(WEEKDAYS)
        for rec in self:
            rec.display_name = '%s %s, %s: %s' % (rec.section_id.display_name or '', days.get(rec.day, ''),
                                                 rec.period_id.name or '', rec.subject_id.name or '')

    @api.onchange('subject_id')
    def _onchange_subject_id(self):
        if self.subject_id and not self.teacher_id and len(self.subject_id.teacher_ids) == 1:
            self.teacher_id = self.subject_id.teacher_ids

    @api.constrains('teacher_id', 'day', 'period_id', 'academic_year_id', 'room')
    def _check_clashes(self):
        """A teacher (or a room) cannot be in two classes at the same time, even across shifts."""
        for rec in self:
            base = [('id', '!=', rec.id), ('academic_year_id', '=', rec.academic_year_id.id), ('day', '=', rec.day),
                    ('start_time', '<', rec.end_time), ('end_time', '>', rec.start_time)]
            if rec.teacher_id:
                clash = self.search(base + [('teacher_id', '=', rec.teacher_id.id)], limit=1)
                if clash:
                    raise ValidationError(_(
                        '%(teacher)s already teaches %(other)s at this time on %(day)s.',
                        teacher=rec.teacher_id.name, other=clash.section_id.display_name,
                        day=dict(WEEKDAYS)[rec.day]))
            if rec.room:
                clash = self.search(base + [('room', '=ilike', rec.room.strip())], limit=1)
                if clash:
                    raise ValidationError(_('Room %(room)s is already used by %(other)s at this time on %(day)s.',
                                            room=rec.room, other=clash.section_id.display_name,
                                            day=dict(WEEKDAYS)[rec.day]))

    @api.model
    def _grid(self, lines):
        """Rows per day, columns per period, for the printed routine and the parent portal.

        :return: dict(periods=[ism.period], days=[(key, label)], cells={(day, period_id): [lines]})
        """
        periods = lines.period_id
        shifts = set(lines.mapped('shift')) | {False}
        periods |= self.env['ism.period'].search([('is_break', '=', True), ('shift', 'in', list(shifts))])
        periods = periods.sorted(lambda p: (p.start_time, p.id))
        cells = {}
        for line in lines:
            cells.setdefault((line.day, line.period_id.id), []).append(line)
        used_days = set(lines.mapped('day'))
        days = [d for d in WEEKDAYS if d[0] in used_days or d[0] != 'fri']
        return {'periods': periods, 'days': days, 'cells': cells}

    @api.model
    def _today_key(self, date=None):
        return PY_WEEKDAY[(date or fields.Date.context_today(self)).weekday()]


class IsmSection(models.Model):
    _inherit = 'ism.section'

    routine_line_ids = fields.One2many('ism.routine.line', 'section_id', string='Class Routine')
    routine_count = fields.Integer(compute='_compute_routine_count')

    def _compute_routine_count(self):
        year = self.env['ism.academic.year']._get_current()
        data = self.env['ism.routine.line']._read_group(
            [('section_id', 'in', self.ids), ('academic_year_id', '=', year.id)], ['section_id'], ['__count'])
        counts = {section.id: count for section, count in data}
        for rec in self:
            rec.routine_count = counts.get(rec.id, 0)

    def _current_routine(self):
        year = self.env['ism.academic.year']._get_current()
        return self.routine_line_ids.filtered(lambda l: l.academic_year_id == year)

    def action_view_routine(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Routine: %s', self.display_name),
            'res_model': 'ism.routine.line', 'view_mode': 'list,kanban',
            'domain': [('section_id', '=', self.id)],
            'context': {'default_section_id': self.id, 'search_default_current_year': 1},
        }

    def action_print_routine(self):
        return self.env.ref('ideal_school_management.action_report_section_routine').report_action(self)


class IsmTeacher(models.Model):
    _inherit = 'ism.teacher'

    routine_line_ids = fields.One2many('ism.routine.line', 'teacher_id', string='Classes')
    weekly_class_count = fields.Integer(compute='_compute_weekly_class_count', string='Classes / Week')

    def _compute_weekly_class_count(self):
        year = self.env['ism.academic.year']._get_current()
        data = self.env['ism.routine.line']._read_group(
            [('teacher_id', 'in', self.ids), ('academic_year_id', '=', year.id)], ['teacher_id'], ['__count'])
        counts = {teacher.id: count for teacher, count in data}
        for rec in self:
            rec.weekly_class_count = counts.get(rec.id, 0)

    def _current_routine(self):
        year = self.env['ism.academic.year']._get_current()
        return self.routine_line_ids.filtered(lambda l: l.academic_year_id == year)

    def action_view_routine(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Routine: %s', self.name),
            'res_model': 'ism.routine.line', 'view_mode': 'list,kanban',
            'domain': [('teacher_id', '=', self.id)],
            'context': {'search_default_current_year': 1, 'search_default_group_day': 1},
        }

    def action_print_routine(self):
        return self.env.ref('ideal_school_management.action_report_teacher_routine').report_action(self)
