from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

LEAVE_REASONS = [
    ('sick', 'Sickness'),
    ('family', 'Family Matter'),
    ('religious', 'Religious Occasion'),
    ('travel', 'Travel'),
    ('other', 'Other'),
]


class IsmLeaveRequest(models.Model):
    _name = 'ism.leave.request'
    _description = 'Student Leave Application'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_from desc, id desc'

    name = fields.Char(string='Reference', readonly=True, copy=False, default='New')
    student_id = fields.Many2one('ism.student', required=True, index=True, tracking=True,
                                 domain=[('state', '=', 'active')])
    guardian_id = fields.Many2one('ism.guardian', string='Applied By (Guardian)',
                                  domain="[('student_ids', 'in', student_id)]")
    class_id = fields.Many2one(related='student_id.class_id', store=True, index=True)
    section_id = fields.Many2one(related='student_id.section_id', store=True, index=True)
    class_teacher_id = fields.Many2one('ism.teacher', compute='_compute_class_teacher', store=True)
    date_from = fields.Date(string='From', required=True, default=fields.Date.context_today, tracking=True)
    date_to = fields.Date(string='To', required=True, default=fields.Date.context_today, tracking=True)
    days = fields.Integer(compute='_compute_days', store=True, string='Days')
    reason = fields.Selection(LEAVE_REASONS, required=True, default='sick')
    note = fields.Text(string='Details')
    attachment_ids = fields.Many2many('ir.attachment', string='Documents',
                                      help="E.g. a doctor's certificate.")
    source = fields.Selection([('office', 'School Office'), ('portal', 'Parent Portal')], default='office',
                              required=True, readonly=True)
    state = fields.Selection([('submitted', 'Waiting Approval'), ('approved', 'Approved'),
                              ('rejected', 'Rejected'), ('cancelled', 'Cancelled')],
                             default='submitted', required=True, tracking=True)
    decided_by = fields.Many2one('res.users', readonly=True, copy=False)
    decision_note = fields.Char(string='Remark', tracking=True)
    company_id = fields.Many2one(related='student_id.company_id', store=True)

    @api.depends('student_id.section_id.teacher_id', 'student_id.class_id.class_teacher_id')
    def _compute_class_teacher(self):
        for rec in self:
            rec.class_teacher_id = rec.student_id.section_id.teacher_id or rec.student_id.class_id.class_teacher_id

    @api.depends('date_from', 'date_to')
    def _compute_days(self):
        for rec in self:
            rec.days = (rec.date_to - rec.date_from).days + 1 if rec.date_from and rec.date_to else 0

    @api.constrains('date_from', 'date_to', 'student_id', 'state')
    def _check_dates(self):
        for rec in self:
            if rec.date_to < rec.date_from:
                raise ValidationError(_('The leave must end on or after its first day.'))
            if rec.days > 60:
                raise ValidationError(_('A leave application can cover at most 60 days.'))
            if rec.state in ('submitted', 'approved') and self.search_count([
                    ('id', '!=', rec.id), ('student_id', '=', rec.student_id.id),
                    ('state', 'in', ('submitted', 'approved')),
                    ('date_from', '<=', rec.date_to), ('date_to', '>=', rec.date_from)]):
                raise ValidationError(_('%s already has a leave application for these days.', rec.student_id.name))

    @api.onchange('student_id')
    def _onchange_student_id(self):
        if self.student_id and self.guardian_id not in self.student_id.guardian_ids:
            self.guardian_id = self.student_id._guardians_to_notify()

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('ism.leave.request') or 'New'
        records = super().create(vals_list)
        for rec in records:
            teacher_user = rec.class_teacher_id.user_id
            if teacher_user:
                rec.activity_schedule('mail.mail_activity_data_todo', user_id=teacher_user.id,
                                      summary=_('Leave application of %s', rec.student_id.name))
        return records

    # ------------------------------------------------------------------
    # Decisions
    # ------------------------------------------------------------------
    def _check_can_decide(self):
        if self.env.user.has_group('ideal_school_management.group_school_office'):
            return
        teacher = self.env['ism.teacher']._current()
        for rec in self:
            if not teacher or teacher != rec.class_teacher_id:
                raise UserError(_('Only the class teacher of %(student)s or the school office can decide '
                                  'this leave application.', student=rec.student_id.name))

    def action_approve(self):
        self._check_can_decide()
        for rec in self:
            if rec.state != 'submitted':
                raise UserError(_('%s is not waiting for approval.', rec.name))
        self.write({'state': 'approved', 'decided_by': self.env.uid})
        self._apply_to_attendance()
        self.activity_feedback(['mail.mail_activity_data_todo'])
        return self._notify_decision()

    def action_reject(self):
        self._check_can_decide()
        for rec in self:
            if rec.state != 'submitted':
                raise UserError(_('%s is not waiting for approval.', rec.name))
            if not rec.decision_note:
                raise UserError(_('Write a remark explaining why leave %s is rejected.', rec.name))
        self.write({'state': 'rejected', 'decided_by': self.env.uid})
        self.activity_unlink(['mail.mail_activity_data_todo'])
        return self._notify_decision()

    def action_cancel(self):
        for rec in self:
            if rec.state == 'approved':
                rec._revert_attendance()
        self.write({'state': 'cancelled'})
        self.activity_unlink(['mail.mail_activity_data_todo'])

    def action_reset(self):
        self.filtered(lambda r: r.state in ('rejected', 'cancelled')).write(
            {'state': 'submitted', 'decided_by': False})

    def _attendance_lines(self):
        self.ensure_one()
        # registers are taken by staff; the leave owner must not need attendance rights
        return self.env['ism.attendance.line'].sudo().search([
            ('student_id', '=', self.student_id.id), ('date', '>=', self.date_from), ('date', '<=', self.date_to)])

    def _apply_to_attendance(self):
        """Existing registers: an absent (or not yet taken) mark becomes Leave. Later registers pick it up on load."""
        for rec in self:
            lines = rec._attendance_lines().filtered(
                lambda l: l.status == 'absent' or (l.state == 'draft' and l.status == 'present'))
            lines.write({'status': 'leave', 'remark': _('Leave %s', rec.name)})

    def _revert_attendance(self):
        for rec in self:
            lines = rec._attendance_lines().filtered(lambda l: l.status == 'leave' and l.remark == _('Leave %s', rec.name))
            lines.write({'status': 'absent', 'remark': False})

    def _notify_decision(self):
        messages = self.env['ism.whatsapp.message']
        for rec in self:
            period = rec.date_from.strftime('%d %b %Y')
            if rec.days > 1:
                period += ' - ' + rec.date_to.strftime('%d %b %Y')
            if rec.state == 'approved':
                body = _('Dear Guardian, the leave of %(student)s for %(period)s is approved. - %(school)s',
                         student=rec.student_id.name, period=period, school=rec.company_id.name)
            else:
                body = _('Dear Guardian, the leave application of %(student)s for %(period)s is not approved: '
                         '%(note)s - %(school)s', student=rec.student_id.name, period=period,
                         note=rec.decision_note or '', school=rec.company_id.name)
            sent, _mails = rec.student_id.sudo()._notify_guardians(body, 'leave', record=rec, email=False)
            messages |= sent
        if messages.filtered(lambda m: m.state == 'pending'):
            return self.env['ism.whatsapp.message']._action_outbox(messages)
        return True

    @api.model
    def _approved_on(self, students, date):
        """Students with approved leave on this day (used when a register is loaded)."""
        return self.sudo().search([('student_id', 'in', students.ids), ('state', '=', 'approved'),
                                   ('date_from', '<=', date), ('date_to', '>=', date)])


