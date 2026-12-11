from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class IsmHomework(models.Model):
    _name = 'ism.homework'
    _description = 'Homework'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'due_date desc, id desc'

    name = fields.Char(string='Title', required=True, tracking=True)
    class_id = fields.Many2one('ism.class', string='Class', required=True, index=True)
    section_id = fields.Many2one('ism.section', string='Section', domain="[('class_id', '=', class_id)]",
                                 index=True)
    subject_id = fields.Many2one('ism.subject', string='Subject', required=True,
                                 domain="[('class_ids', 'in', class_id)]")
    teacher_id = fields.Many2one('ism.teacher', string='Teacher', required=True, index=True,
                                 default=lambda self: self.env['ism.teacher']._current())
    assign_date = fields.Date(default=fields.Date.context_today, required=True)
    due_date = fields.Date(required=True, tracking=True)
    description = fields.Html(string='Instructions')
    attachment_ids = fields.Many2many('ir.attachment', string='Attachments')
    max_marks = fields.Float(default=10)
    submission_mode = fields.Selection([
        ('class', 'Submit in Class'),
        ('portal', 'Upload in Parent Portal'),
    ], default='class', required=True)
    notify_guardians = fields.Boolean(string='Notify Guardians', default=True,
                                      help='Send the homework to guardians by WhatsApp when it is assigned.')
    state = fields.Selection([
        ('draft', 'Draft'),
        ('assigned', 'Assigned'),
        ('closed', 'Closed'),
    ], default='draft', required=True, tracking=True, index=True)
    submission_ids = fields.One2many('ism.homework.submission', 'homework_id', string='Submissions')
    total_count = fields.Integer(compute='_compute_counts', store=True, string='Students')
    submitted_count = fields.Integer(compute='_compute_counts', store=True, string='Submitted')
    pending_count = fields.Integer(compute='_compute_counts', store=True, string='Pending')
    checked_count = fields.Integer(compute='_compute_counts', store=True, string='Checked')
    submission_rate = fields.Float(compute='_compute_counts', store=True, string='Submitted (%)', aggregator='avg')
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)

    @api.constrains('assign_date', 'due_date')
    def _check_dates(self):
        for rec in self:
            if rec.due_date < rec.assign_date:
                raise ValidationError(_('The due date of "%s" is before the assign date.', rec.name))

    @api.depends('submission_ids.status')
    def _compute_counts(self):
        for rec in self:
            statuses = rec.submission_ids.mapped('status')
            rec.total_count = len(statuses)
            rec.submitted_count = len([s for s in statuses if s in ('submitted', 'late', 'checked')])
            rec.pending_count = len([s for s in statuses if s in ('pending', 'missing')])
            rec.checked_count = statuses.count('checked')
            rec.submission_rate = round(rec.submitted_count * 100.0 / len(statuses), 1) if statuses else 0.0

    @api.onchange('class_id')
    def _onchange_class_id(self):
        if self.section_id.class_id != self.class_id:
            self.section_id = False
        if self.subject_id and self.class_id not in self.subject_id.class_ids:
            self.subject_id = False

    def _get_students(self):
        self.ensure_one()
        domain = [('class_id', '=', self.class_id.id), ('state', '=', 'active')]
        if self.section_id:
            domain.append(('section_id', '=', self.section_id.id))
        return self.env['ism.student'].search(domain).filtered(lambda s: s._takes_subject(self.subject_id))

    def action_assign(self):
        messages = self.env['ism.whatsapp.message']
        for hw in self:
            if hw.state != 'draft':
                continue
            new = hw._get_students() - hw.submission_ids.student_id
            if not new and not hw.submission_ids:
                raise UserError(_('No student takes %(subject)s in %(where)s.', subject=hw.subject_id.name,
                                  where=hw.section_id.display_name or hw.class_id.name))
            hw.submission_ids = [(0, 0, {'student_id': s.id}) for s in new]
            hw.state = 'assigned'
            if hw.notify_guardians:
                body = lambda s, h=hw: h.env._(  # noqa: E731
                    'Homework for %(student)s - %(subject)s: "%(title)s". Due: %(due)s. %(where)s- %(teacher)s, '
                    '%(school)s', student=s.name, subject=h.subject_id.name, title=h.name,
                    due=h.due_date.strftime('%d %b %Y'),
                    where=h.env._('Upload it in the parent portal. ') if h.submission_mode == 'portal' else '',
                    teacher=h.teacher_id.name, school=h.company_id.name)
                sent, _mails = hw.submission_ids.student_id._notify_guardians(body, 'homework', record=hw,
                                                                             email=False)
                messages |= sent
        if messages.filtered(lambda m: m.state == 'pending'):
            return self.env['ism.whatsapp.message']._action_outbox(messages)
        return True

    def action_close(self):
        for hw in self:
            hw.submission_ids.filtered(lambda s: s.status == 'pending').write({'status': 'missing'})
        self.write({'state': 'closed'})

    def action_reopen(self):
        self.write({'state': 'assigned'})

    def action_draft(self):
        for hw in self:
            if hw.submission_ids.filtered(lambda s: s.status != 'pending'):
                raise UserError(_('"%s" already has submissions.', hw.name))
            hw.submission_ids.unlink()
        self.write({'state': 'draft'})

    def action_mark_all_submitted(self):
        self.submission_ids.filtered(lambda s: s.status in ('pending', 'missing')).action_mark_submitted()


class IsmHomeworkSubmission(models.Model):
    _name = 'ism.homework.submission'
    _description = 'Homework Submission'
    _order = 'homework_id desc, roll_no'
    _rec_name = 'student_id'

    homework_id = fields.Many2one('ism.homework', required=True, ondelete='cascade', index=True)
    homework_state = fields.Selection(related='homework_id.state', store=True)
    due_date = fields.Date(related='homework_id.due_date', store=True)
    subject_id = fields.Many2one(related='homework_id.subject_id', store=True)
    class_id = fields.Many2one(related='homework_id.class_id', store=True)
    teacher_id = fields.Many2one(related='homework_id.teacher_id', store=True)
    max_marks = fields.Float(related='homework_id.max_marks')
    student_id = fields.Many2one('ism.student', string='Student', required=True, index=True)
    roll_no = fields.Integer(related='student_id.roll_no', store=True)
    status = fields.Selection([
        ('pending', 'Pending'),
        ('submitted', 'Submitted'),
        ('late', 'Submitted Late'),
        ('checked', 'Checked'),
        ('missing', 'Not Submitted'),
    ], default='pending', required=True, index=True)
    submitted_on = fields.Datetime()
    attachment_ids = fields.Many2many('ir.attachment', 'ism_homework_submission_attachment_rel',
                                      'submission_id', 'attachment_id', string='Files')
    parent_note = fields.Text(string='Note from Guardian')
    marks = fields.Float()
    teacher_remark = fields.Char()

    _homework_student_uniq = models.Constraint('UNIQUE(homework_id, student_id)',
                                               'A student is listed twice on this homework.')

    @api.constrains('marks')
    def _check_marks(self):
        for rec in self:
            if rec.marks < 0 or (rec.max_marks and rec.marks > rec.max_marks):
                raise ValidationError(_('Homework marks must be between 0 and %s.', rec.max_marks))

    def action_mark_submitted(self):
        now = fields.Datetime.now()
        today = fields.Date.context_today(self)
        for rec in self:
            rec.write({'status': 'late' if today > rec.due_date else 'submitted', 'submitted_on': now})

    def action_mark_checked(self):
        self.write({'status': 'checked'})

    def action_mark_missing(self):
        self.write({'status': 'missing'})
