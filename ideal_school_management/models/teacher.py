from odoo import _, api, fields, models

from .school_config import BLOOD_GROUPS, GENDERS, RELIGIONS, check_bd_mobile, normalize_bd_mobile

DESIGNATIONS = [
    ('principal', 'Principal'),
    ('headmaster', 'Headmaster'),
    ('vice_principal', 'Vice Principal'),
    ('assistant_headmaster', 'Assistant Headmaster'),
    ('professor', 'Professor'),
    ('associate_professor', 'Associate Professor'),
    ('assistant_professor', 'Assistant Professor'),
    ('lecturer', 'Lecturer'),
    ('senior_teacher', 'Senior Teacher'),
    ('assistant_teacher', 'Assistant Teacher'),
    ('demonstrator', 'Demonstrator'),
    ('physical_instructor', 'Physical Instructor'),
    ('other', 'Other'),
]


class IsmTeacher(models.Model):
    _name = 'ism.teacher'
    _description = 'Teacher'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'image.mixin']
    _order = 'sequence, name'

    name = fields.Char(required=True, tracking=True)
    name_bn = fields.Char(string='Name (Bangla)')
    teacher_code = fields.Char(string='Teacher ID', readonly=True, copy=False, default='New', index=True)
    sequence = fields.Integer(default=10, help='Order on lists and ID card print runs (by seniority).')
    designation = fields.Selection(DESIGNATIONS, default='assistant_teacher', required=True, tracking=True)
    department = fields.Char(help='e.g. Science, Arts, Business Studies')
    mpo_index = fields.Char(string='MPO Index No.')
    joining_date = fields.Date()
    employment_type = fields.Selection([
        ('mpo', 'MPO Listed'),
        ('permanent', 'Permanent (Non-MPO)'),
        ('contract', 'Contract'),
        ('part_time', 'Part-Time'),
        ('guest', 'Guest'),
    ], default='permanent', required=True)
    state = fields.Selection([
        ('active', 'Active'),
        ('on_leave', 'On Leave'),
        ('resigned', 'Resigned / Retired'),
    ], default='active', required=True, tracking=True)

    gender = fields.Selection(GENDERS, default='male', required=True)
    religion = fields.Selection(RELIGIONS, default='islam')
    date_of_birth = fields.Date()
    blood_group = fields.Selection(BLOOD_GROUPS)
    nid = fields.Char(string='NID No.')
    mobile = fields.Char(tracking=True)
    whatsapp = fields.Char(string='WhatsApp')
    email = fields.Char()
    present_address = fields.Text()
    permanent_address = fields.Text()

    user_id = fields.Many2one('res.users', string='Login User', copy=False,
                              help='Odoo user of the teacher: needed to take attendance, enter marks and '
                                   'see own meetings.')
    subject_ids = fields.Many2many('ism.subject', 'ism_teacher_subject_rel', 'teacher_id', 'subject_id',
                                   string='Subjects')
    class_ids = fields.Many2many('ism.class', 'ism_teacher_class_rel', 'teacher_id', 'class_id',
                                 string='Teaching Classes')
    class_teacher_section_ids = fields.One2many('ism.section', 'teacher_id', string='Class Teacher Of')
    qualification_ids = fields.One2many('ism.teacher.qualification', 'teacher_id', string='Qualifications')
    meeting_slot_ids = fields.One2many('ism.meeting.slot', 'teacher_id', string='Meeting Slots')
    meeting_count = fields.Integer(compute='_compute_meeting_count')
    homework_count = fields.Integer(compute='_compute_homework_count')
    color = fields.Integer()
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)

    _teacher_code_uniq = models.Constraint('UNIQUE(teacher_code)', 'Teacher ID must be unique.')
    _user_uniq = models.Constraint('UNIQUE(user_id)', 'This user is already linked to another teacher.')

    @api.constrains('mobile', 'whatsapp')
    def _check_mobile(self):
        for rec in self:
            check_bd_mobile(rec.mobile, rec.env._('Mobile'), rec.env)
            check_bd_mobile(rec.whatsapp, rec.env._('WhatsApp'), rec.env)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('teacher_code', 'New') == 'New':
                vals['teacher_code'] = self.env['ir.sequence'].next_by_code('ism.teacher') or 'New'
        return super().create(vals_list)

    def _compute_meeting_count(self):
        data = self.env['ism.meeting']._read_group([('teacher_id', 'in', self.ids)], ['teacher_id'], ['__count'])
        counts = {t.id: n for t, n in data}
        for rec in self:
            rec.meeting_count = counts.get(rec.id, 0)

    def _compute_homework_count(self):
        data = self.env['ism.homework']._read_group([('teacher_id', 'in', self.ids)], ['teacher_id'], ['__count'])
        counts = {t.id: n for t, n in data}
        for rec in self:
            rec.homework_count = counts.get(rec.id, 0)

    def _whatsapp_number(self):
        self.ensure_one()
        return normalize_bd_mobile(self.whatsapp or self.mobile)

    @api.model
    def _current(self):
        return self.search([('user_id', '=', self.env.uid)], limit=1)

    def action_view_meetings(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('ideal_school_management.action_ism_meeting')
        action['domain'] = [('teacher_id', '=', self.id)]
        action['context'] = {'default_teacher_id': self.id}
        return action

    def action_view_homework(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('ideal_school_management.action_ism_homework')
        action['domain'] = [('teacher_id', '=', self.id)]
        action['context'] = {'default_teacher_id': self.id}
        return action

    def action_print_id_card(self):
        return self.env.ref('ideal_school_management.action_report_teacher_id_card').report_action(self)


class IsmTeacherQualification(models.Model):
    _name = 'ism.teacher.qualification'
    _description = 'Teacher Qualification'
    _order = 'passing_year desc'

    teacher_id = fields.Many2one('ism.teacher', required=True, ondelete='cascade', index=True)
    degree = fields.Char(required=True, help='e.g. SSC, HSC, B.Sc (Hons), M.Ed, B.Ed')
    subject = fields.Char(string='Subject / Group')
    institute = fields.Char(string='Institute / Board')
    passing_year = fields.Char()
    result = fields.Char(help='e.g. GPA 5.00, CGPA 3.60, First Class')
