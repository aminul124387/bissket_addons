from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

BLOOD_GROUPS = [
    ('a+', 'A+'), ('a-', 'A-'), ('b+', 'B+'), ('b-', 'B-'),
    ('ab+', 'AB+'), ('ab-', 'AB-'), ('o+', 'O+'), ('o-', 'O-'),
]
GENDERS = [('male', 'Male'), ('female', 'Female')]
SESSIONS = [
    ('fajr', 'After Fajr'),
    ('morning', 'Morning'),
    ('noon', 'After Zuhr'),
    ('asr', 'After Asr'),
    ('night', 'After Maghrib / Isha'),
]


class MadrashaAcademicYear(models.Model):
    _name = 'madrasha.academic.year'
    _description = 'Academic Year'
    _order = 'date_start desc'

    name = fields.Char(required=True)
    code = fields.Char()
    date_start = fields.Date(string='Start Date', required=True)
    date_end = fields.Date(string='End Date', required=True)
    is_current = fields.Boolean(string='Current Year')
    active = fields.Boolean(default=True)

    _name_uniq = models.Constraint('UNIQUE(name)', 'Academic year name must be unique.')

    @api.constrains('date_start', 'date_end')
    def _check_dates(self):
        for rec in self:
            if rec.date_end <= rec.date_start:
                raise ValidationError(_('The end date of %s must be after its start date.', rec.name))

    def write(self, vals):
        res = super().write(vals)
        if vals.get('is_current'):
            (self.search([('is_current', '=', True)]) - self[-1:]).write({'is_current': False})
        return res

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        current = records.filtered('is_current')
        if current:
            (self.search([('is_current', '=', True)]) - current[-1:]).write({'is_current': False})
        return records

    @api.model
    def _get_current(self):
        today = fields.Date.context_today(self)
        return (self.search([('is_current', '=', True)], limit=1)
                or self.search([('date_start', '<=', today), ('date_end', '>=', today)], limit=1))


class MadrashaStudentType(models.Model):
    _name = 'madrasha.student.type'
    _description = 'Student Type (Department)'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    code = fields.Char()
    sequence = fields.Integer(default=10)
    color = fields.Integer()
    is_hifz = fields.Boolean(string='Hifz Department',
                             help='Students of this type keep a daily Hifz (Sabaq/Sabqi/Manzil) log.')
    description = fields.Text()
    active = fields.Boolean(default=True)
    class_ids = fields.One2many('madrasha.class', 'student_type_id', string='Classes')
    student_count = fields.Integer(compute='_compute_student_count')

    def _compute_student_count(self):
        data = self.env['madrasha.student']._read_group(
            [('student_type_id', 'in', self.ids), ('state', '=', 'active')], ['student_type_id'], ['__count'])
        counts = {t.id: c for t, c in data}
        for rec in self:
            rec.student_count = counts.get(rec.id, 0)


