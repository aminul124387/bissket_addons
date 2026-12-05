from datetime import date

from odoo import api, fields, models

from .madrasha_config import BLOOD_GROUPS, GENDERS


class MadrashaTeacher(models.Model):
    _name = 'madrasha.teacher'
    _description = 'Teacher'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'image.mixin']
    _order = 'name'

    name = fields.Char(required=True, tracking=True)
    code = fields.Char(string='Teacher ID', readonly=True, copy=False, default='New', index=True)
    active = fields.Boolean(default=True)
    color = fields.Integer()
    user_id = fields.Many2one('res.users', string='Related User',
                              help='Odoo user of this teacher, used to fill "Teacher" on attendance registers.')
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    currency_id = fields.Many2one(related='company_id.currency_id')

    designation = fields.Char(tracking=True, help='e.g. Muhtamim, Shaikhul Hadith, Senior Teacher')
    specialization = fields.Selection([
        ('hafiz', 'Hafiz'),
        ('qari', 'Qari'),
        ('mawlana', 'Mawlana'),
        ('mufti', 'Mufti'),
        ('muhaddith', 'Muhaddith'),
        ('general', 'General Subject Teacher'),
        ('other', 'Other'),
    ], default='mawlana')
    gender = fields.Selection(GENDERS, default='male')
    date_of_birth = fields.Date()
    blood_group = fields.Selection(BLOOD_GROUPS)
    nid = fields.Char(string='NID No.')
    phone = fields.Char(tracking=True)
    email = fields.Char()
    street = fields.Char(string='Address')
    city = fields.Char()
    joining_date = fields.Date(default=fields.Date.context_today)
    qualification = fields.Text()
    experience_years = fields.Integer(string='Experience (Years)')
    salary = fields.Monetary(groups='al_ishra_madrasha.group_madrasha_accountant')
    state = fields.Selection([
        ('active', 'Active'),
        ('on_leave', 'On Leave'),
        ('resigned', 'Resigned'),
    ], default='active', tracking=True, required=True)

    subject_ids = fields.Many2many('madrasha.subject', string='Subjects')
    class_ids = fields.Many2many('madrasha.class', string='Teaching Classes')
    class_teacher_of_ids = fields.One2many('madrasha.class', 'class_teacher_id', string='Class Teacher Of')
    attendance_line_ids = fields.One2many('madrasha.teacher.attendance.line', 'teacher_id', string='Attendance')
    attendance_rate = fields.Float(string='Attendance This Month (%)', compute='_compute_attendance')
    present_days = fields.Integer(compute='_compute_attendance', string='Present This Month')
    absent_days = fields.Integer(compute='_compute_attendance', string='Absent This Month')
    notes = fields.Html()

    _code_uniq = models.Constraint('UNIQUE(code)', 'Teacher ID must be unique.')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('code', 'New') == 'New':
                vals['code'] = self.env['ir.sequence'].next_by_code('madrasha.teacher') or 'New'
        return super().create(vals_list)

    def _compute_attendance(self):
        start = date.today().replace(day=1)
        data = self.env['madrasha.teacher.attendance.line']._read_group(
            [('teacher_id', 'in', self.ids), ('date', '>=', start)], ['teacher_id', 'status'], ['__count'])
        counts = {}
        for teacher, status, n in data:
            counts.setdefault(teacher.id, {})[status] = n
        for rec in self:
            c = counts.get(rec.id, {})
            present = c.get('present', 0) + c.get('late', 0) + c.get('half_day', 0)
            total = sum(c.values())
            rec.present_days = present
            rec.absent_days = c.get('absent', 0)
            rec.attendance_rate = round(present * 100.0 / total, 1) if total else 0.0

    def action_view_attendance(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'al_ishra_madrasha.action_madrasha_teacher_attendance_line')
        action['domain'] = [('teacher_id', '=', self.id)]
        return action

    def action_print_id_card(self):
        return self.env.ref('al_ishra_madrasha.action_report_teacher_id_card').report_action(self)
