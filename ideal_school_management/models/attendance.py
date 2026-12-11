from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

STUDENT_STATUS = [
    ('present', 'Present'),
    ('late', 'Late'),
    ('absent', 'Absent'),
    ('leave', 'Leave'),
]


class IsmAttendanceSheet(models.Model):
    _name = 'ism.attendance.sheet'
    _description = 'Class Attendance Register'
    _inherit = ['mail.thread']
    _order = 'date desc, class_id, section_id'

    name = fields.Char(compute='_compute_name', store=True)
    date = fields.Date(required=True, default=fields.Date.context_today, index=True, tracking=True)
    class_id = fields.Many2one('ism.class', string='Class', required=True, index=True)
    section_id = fields.Many2one('ism.section', string='Section', domain="[('class_id', '=', class_id)]",
                                 index=True)
    subject_id = fields.Many2one('ism.subject', string='Subject / Period',
                                 help='Leave empty for the daily roll call.')
    teacher_id = fields.Many2one('ism.teacher', string='Teacher', default=lambda self: self.env['ism.teacher']._current())
    academic_year_id = fields.Many2one('ism.academic.year', string='Session',
                                       default=lambda self: self.env['ism.academic.year']._get_current())
    state = fields.Selection([('draft', 'Draft'), ('done', 'Confirmed')], default='draft', tracking=True,
                             required=True)
    line_ids = fields.One2many('ism.attendance.line', 'sheet_id', string='Students')
    total_count = fields.Integer(compute='_compute_counts', store=True, string='Total')
    present_count = fields.Integer(compute='_compute_counts', store=True, string='Present')
    late_count = fields.Integer(compute='_compute_counts', store=True, string='Late')
    absent_count = fields.Integer(compute='_compute_counts', store=True, string='Absent')
    leave_count = fields.Integer(compute='_compute_counts', store=True, string='Leave')
    attendance_rate = fields.Float(compute='_compute_counts', store=True, string='Attendance (%)',
                                   aggregator='avg')
    alert_sent = fields.Boolean(readonly=True, copy=False)

    @api.constrains('date', 'class_id', 'section_id', 'subject_id')
    def _check_unique_register(self):
        for rec in self:
            if self.search_count([
                ('id', '!=', rec.id), ('date', '=', rec.date), ('class_id', '=', rec.class_id.id),
                ('section_id', '=', rec.section_id.id), ('subject_id', '=', rec.subject_id.id),
            ]):
                raise ValidationError(_('A register already exists for %s.', rec.name))

    @api.depends('date', 'class_id', 'section_id', 'subject_id')
    def _compute_name(self):
        for rec in self:
            where = rec.section_id.display_name or rec.class_id.name or ''
            rec.name = '%s / %s / %s' % (rec.date or '', where, rec.subject_id.name or _('Roll Call'))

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
        students = self.env['ism.student'].search(domain)
        if self.subject_id:
            students = students.filtered(lambda s: s._takes_subject(self.subject_id))
        return students

    def action_load_students(self):
        for sheet in self:
            if sheet.state == 'done':
                raise UserError(_('The register %s is already confirmed.', sheet.name))
            new = sheet._get_students() - sheet.line_ids.student_id
            sheet.line_ids = [(0, 0, {'student_id': s.id, 'status': 'present'}) for s in new]

    def action_mark_all_present(self):
        self.line_ids.write({'status': 'present'})

    def action_done(self):
        for sheet in self:
            if not sheet.line_ids:
                raise UserError(_('The register %s has no students.', sheet.name))
        self.write({'state': 'done'})
        if self.env['ir.config_parameter'].sudo().get_param('ideal_school_management.absent_alert'):
            messages = self.filtered(lambda s: not s.subject_id)._send_absent_alerts()
            if messages.filtered(lambda m: m.state == 'pending'):
                return self.env['ism.whatsapp.message']._action_outbox(messages)
        return True

    def action_draft(self):
        self.write({'state': 'draft'})

    def _send_absent_alerts(self):
        messages = self.env['ism.whatsapp.message']
        template = self.env.ref('ideal_school_management.mail_template_absent_alert')
        for sheet in self.filtered(lambda s: s.state == 'done' and not s.alert_sent):
            for line in sheet.line_ids.filtered(lambda l: l.status == 'absent'):
                body = _('Dear Guardian, %(student)s (Roll %(roll)s, %(klass)s) is absent from school today, '
                         '%(date)s. Please inform the class teacher of the reason. - %(school)s',
                         student=line.student_id.name, roll=line.student_id.roll_no,
                         klass=sheet.section_id.display_name or sheet.class_id.name,
                         date=sheet.date.strftime('%d %b %Y'), school=line.student_id.company_id.name)
                sent, _mails = line.student_id._notify_guardians(body, 'attendance', record=line,
                                                                 email_template=template)
                messages |= sent
            sheet.alert_sent = True
        return messages

    def action_send_absent_alerts(self):
        self.filtered('alert_sent').write({'alert_sent': False})
        messages = self._send_absent_alerts()
        return self.env['ism.student']._notification_or_outbox(messages, _('Absent alerts processed.'))


class IsmAttendanceLine(models.Model):
    _name = 'ism.attendance.line'
    _description = 'Student Attendance'
    _order = 'date desc, class_id, roll_no'
    _rec_name = 'student_id'

    sheet_id = fields.Many2one('ism.attendance.sheet', required=True, ondelete='cascade', index=True)
    student_id = fields.Many2one('ism.student', string='Student', required=True, index=True)
    roll_no = fields.Integer(related='student_id.roll_no', store=True)
    status = fields.Selection(STUDENT_STATUS, default='present', required=True)
    remark = fields.Char()
    date = fields.Date(related='sheet_id.date', store=True, index=True)
    class_id = fields.Many2one(related='sheet_id.class_id', store=True, index=True)
    section_id = fields.Many2one(related='sheet_id.section_id', store=True, index=True)
    subject_id = fields.Many2one(related='sheet_id.subject_id', store=True)
    teacher_id = fields.Many2one(related='sheet_id.teacher_id', store=True)
    state = fields.Selection(related='sheet_id.state', store=True)
    present_value = fields.Float(compute='_compute_present_value', store=True, aggregator='avg',
                                 string='Present (%)')

    _student_sheet_uniq = models.Constraint('UNIQUE(sheet_id, student_id)', 'A student is listed twice in a register.')

    @api.depends('status')
    def _compute_present_value(self):
        for rec in self:
            rec.present_value = 100.0 if rec.status in ('present', 'late') else 0.0