class MadrashaClass(models.Model):
    _name = 'madrasha.class'
    _description = 'Class'
    _order = 'student_type_id, sequence, name'

    name = fields.Char(required=True, translate=True)
    code = fields.Char()
    sequence = fields.Integer(default=10)
    student_type_id = fields.Many2one('madrasha.student.type', string='Student Type', required=True, index=True)
    class_teacher_id = fields.Many2one('madrasha.teacher', string='Class Teacher')
    section_ids = fields.One2many('madrasha.section', 'class_id', string='Sections')
    subject_ids = fields.Many2many('madrasha.subject', string='Subjects')
    capacity = fields.Integer(default=40)
    room = fields.Char()
    student_ids = fields.One2many('madrasha.student', 'class_id', string='Students',
                                  domain=[('state', '=', 'active')])
    student_count = fields.Integer(compute='_compute_student_count')
    active = fields.Boolean(default=True)

    def _compute_student_count(self):
        data = self.env['madrasha.student']._read_group(
            [('class_id', 'in', self.ids), ('state', '=', 'active')], ['class_id'], ['__count'])
        counts = {c.id: n for c, n in data}
        for rec in self:
            rec.student_count = counts.get(rec.id, 0)

    def action_view_students(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('al_ishra_madrasha.action_madrasha_student')
        action['domain'] = [('class_id', '=', self.id)]
        action['context'] = {'default_class_id': self.id}
        return action


class MadrashaSection(models.Model):
    _name = 'madrasha.section'
    _description = 'Section'
    _order = 'class_id, name'

    name = fields.Char(required=True)
    class_id = fields.Many2one('madrasha.class', string='Class', required=True, ondelete='cascade', index=True)
    teacher_id = fields.Many2one('madrasha.teacher', string='Section Teacher')

    _name_class_uniq = models.Constraint('UNIQUE(name, class_id)', 'Section name must be unique inside a class.')

    @api.depends('name', 'class_id')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s - %s' % (rec.class_id.name, rec.name) if rec.class_id else rec.name


class MadrashaSubject(models.Model):
    _name = 'madrasha.subject'
    _description = 'Subject (Kitab)'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    code = fields.Char()
    sequence = fields.Integer(default=10)
    subject_category = fields.Selection([
        ('quran', 'Quran / Tajweed'),
        ('hifz', 'Hifz'),
        ('arabic', 'Arabic Language'),
        ('hadith', 'Hadith'),
        ('fiqh', 'Fiqh'),
        ('aqeedah', 'Aqeedah'),
        ('general', 'General (Bangla, English, Math...)'),
        ('other', 'Other'),
    ], string='Category', default='general', required=True)
    class_ids = fields.Many2many('madrasha.class', string='Classes')
    teacher_ids = fields.Many2many('madrasha.teacher', string='Teachers')
    full_marks = fields.Float(default=100)
    pass_marks = fields.Float(default=33)
    active = fields.Boolean(default=True)


class MadrashaGrade(models.Model):
    _name = 'madrasha.grade'
    _description = 'Grade Scale'
    _order = 'min_percent desc'

    name = fields.Char(required=True, help='e.g. A+, A, B')
    remark = fields.Char(translate=True, help='e.g. Mumtaz, Jayyid Jiddan, Jayyid')
    min_percent = fields.Float(string='From (%)', required=True)
    max_percent = fields.Float(string='To (%)', required=True)
    gpa = fields.Float(string='Grade Point', digits=(3, 2))
    is_fail = fields.Boolean(string='Fail Grade')

    @api.model
    def _for_percent(self, percent):
        return self.search([('min_percent', '<=', percent), ('max_percent', '>=', percent)], limit=1) \
            or self.search([('min_percent', '<=', percent)], order='min_percent desc', limit=1)


class MadrashaHoliday(models.Model):
    _name = 'madrasha.holiday'
    _description = 'Holiday & Observance'
    _order = 'date_start'

    name = fields.Char(required=True, translate=True)
    date_start = fields.Date(string='From', required=True)
    date_end = fields.Date(string='To', required=True)
    holiday_type = fields.Selection([
        ('islamic', 'Islamic Observance'),
        ('national', 'National Holiday'),
        ('madrasha', 'Madrasha Event'),
        ('exam', 'Exam Period'),
        ('vacation', 'Vacation'),
    ], string='Type', default='islamic', required=True)
    is_closure = fields.Boolean(string='Madrasha Closed', default=True)
    hijri_label = fields.Char(string='Hijri Date', help='e.g. 12 Rabi al-Awwal 1448')
    description = fields.Text()
    color = fields.Integer()

    @api.constrains('date_start', 'date_end')
    def _check_dates(self):
        for rec in self:
            if rec.date_end < rec.date_start:
                raise ValidationError(_('Holiday "%s" ends before it starts.', rec.name))

    @api.model
    def _is_closed(self, date):
        return bool(self.search_count([('is_closure', '=', True), ('date_start', '<=', date), ('date_end', '>=', date)]))
