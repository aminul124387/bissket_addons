from odoo import _, api, fields, models
from odoo.exceptions import UserError

TEACHER_STATUS = [
    ('present', 'Present'),
    ('late', 'Late'),
    ('half_day', 'Half Day'),
    ('absent', 'Absent'),
    ('leave', 'Leave'),
]


class MadrashaTeacherAttendance(models.Model):
    _name = 'madrasha.teacher.attendance'
    _description = 'Teacher Attendance Sheet'
    _inherit = ['mail.thread']
    _order = 'date desc'

    name = fields.Char(compute='_compute_name', store=True)
    date = fields.Date(required=True, default=fields.Date.context_today, index=True)
    state = fields.Selection([('draft', 'Draft'), ('done', 'Confirmed')], default='draft', required=True,
                             tracking=True)
    line_ids = fields.One2many('madrasha.teacher.attendance.line', 'sheet_id', string='Teachers')
    present_count = fields.Integer(compute='_compute_counts', store=True, string='Present')
    absent_count = fields.Integer(compute='_compute_counts', store=True, string='Absent')
    leave_count = fields.Integer(compute='_compute_counts', store=True, string='Leave')
    total_count = fields.Integer(compute='_compute_counts', store=True, string='Total')
    note = fields.Text()

    _date_uniq = models.Constraint('UNIQUE(date)', 'There is already a teacher attendance sheet for this date.')

    @api.depends('date')
    def _compute_name(self):
        for rec in self:
            rec.name = _('Teacher Attendance %s', rec.date) if rec.date else _('Teacher Attendance')

    @api.depends('line_ids.status')
    def _compute_counts(self):
        for rec in self:
            statuses = rec.line_ids.mapped('status')
            rec.total_count = len(statuses)
            rec.present_count = len([s for s in statuses if s in ('present', 'late', 'half_day')])
            rec.absent_count = statuses.count('absent')
            rec.leave_count = statuses.count('leave')

    @api.model_create_multi
    def create(self, vals_list):
        sheets = super().create(vals_list)
        sheets.filtered(lambda s: not s.line_ids).action_load_teachers()
        return sheets

    def action_load_teachers(self):
        for sheet in self:
            if sheet.state == 'done':
                raise UserError(_('%s is already confirmed.', sheet.name))
            teachers = self.env['madrasha.teacher'].search([('state', '!=', 'resigned')]) - sheet.line_ids.teacher_id
            sheet.line_ids = [(0, 0, {
                'teacher_id': t.id,
                'status': 'leave' if t.state == 'on_leave' else 'present',
            }) for t in teachers]

    def action_done(self):
        self.write({'state': 'done'})

    def action_draft(self):
        self.write({'state': 'draft'})


class MadrashaTeacherAttendanceLine(models.Model):
    _name = 'madrasha.teacher.attendance.line'
    _description = 'Teacher Attendance'
    _order = 'date desc, teacher_id'
    _rec_name = 'teacher_id'

    sheet_id = fields.Many2one('madrasha.teacher.attendance', required=True, ondelete='cascade', index=True)
    teacher_id = fields.Many2one('madrasha.teacher', string='Teacher', required=True, index=True)
    status = fields.Selection(TEACHER_STATUS, default='present', required=True)
    check_in = fields.Float(string='Check In', help='Time, e.g. 7.5 = 07:30')
    check_out = fields.Float(string='Check Out')
    worked_hours = fields.Float(compute='_compute_worked_hours', store=True)
    remark = fields.Char()
    date = fields.Date(related='sheet_id.date', store=True, index=True)
    state = fields.Selection(related='sheet_id.state', store=True)
    subject_ids = fields.Many2many(related='teacher_id.subject_ids', string='Subjects')

    _teacher_sheet_uniq = models.Constraint('UNIQUE(sheet_id, teacher_id)', 'A teacher is listed twice on a sheet.')

    @api.depends('check_in', 'check_out')
    def _compute_worked_hours(self):
        for rec in self:
            rec.worked_hours = max(rec.check_out - rec.check_in, 0.0) if rec.check_out else 0.0
