import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

BLOOD_GROUPS = [
    ('a+', 'A+'), ('a-', 'A-'), ('b+', 'B+'), ('b-', 'B-'),
    ('ab+', 'AB+'), ('ab-', 'AB-'), ('o+', 'O+'), ('o-', 'O-'),
]
GENDERS = [('male', 'Male'), ('female', 'Female'), ('other', 'Other')]
RELIGIONS = [
    ('islam', 'Islam'),
    ('hinduism', 'Hinduism'),
    ('buddhism', 'Buddhism'),
    ('christianity', 'Christianity'),
    ('other', 'Other'),
]
SHIFTS = [('morning', 'Morning'), ('day', 'Day'), ('evening', 'Evening')]
VERSIONS = [('bangla', 'Bangla Version'), ('english', 'English Version')]
GROUPS = [
    ('science', 'Science'),
    ('business', 'Business Studies'),
    ('humanities', 'Humanities'),
]
LEVELS = [
    ('pre_primary', 'Pre-Primary'),
    ('primary', 'Primary (Class 1-5)'),
    ('junior', 'Junior Secondary (Class 6-8)'),
    ('secondary', 'Secondary (Class 9-10, SSC)'),
    ('higher_secondary', 'Higher Secondary (Class 11-12, HSC)'),
]
DIVISIONS = [
    ('dhaka', 'Dhaka'), ('chattogram', 'Chattogram'), ('rajshahi', 'Rajshahi'), ('khulna', 'Khulna'),
    ('barishal', 'Barishal'), ('sylhet', 'Sylhet'), ('rangpur', 'Rangpur'), ('mymensingh', 'Mymensingh'),
]
EDUCATION_BOARDS = [
    ('dhaka', 'Dhaka'), ('rajshahi', 'Rajshahi'), ('cumilla', 'Cumilla'), ('jashore', 'Jashore'),
    ('chattogram', 'Chattogram'), ('barishal', 'Barishal'), ('sylhet', 'Sylhet'), ('dinajpur', 'Dinajpur'),
    ('mymensingh', 'Mymensingh'), ('madrasah', 'Madrasah'), ('technical', 'Technical'),
]
EXAM_CATEGORIES = [
    ('class_test', 'Class Test'),
    ('monthly', 'Monthly'),
    ('quarterly', 'Quarterly'),
    ('half_yearly', 'Half-Yearly'),
    ('annual', 'Annual / Final'),
    ('pre_test', 'Pre-Test'),
    ('test', 'Test'),
    ('model_test', 'Model Test'),
]

BD_MOBILE_RE = re.compile(r'^(?:\+?880|0)?1[3-9]\d{8}$')


def normalize_bd_mobile(number):
    """Return a Bangladeshi mobile number in international digits (8801XXXXXXXXX), or '' if invalid."""
    digits = re.sub(r'\D', '', number or '')
    if not digits:
        return ''
    if digits.startswith('880'):
        digits = digits[3:]
    elif digits.startswith('0'):
        digits = digits[1:]
    if len(digits) == 10 and digits.startswith('1') and digits[1] in '3456789':
        return '880' + digits
    return ''


def local_bd_mobile(number):
    """Store mobiles the way people write them in Bangladesh (01XXXXXXXXX); invalid input is kept as typed."""
    full = normalize_bd_mobile(number)
    return '0' + full[3:] if full else (number or '').strip()


def check_bd_mobile(number, label, env=None):
    if number and not BD_MOBILE_RE.match(re.sub(r'[\s-]', '', number)):
        raise ValidationError((env._ if env else _)('%(label)s "%(number)s" is not a valid Bangladeshi mobile number '
                                '(e.g. 01712345678).', label=label, number=number))


class IsmAcademicYear(models.Model):
    _name = 'ism.academic.year'
    _description = 'Academic Session'
    _order = 'date_start desc'

    name = fields.Char(required=True, help='e.g. 2027 or 2026-2027')
    code = fields.Char()
    date_start = fields.Date(string='Start Date', required=True)
    date_end = fields.Date(string='End Date', required=True)
    is_current = fields.Boolean(string='Current Session')
    active = fields.Boolean(default=True)

    _name_uniq = models.Constraint('UNIQUE(name)', 'Session name must be unique.')

    @api.constrains('date_start', 'date_end')
    def _check_dates(self):
        for rec in self:
            if rec.date_end <= rec.date_start:
                raise ValidationError(_('The end date of session %s must be after its start date.', rec.name))

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        current = records.filtered('is_current')
        if current:
            (self.search([('is_current', '=', True)]) - current[-1:]).write({'is_current': False})
        return records

    def write(self, vals):
        res = super().write(vals)
        if vals.get('is_current'):
            (self.search([('is_current', '=', True)]) - self[-1:]).write({'is_current': False})
        return res

    @api.model
    def _get_current(self):
        today = fields.Date.context_today(self)
        return (self.search([('is_current', '=', True)], limit=1)
                or self.search([('date_start', '<=', today), ('date_end', '>=', today)], limit=1))


