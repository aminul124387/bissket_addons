from odoo import _, api, fields, models
from odoo.fields import Domain
from odoo.exceptions import UserError, ValidationError
from odoo.tools import html2plaintext

AUDIENCES = [
    ('all', 'Everyone (guardians & teachers)'),
    ('guardians', 'All guardians'),
    ('classes', 'Guardians of selected classes / sections'),
    ('teachers', 'Teachers only'),
]


class IsmNotice(models.Model):
    _name = 'ism.notice'
    _description = 'Notice'
    _inherit = ['mail.thread']
    _order = 'pinned desc, date desc, id desc'

    name = fields.Char(string='Title', required=True, tracking=True)
    body = fields.Html(required=True)
    category = fields.Selection([
        ('general', 'General'), ('exam', 'Exam'), ('holiday', 'Holiday'), ('fee', 'Fee'),
        ('meeting', 'Meeting'), ('event', 'Event / Programme'), ('urgent', 'Urgent'),
    ], default='general', required=True)
    date = fields.Date(string='Publish Date', required=True, default=fields.Date.context_today, tracking=True)
    expiry_date = fields.Date(string='Show Until', help='Hidden from the portal after this date.')
    audience = fields.Selection(AUDIENCES, default='all', required=True, tracking=True)
    class_ids = fields.Many2many('ism.class', string='Classes')
    section_ids = fields.Many2many('ism.section', string='Sections',
                                   domain="[('class_id', 'in', class_ids)] if class_ids else []")
    pinned = fields.Boolean(help='Pinned notices stay on top.')
    attachment_ids = fields.Many2many('ir.attachment', string='Attachments')
    notify_whatsapp = fields.Boolean(string='Send to guardians by WhatsApp', default=True,
                                     help='When published, every guardian in the audience gets the notice '
                                          'in the WhatsApp outbox.')
    state = fields.Selection([('draft', 'Draft'), ('published', 'Published'), ('archived', 'Archived')],
                             default='draft', required=True, tracking=True)
    is_visible = fields.Boolean(compute='_compute_is_visible', search='_search_is_visible',
                                string='On Notice Board')
    student_count = fields.Integer(compute='_compute_student_count', string='Students Reached')
    whatsapp_count = fields.Integer(compute='_compute_whatsapp_count')
    published_by = fields.Many2one('res.users', readonly=True, copy=False)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)

    @api.constrains('date', 'expiry_date')
    def _check_dates(self):
        for rec in self:
            if rec.expiry_date and rec.expiry_date < rec.date:
                raise ValidationError(_('"Show Until" must be on or after the publish date.'))

    @api.constrains('audience', 'class_ids', 'section_ids')
    def _check_audience(self):
        for rec in self:
            if rec.audience == 'classes' and not (rec.class_ids or rec.section_ids):
                raise ValidationError(_('Choose the classes or sections for notice "%s".', rec.name))

    def _visible_domain(self, today=None):
        today = today or fields.Date.context_today(self)
        return [('state', '=', 'published'), ('date', '<=', today),
                '|', ('expiry_date', '=', False), ('expiry_date', '>=', today)]

    @api.depends('state', 'date', 'expiry_date')
    def _compute_is_visible(self):
        visible = self.search(self._visible_domain() + [('id', 'in', self.ids)])
        for rec in self:
            rec.is_visible = rec in visible

    def _search_is_visible(self, operator, value):
        if operator not in ('=', '!=') or not isinstance(value, bool):
            raise UserError(_('Unsupported search.'))
        domain = Domain(self._visible_domain())
        return domain if (operator == '=') == value else ~domain

    def _target_students(self):
        """Active students whose guardians are in the audience."""
        self.ensure_one()
        Student = self.env['ism.student']
        if self.audience == 'teachers':
            return Student
        domain = [('state', '=', 'active'), ('company_id', '=', self.company_id.id)]
        if self.audience == 'classes':
            if self.section_ids:
                domain.append(('section_id', 'in', self.section_ids.ids))
            else:
                domain.append(('class_id', 'in', self.class_ids.ids))
        return Student.search(domain)

    def _compute_student_count(self):
        for rec in self:
            rec.student_count = len(rec._target_students()) if rec.id else 0

    def _compute_whatsapp_count(self):
        data = self.env['ism.whatsapp.message']._read_group(
            [('res_model', '=', self._name), ('res_id', 'in', self.ids)], ['res_id'], ['__count'])
        counts = dict(data)
        for rec in self:
            rec.whatsapp_count = counts.get(rec.id, 0)

    def _for_student(self, student, today=None):
        """Notices a guardian of this student may read."""
        notices = self.search(self._visible_domain(today) + [('audience', '!=', 'teachers'),
                                                             ('company_id', '=', student.company_id.id)])
        return notices.filtered(lambda n: n.audience in ('all', 'guardians')
                                or (n.section_ids and student.section_id in n.section_ids)
                                or (not n.section_ids and student.class_id in n.class_ids))

    def action_publish(self):
        messages = self.env['ism.whatsapp.message']
        for rec in self:
            if rec.state == 'published':
                continue
            rec.write({'state': 'published', 'published_by': self.env.uid})
            if rec.notify_whatsapp and rec.audience != 'teachers':
                text = html2plaintext(rec.body or '').strip()
                if len(text) > 700:
                    text = text[:700].rsplit(' ', 1)[0] + '...'
                body = _('Notice: %(title)s\n%(text)s\n- %(school)s', title=rec.name, text=text,
                         school=rec.company_id.name)
                # one message per guardian, even with several children in the school
                students, seen = self.env['ism.student'], set()
                for student in rec._target_students():
                    guardian = student._guardians_to_notify()
                    if guardian and guardian.id not in seen:
                        seen.add(guardian.id)
                        students |= student
                sent, _mails = students._notify_guardians(body, 'notice', record=rec, email=False)
                messages |= sent
        if messages.filtered(lambda m: m.state == 'pending'):
            return self.env['ism.whatsapp.message']._action_outbox(messages)
        return True

    def action_archive_notice(self):
        self.write({'state': 'archived'})

    def action_draft(self):
        self.write({'state': 'draft'})

    def action_view_whatsapp(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('WhatsApp Messages'), 'res_model': 'ism.whatsapp.message',
                'view_mode': 'list,form', 'domain': [('res_model', '=', self._name), ('res_id', '=', self.id)]}
