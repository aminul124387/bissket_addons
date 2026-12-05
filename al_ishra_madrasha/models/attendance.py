from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .madrasha_config import SESSIONS

STUDENT_STATUS = [
    ('present', 'Present'),
    ('late', 'Late'),
    ('absent', 'Absent'),
    ('leave', 'Leave'),
]


class MadrashaAttendanceSheet(models.Model):
    _name = 'madrasha.attendance.sheet'
    _description = 'Class Attendance Register'
    _inherit = ['mail.thread']
    _order = 'date desc, class_id'

    name = fields.Char(compute='_compute_name', store=True)
    date = fields.Date(required=True, default=fields.Date.context_today, index=True, tracking=True)
    class_id = fields.Many2one('madrasha.class', string='Class', required=True, index=True)
    section_id = fields.Many2one('madrasha.section', string='Section', domain="[('class_id', '=', class_id)]")
    student_type_id = fields.Many2one(related='class_id.student_type_id', store=True, string='Student Type')
    subject_id = fields.Many2one('madrasha.subject', string='Subject',
                                 help='Leave empty for a daily (whole day) register.')
    session = fields.Selection(SESSIONS, default='morning', required=True)
    teacher_id = fields.Many2one(
        'madrasha.teacher', string='Teacher',
        default=lambda self: self.env['madrasha.teacher'].search([('user_id', '=', self.env.uid)], limit=1))
    topic = fields.Char(string='Lesson / Topic')
    academic_year_id = fields.Many2one('madrasha.academic.year',
                                       default=lambda self: self.env['madrasha.academic.year']._get_current())
    state = fields.Selection([('draft', 'Draft'), ('done', 'Taken')], default='draft', tracking=True,
                             required=True)
    line_ids = fields.One2many('madrasha.attendance.line', 'sheet_id', string='Students')
    total_count = fields.Integer(compute='_compute_counts', store=True, string='Total')
    present_count = fields.Integer(compute='_compute_counts', store=True, string='Present')
    late_count = fields.Integer(compute='_compute_counts', store=True, string='Late')
    absent_count = fields.Integer(compute='_compute_counts', store=True, string='Absent')
    leave_count = fields.Integer(compute='_compute_counts', store=True, string='Leave')
    attendance_rate = fields.Float(compute='_compute_counts', store=True, string='Attendance (%)',
                                   aggregator='avg')

    @api.constrains('date', 'class_id', 'section_id', 'subject_id', 'session')
    def _check_unique_register(self):
        for rec in self:
            if self.search_count([
                ('id', '!=', rec.id), ('date', '=', rec.date), ('class_id', '=', rec.class_id.id),
                ('section_id', '=', rec.section_id.id), ('subject_id', '=', rec.subject_id.id),
                ('session', '=', rec.session),
            ]):
                raise ValidationError(_('A register already exists for %s.', rec.name))

    @api.depends('date', 'class_id', 'section_id', 'subject_id')
    def _compute_name(self):
        for rec in self:
            parts = [rec.section_id.display_name or rec.class_id.name or '', rec.subject_id.name or _('Daily')]
            rec.name = '%s / %s / %s' % (rec.date or '', parts[0], parts[1])

    @api.depends('line_ids.status')
    def _compute_counts(self):
        for rec in self:
            statuses = rec.line_ids.mapped('status')
            rec.total_count = len(statuses)
            rec.present_count = statuses.count('present')
            rec.late_count = statuses.count('late')
            rec.absent_count = statuses.count('absent')
            rec.leave_count = statuses.count('leave')
            rec.attendance_rate = round((rec.present_count + rec.late_count) * 100.0 / len(statuses), 1) \
                if statuses else 0.0

    @api.onchange('class_id')
    def _onchange_class_id(self):
        if self.section_id.class_id != self.class_id:
            self.section_id = False
        if self.class_id and self.subject_id and self.subject_id not in self.class_id.subject_ids:
            self.subject_id = False

    @api.model_create_multi
    def create(self, vals_list):
        sheets = super().create(vals_list)
        sheets.filtered(lambda s: not s.line_ids).action_load_students()
        return sheets

    def _get_students(self):
        self.ensure_one()
        domain = [('class_id', '=', self.class_id.id), ('state', '=', 'active')]
        if self.section_id:
            domain.append(('section_id', '=', self.section_id.id))
        return self.env['madrasha.student'].search(domain)

    def action_load_students(self):
        for sheet in self:
            if sheet.state == 'done':
                raise UserError(_('The register %s is already taken.', sheet.name))
            existing = sheet.line_ids.student_id
            new = sheet._get_students() - existing
            sheet.line_ids = [(0, 0, {'student_id': s.id, 'status': 'present'}) for s in new]

    def action_mark_all_present(self):
        self.line_ids.write({'status': 'present'})

    def action_done(self):
        for sheet in self:
            if not sheet.line_ids:
                raise UserError(_('The register %s has no students.', sheet.name))
        self.write({'state': 'done'})

    def action_draft(self):
        self.write({'state': 'draft'})


class MadrashaAttendanceLine(models.Model):
    _name = 'madrasha.attendance.line'
    _description = 'Student Attendance'
    _order = 'date desc, class_id, roll_no'
    _rec_name = 'student_id'

    sheet_id = fields.Many2one('madrasha.attendance.sheet', required=True, ondelete='cascade', index=True)
    student_id = fields.Many2one('madrasha.student', string='Student', required=True, index=True)
    roll_no = fields.Integer(related='student_id.roll_no', store=True)
    status = fields.Selection(STUDENT_STATUS, default='present', required=True)
    remark = fields.Char()
    date = fields.Date(related='sheet_id.date', store=True, index=True)
    class_id = fields.Many2one(related='sheet_id.class_id', store=True, index=True)
    section_id = fields.Many2one(related='sheet_id.section_id', store=True)
    student_type_id = fields.Many2one(related='sheet_id.student_type_id', store=True, index=True)
    subject_id = fields.Many2one(related='sheet_id.subject_id', store=True, index=True)
    session = fields.Selection(related='sheet_id.session', store=True)
    teacher_id = fields.Many2one(related='sheet_id.teacher_id', store=True)
    state = fields.Selection(related='sheet_id.state', store=True)
    present_value = fields.Float(compute='_compute_present_value', store=True, aggregator='avg',
                                 string='Present (%)')

    _student_sheet_uniq = models.Constraint('UNIQUE(sheet_id, student_id)', 'A student is listed twice in a register.')

    @api.depends('status')
    def _compute_present_value(self):
        for rec in self:
            rec.present_value = 100.0 if rec.status in ('present', 'late') else 0.0