class IsmClass(models.Model):
    _name = 'ism.class'
    _description = 'Class'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True, help='e.g. Class Six')
    name_bn = fields.Char(string='Name (Bangla)', help='e.g. ষষ্ঠ শ্রেণি')
    code = fields.Char(help='Short code used in student IDs, e.g. 06')
    sequence = fields.Integer(default=10, help='Order of classes; promotion moves a student to the next one.')
    level = fields.Selection(LEVELS, required=True, default='primary')
    has_groups = fields.Boolean(string='Has Groups',
                                help='Students choose Science / Business Studies / Humanities (Class 9-12).')
    board_exam = fields.Char(string='Public Exam', help='e.g. SSC, HSC')
    class_teacher_id = fields.Many2one('ism.teacher', string='Class Teacher')
    section_ids = fields.One2many('ism.section', 'class_id', string='Sections')
    subject_ids = fields.Many2many('ism.subject', 'ism_class_subject_rel', 'class_id', 'subject_id',
                                   string='Subjects')
    capacity = fields.Integer(default=60)
    student_ids = fields.One2many('ism.student', 'class_id', string='Students', domain=[('state', '=', 'active')])
    student_count = fields.Integer(compute='_compute_student_count')
    certificate_type_ids = fields.Many2many('ism.certificate.type', 'ism_certificate_type_class_rel',
                                            'class_id', 'type_id', string='Certificates')
    active = fields.Boolean(default=True)

    def _compute_student_count(self):
        data = self.env['ism.student']._read_group(
            [('class_id', 'in', self.ids), ('state', '=', 'active')], ['class_id'], ['__count'])
        counts = {c.id: n for c, n in data}
        for rec in self:
            rec.student_count = counts.get(rec.id, 0)

    def _next_class(self):
        self.ensure_one()
        return self.search([('sequence', '>', self.sequence)], order='sequence, id', limit=1)

    def action_view_students(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('ideal_school_management.action_ism_student')
        action['domain'] = [('class_id', '=', self.id)]
        action['context'] = {'default_class_id': self.id}
        return action

    def action_generate_certificates(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'ideal_school_management.action_ism_certificate_generate')
        action['context'] = {'default_class_id': self.id}
        return action


class IsmSection(models.Model):
    _name = 'ism.section'
    _description = 'Section'
    _order = 'class_id, shift, name'

    name = fields.Char(required=True, help='e.g. A, B, Padma, Meghna')
    class_id = fields.Many2one('ism.class', string='Class', required=True, ondelete='cascade', index=True)
    shift = fields.Selection(SHIFTS, default='morning', required=True)
    version = fields.Selection(VERSIONS, default='bangla', required=True)
    teacher_id = fields.Many2one('ism.teacher', string='Class Teacher')
    room = fields.Char()
    capacity = fields.Integer(default=60)
    student_count = fields.Integer(compute='_compute_student_count')

    _name_class_uniq = models.Constraint('UNIQUE(name, class_id, shift, version)',
                                         'This section already exists for the class, shift and version.')

    @api.depends('name', 'class_id', 'shift', 'version')
    def _compute_display_name(self):
        shifts = dict(SHIFTS)
        for rec in self:
            label = '%s - %s' % (rec.class_id.name, rec.name) if rec.class_id else rec.name or ''
            extra = [shifts.get(rec.shift, '')]
            if rec.version == 'english':
                extra.append('EV')
            rec.display_name = '%s (%s)' % (label, ', '.join(e for e in extra if e))

    def _compute_student_count(self):
        data = self.env['ism.student']._read_group(
            [('section_id', 'in', self.ids), ('state', '=', 'active')], ['section_id'], ['__count'])
        counts = {s.id: n for s, n in data}
        for rec in self:
            rec.student_count = counts.get(rec.id, 0)


class IsmSubject(models.Model):
    _name = 'ism.subject'
    _description = 'Subject'
    _order = 'sequence, code, name'

    name = fields.Char(required=True, translate=True)
    name_bn = fields.Char(string='Name (Bangla)')
    code = fields.Char(help='Board subject code, e.g. 101 for Bangla 1st Paper')
    sequence = fields.Integer(default=10)
    subject_type = fields.Selection([
        ('compulsory', 'Compulsory'),
        ('group', 'Group Subject'),
        ('optional', 'Optional (4th Subject)'),
        ('non_gpa', 'Non-GPA (marks only)'),
    ], default='compulsory', required=True,
        help='Optional: counts as 4th subject when chosen by the student (GP above 2.00 is added). '
             'Non-GPA: marked but not used in GPA (e.g. Physical Education in some classes).')
    group = fields.Selection(GROUPS, help='Only students of this group take the subject (Class 9-12).')
    religion = fields.Selection(RELIGIONS, help='Religion subject: only students of this religion take it.')
    gpa_group = fields.Char(string='Combined Paper Key',
                            help='Papers with the same key are combined into one GPA subject, '
                                 'e.g. "bangla" for Bangla 1st and 2nd Paper.')
    class_ids = fields.Many2many('ism.class', 'ism_class_subject_rel', 'subject_id', 'class_id', string='Classes')
    teacher_ids = fields.Many2many('ism.teacher', 'ism_teacher_subject_rel', 'subject_id', 'teacher_id',
                                   string='Teachers')
    full_marks = fields.Float(default=100, required=True)
    pass_marks = fields.Float(default=33, required=True)
    cq_full = fields.Float(string='CQ / Written Full', help='Creative / written part. 0 = no separate part.')
    cq_pass = fields.Float(string='CQ Pass')
    mcq_full = fields.Float(string='MCQ Full')
    mcq_pass = fields.Float(string='MCQ Pass')
    practical_full = fields.Float(string='Practical Full')
    practical_pass = fields.Float(string='Practical Pass')
    active = fields.Boolean(default=True)

    @api.constrains('full_marks', 'pass_marks', 'cq_full', 'mcq_full', 'practical_full')
    def _check_marks(self):
        for rec in self:
            if rec.pass_marks > rec.full_marks:
                raise ValidationError(_('Pass marks of %s are higher than its full marks.', rec.name))
            parts = rec.cq_full + rec.mcq_full + rec.practical_full
            if parts and abs(parts - rec.full_marks) > 0.01:
                raise ValidationError(_('CQ + MCQ + Practical of %(subject)s (%(parts)s) must equal its full '
                                        'marks (%(full)s).', subject=rec.name, parts=parts, full=rec.full_marks))

    @api.depends('name', 'code')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '[%s] %s' % (rec.code, rec.name) if rec.code else rec.name


class IsmGrade(models.Model):
    _name = 'ism.grade'
    _description = 'Grade Scale'
    _order = 'min_percent desc'

    name = fields.Char(required=True, help='Letter grade, e.g. A+')
    min_percent = fields.Float(string='From Marks (%)', required=True)
    max_percent = fields.Float(string='To Marks (%)', required=True)
    gpa = fields.Float(string='Grade Point', digits=(3, 2), required=True)
    min_gpa = fields.Float(string='From GPA', digits=(3, 2),
                           help='Lowest GPA that earns this letter grade on the overall result.')
    remark = fields.Char(translate=True, help='e.g. Outstanding, Excellent')
    is_fail = fields.Boolean(string='Fail Grade')

    @api.model
    def _for_percent(self, percent):
        return self.search([('min_percent', '<=', round(percent, 2))], order='min_percent desc', limit=1) \
            or self.search([], order='min_percent', limit=1)

    @api.model
    def _for_gpa(self, gpa):
        return self.search([('min_gpa', '<=', round(gpa, 2))], order='min_gpa desc', limit=1) \
            or self.search([('is_fail', '=', True)], limit=1)

    @api.model
    def _fail_grade(self):
        return self.search([('is_fail', '=', True)], limit=1)


class IsmExamType(models.Model):
    _name = 'ism.exam.type'
    _description = 'Exam Type'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    code = fields.Char()
    sequence = fields.Integer(default=10)
    category = fields.Selection(EXAM_CATEGORIES, required=True, default='monthly')
    fee_type_id = fields.Many2one('ism.fee.type', string='Exam Fee', domain=[('category', '=', 'exam')])
    publish_to_portal = fields.Boolean(string='Show Results in Parent Portal', default=True)
    active = fields.Boolean(default=True)