class IsmAttendanceSheet(models.Model):
    _inherit = 'ism.attendance.sheet'

    def action_load_students(self):
        res = super().action_load_students()
        Leave = self.env['ism.leave.request']
        for sheet in self:
            leaves = Leave._approved_on(sheet.line_ids.student_id, sheet.date)
            for leave in leaves:
                sheet.line_ids.filtered(lambda l: l.student_id == leave.student_id and l.status == 'present').write(
                    {'status': 'leave', 'remark': _('Leave %s', leave.name)})
        return res


class IsmStudent(models.Model):
    _inherit = 'ism.student'

    leave_request_ids = fields.One2many('ism.leave.request', 'student_id', string='Leave Applications')
    leave_days = fields.Integer(compute='_compute_leave_days', string='Leave Days (Session)')

    def _compute_leave_days(self):
        for rec in self:
            year = rec.academic_year_id
            leaves = rec.leave_request_ids.filtered(lambda l: l.state == 'approved')
            if year and year.date_start and year.date_end:
                leaves = leaves.filtered(lambda l: l.date_to >= year.date_start and l.date_from <= year.date_end)
            rec.leave_days = sum(leaves.mapped('days'))

    def action_view_leaves(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Leave Applications'), 'res_model': 'ism.leave.request',
                'view_mode': 'list,kanban,form', 'domain': [('student_id', '=', self.id)],
                'context': {'default_student_id': self.id}}
