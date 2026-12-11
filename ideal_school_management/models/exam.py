import base64

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .school_config import EXAM_CATEGORIES, GROUPS

MONTHS = [(str(m), name) for m, name in enumerate(
    ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October',
     'November', 'December'], start=1)]


class IsmExam(models.Model):
    _name = 'ism.exam'
    _description = 'Exam'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_start desc, id desc'

    name = fields.Char(required=True, tracking=True)
    exam_type_id = fields.Many2one('ism.exam.type', string='Exam Type', required=True, tracking=True)
    category = fields.Selection(related='exam_type_id.category', store=True)
    month = fields.Selection(MONTHS, help='Month of a monthly exam / class test.')
    academic_year_id = fields.Many2one('ism.academic.year', string='Session', required=True,
                                       default=lambda self: self.env['ism.academic.year']._get_current())
    class_ids = fields.Many2many('ism.class', string='Classes', required=True)
    date_start = fields.Date(string='Start Date', required=True, default=fields.Date.context_today)
    date_end = fields.Date(string='End Date', required=True, default=fields.Date.context_today)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('scheduled', 'Scheduled'),
        ('marking', 'Marks Entry'),
        ('published', 'Result Published'),
        ('cancel', 'Cancelled'),
    ], default='draft', tracking=True, required=True, index=True)
    publish_date = fields.Datetime(readonly=True, copy=False)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    fee_type_id = fields.Many2one('ism.fee.type', string='Exam Fee', domain=[('category', '=', 'exam')],
                                  compute='_compute_fee_type_id', store=True, readonly=False)
    subject_line_ids = fields.One2many('ism.exam.subject', 'exam_id', string='Exam Routine', copy=True)
    result_ids = fields.One2many('ism.exam.result', 'exam_id', string='Results')
    result_count = fields.Integer(compute='_compute_result_stats')
    pass_count = fields.Integer(compute='_compute_result_stats')
    fail_count = fields.Integer(compute='_compute_result_stats')
    gpa5_count = fields.Integer(compute='_compute_result_stats', string='GPA 5.00')
    pass_rate = fields.Float(compute='_compute_result_stats', string='Pass Rate (%)')
    missing_marks_count = fields.Integer(compute='_compute_result_stats', string='Marks Not Entered')
    instructions = fields.Html(string='Admit Card Instructions', default=lambda self: _(
        '<ul><li>Bring this admit card to every exam.</li><li>Enter the exam hall 15 minutes early.</li>'
        '<li>Mobile phones and electronic devices are not allowed.</li></ul>'))
    note = fields.Html()

    @api.constrains('date_start', 'date_end')
    def _check_dates(self):
        for rec in self:
            if rec.date_end < rec.date_start:
                raise ValidationError(_('The exam %s ends before it starts.', rec.name))

    @api.depends('exam_type_id')
    def _compute_fee_type_id(self):
        for rec in self:
            rec.fee_type_id = rec.exam_type_id.fee_type_id

    @api.depends('result_ids.result', 'result_ids.gpa', 'result_ids.line_ids.marks_entered')
    def _compute_result_stats(self):
        for rec in self:
            results = rec.result_ids
            rec.result_count = len(results)
            rec.pass_count = len(results.filtered(lambda r: r.result == 'pass'))
            rec.fail_count = rec.result_count - rec.pass_count
            rec.gpa5_count = len(results.filtered(lambda r: r.result == 'pass' and r.gpa >= 5.0))
            rec.pass_rate = round(rec.pass_count * 100.0 / rec.result_count, 1) if rec.result_count else 0.0
            rec.missing_marks_count = len(results.line_ids.filtered(lambda l: not l.marks_entered))

    def action_load_subjects(self):
        """Fill the routine with every subject of the selected classes."""
        for exam in self:
            existing = {(l.class_id.id, l.subject_id.id) for l in exam.subject_line_ids}
            vals = []
            for klass in exam.class_ids:
                for subject in klass.subject_ids:
                    if (klass.id, subject.id) in existing:
                        continue
                    vals.append((0, 0, {'class_id': klass.id, 'subject_id': subject.id, 'date': exam.date_start}))
            exam.subject_line_ids = vals

    def action_schedule(self):
        """Publish the routine and create one result sheet per student (used for admit cards and marks)."""
        for exam in self:
            if not exam.subject_line_ids:
                exam.action_load_subjects()
            if not exam.subject_line_ids:
                raise UserError(_('Add subjects to the routine of %s first.', exam.name))
        self.write({'state': 'scheduled'})
        self._generate_results()
        return True

    def _generate_results(self):
        Result = self.env['ism.exam.result']
        for exam in self:
            done = set(exam.result_ids.student_id.ids)
            students = self.env['ism.student'].search(
                [('class_id', 'in', exam.class_ids.ids), ('state', '=', 'active')])
            vals_list = []
            for student in students.filtered(lambda s: s.id not in done):
                lines = exam.subject_line_ids.filtered(
                    lambda l: l.class_id == student.class_id and student._takes_subject(l.subject_id))
                if not lines:
                    continue
                vals_list.append({
                    'exam_id': exam.id,
                    'student_id': student.id,
                    'class_id': student.class_id.id,
                    'section_id': student.section_id.id,
                    'group': student.group,
                    'line_ids': [(0, 0, l._result_line_vals(student)) for l in lines],
                })
            Result.create(vals_list)
        return True

    def action_start_marking(self):
        self._generate_results()
        self.filtered(lambda e: e.state in ('draft', 'scheduled')).write({'state': 'marking'})
        return self.action_view_results() if len(self) == 1 else True

    def action_compute_positions(self):
        for exam in self:
            for klass in exam.result_ids.class_id:
                results = exam.result_ids.filtered(lambda r: r.class_id == klass)
                key = lambda r: (r.result != 'pass', -r.gpa, -r.total_marks, r.roll_no or 0)  # noqa: E731
                for pos, result in enumerate(results.sorted(key), start=1):
                    result.position = pos
                for section in results.section_id:
                    in_section = results.filtered(lambda r: r.section_id == section)
                    for pos, result in enumerate(in_section.sorted(key), start=1):
                        result.section_position = pos
        return True

    def action_publish(self):
        for exam in self:
            if not exam.result_ids:
                raise UserError(_('No result sheet in %s yet.', exam.name))
        self.action_compute_positions()
        self.write({'state': 'published', 'publish_date': fields.Datetime.now()})
        for exam in self:
            exam.message_post(body=_('Results published: %(n)s students, pass rate %(rate)s%%.',
                                     n=exam.result_count, rate=exam.pass_rate))
        return True

    def action_unpublish(self):
        self.filtered(lambda e: e.state == 'published').write({'state': 'marking', 'publish_date': False})

    def action_cancel(self):
        self.write({'state': 'cancel'})

    def action_draft(self):
        self.write({'state': 'draft'})

    def action_generate_exam_fees(self):
        self.ensure_one()
        if not self.fee_type_id:
            raise UserError(_('Set the exam fee of %s first.', self.name))
        students = self.env['ism.student'].search(
            [('class_id', 'in', self.class_ids.ids), ('state', '=', 'active')])
        billed = self.env['account.move'].search([
            ('ism_exam_id', '=', self.id), ('state', '!=', 'cancel'),
        ]).ism_student_id
        moves = self.env['account.move']
        for student in students - billed:
            moves |= student._create_fee_invoice(
                [(self.fee_type_id, self.fee_type_id._get_amount(student=student))], 'exam', exam=self)
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'type': 'success', 'message': _('%s exam fee invoice(s) created.', len(moves))},
        }

    def action_view_results(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('ideal_school_management.action_ism_exam_result')
        action['domain'] = [('exam_id', '=', self.id)]
        action['context'] = {'default_exam_id': self.id, 'search_default_group_class': 1}
        return action

    def action_marks_entry(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('ideal_school_management.action_ism_marks_entry')
        action['context'] = {'default_exam_id': self.id}
        return action

    def action_send_results(self):
        self.ensure_one()
        if self.state != 'published':
            raise UserError(_('Publish the results of %s before sending them.', self.name))
        action = self.env['ir.actions.act_window']._for_xml_id('ideal_school_management.action_ism_result_send')
        action['context'] = {'default_result_ids': [(6, 0, self.result_ids.ids)]}
        return action

    def action_print_tabulation(self):
        self.ensure_one()
        if not self.result_ids:
            raise UserError(_('No result sheet in %s yet.', self.name))
        return self.env.ref('ideal_school_management.action_report_tabulation').report_action(self.result_ids)

    def action_print_marksheets(self):
        return self.env.ref('ideal_school_management.action_report_marksheet').report_action(self.result_ids)

    def action_print_admit_cards(self):
        self.ensure_one()
        if not self.result_ids:
            # teachers can print admit cards but cannot create result sheets themselves
            self.sudo()._generate_results()
        return self.env.ref('ideal_school_management.action_report_admit_card').report_action(self.result_ids)


class IsmExamSubject(models.Model):
    _name = 'ism.exam.subject'
    _description = 'Exam Routine Line'
    _order = 'date, start_time, class_id, subject_id'

    exam_id = fields.Many2one('ism.exam', required=True, ondelete='cascade', index=True)
    class_id = fields.Many2one('ism.class', string='Class', required=True)
    subject_id = fields.Many2one('ism.subject', string='Subject', required=True)
    date = fields.Date()
    start_time = fields.Float(default=10.0)
    end_time = fields.Float(default=13.0)
    room = fields.Char()
    invigilator_id = fields.Many2one('ism.teacher', string='Invigilator')
    examiner_id = fields.Many2one('ism.teacher', string='Examiner',
                                  help='Teacher responsible for marks entry of this subject.')
    full_marks = fields.Float(compute='_compute_marks', store=True, readonly=False)
    pass_marks = fields.Float(compute='_compute_marks', store=True, readonly=False)
    cq_full = fields.Float(string='CQ Full', compute='_compute_marks', store=True, readonly=False)
    cq_pass = fields.Float(string='CQ Pass', compute='_compute_marks', store=True, readonly=False)
    mcq_full = fields.Float(string='MCQ Full', compute='_compute_marks', store=True, readonly=False)
    mcq_pass = fields.Float(string='MCQ Pass', compute='_compute_marks', store=True, readonly=False)
    practical_full = fields.Float(string='Practical Full', compute='_compute_marks', store=True, readonly=False)
    practical_pass = fields.Float(string='Practical Pass', compute='_compute_marks', store=True, readonly=False)

    _exam_class_subject_uniq = models.Constraint(
        'UNIQUE(exam_id, class_id, subject_id)', 'A subject is listed twice for the same class in this exam.')

    @api.depends('subject_id')
    def _compute_marks(self):
        for rec in self:
            s = rec.subject_id
            rec.update({
                'full_marks': s.full_marks or 100, 'pass_marks': s.pass_marks or 33,
                'cq_full': s.cq_full, 'cq_pass': s.cq_pass, 'mcq_full': s.mcq_full, 'mcq_pass': s.mcq_pass,
                'practical_full': s.practical_full, 'practical_pass': s.practical_pass,
            })

    @api.constrains('full_marks', 'pass_marks', 'cq_full', 'mcq_full', 'practical_full')
    def _check_marks(self):
        for rec in self:
            parts = rec.cq_full + rec.mcq_full + rec.practical_full
            if parts and abs(parts - rec.full_marks) > 0.01:
                raise ValidationError(_('CQ + MCQ + Practical of %(subject)s must equal its full marks.',
                                        subject=rec.subject_id.name))
            if rec.pass_marks > rec.full_marks:
                raise ValidationError(_('Pass marks of %s are higher than its full marks.', rec.subject_id.name))

    def _result_line_vals(self, student):
        self.ensure_one()
        return {
            'subject_id': self.subject_id.id,
            'exam_subject_id': self.id,
            'full_marks': self.full_marks, 'pass_marks': self.pass_marks,
            'cq_full': self.cq_full, 'cq_pass': self.cq_pass,
            'mcq_full': self.mcq_full, 'mcq_pass': self.mcq_pass,
            'practical_full': self.practical_full, 'practical_pass': self.practical_pass,
            'is_optional': self.subject_id == student.optional_subject_id,
        }


class IsmExamResult(models.Model):
    _name = 'ism.exam.result'
    _description = 'Exam Result'
    _inherit = ['mail.thread', 'portal.mixin']
    _order = 'exam_id desc, class_id, position, roll_no, student_id'
    _rec_name = 'student_id'

    exam_id = fields.Many2one('ism.exam', required=True, ondelete='cascade', index=True)
    exam_type_id = fields.Many2one(related='exam_id.exam_type_id', store=True)
    student_id = fields.Many2one('ism.student', string='Student', required=True, index=True)
    student_code = fields.Char(related='student_id.student_code')
    roll_no = fields.Integer(related='student_id.roll_no', store=True)
    class_id = fields.Many2one('ism.class', string='Class', required=True, index=True)
    section_id = fields.Many2one('ism.section', string='Section', index=True)
    group = fields.Selection(GROUPS)
    academic_year_id = fields.Many2one(related='exam_id.academic_year_id', store=True)
    state = fields.Selection(related='exam_id.state', store=True)
    company_id = fields.Many2one(related='exam_id.company_id', store=True)
    line_ids = fields.One2many('ism.exam.result.line', 'result_id', string='Marks')
    total_marks = fields.Float(compute='_compute_totals', store=True, string='Total Obtained')
    total_full_marks = fields.Float(compute='_compute_totals', store=True, string='Total Full Marks')
    percentage = fields.Float(compute='_compute_totals', store=True, aggregator='avg')
    gpa = fields.Float(compute='_compute_totals', store=True, digits=(3, 2), aggregator='avg', string='GPA')
    gpa_without_optional = fields.Float(compute='_compute_totals', store=True, digits=(3, 2),
                                        string='GPA (without 4th)')
    grade_id = fields.Many2one('ism.grade', compute='_compute_totals', store=True, string='Grade')
    result = fields.Selection([('pass', 'Passed'), ('fail', 'Failed')], compute='_compute_totals', store=True)
    failed_subjects = fields.Integer(compute='_compute_totals', store=True)
    position = fields.Integer(string='Merit (Class)')
    section_position = fields.Integer(string='Merit (Section)')
    attendance_rate = fields.Float(string='Attendance (%)', compute='_compute_attendance_rate')
    remark = fields.Char(string='Class Teacher Remark')
    email_sent = fields.Datetime(readonly=True, copy=False)
    whatsapp_sent = fields.Datetime(string='WhatsApp Sent', readonly=True, copy=False)

    _exam_student_uniq = models.Constraint('UNIQUE(exam_id, student_id)', 'A student has two results in one exam.')

    @api.depends('line_ids.obtained_marks', 'line_ids.full_marks', 'line_ids.passed', 'line_ids.gpa',
                 'line_ids.is_optional', 'line_ids.subject_type', 'line_ids.gpa_group')
    def _compute_totals(self):
        Grade = self.env['ism.grade']
        for rec in self:
            lines = rec.line_ids
            rec.total_marks = sum(lines.mapped('obtained_marks'))
            rec.total_full_marks = sum(lines.mapped('full_marks'))
            rec.percentage = round(rec.total_marks * 100.0 / rec.total_full_marks, 2) if rec.total_full_marks else 0.0
            units = rec._gpa_units()
            compulsory = [u for u in units if not u['optional']]
            optional = [u for u in units if u['optional']]
            failed = [u for u in compulsory if not u['passed']]
            rec.failed_subjects = len(failed)
            if not compulsory or failed:
                rec.result = 'fail'
                rec.gpa = rec.gpa_without_optional = 0.0
                rec.grade_id = Grade._fail_grade()
                continue
            points = sum(u['gp'] for u in compulsory)
            bonus = sum(max(u['gp'] - 2.0, 0.0) for u in optional if u['passed'])
            rec.gpa_without_optional = round(points / len(compulsory), 2)
            rec.gpa = round(min((points + bonus) / len(compulsory), 5.0), 2)
            rec.result = 'pass'
            rec.grade_id = Grade._for_gpa(rec.gpa)

    def _gpa_units(self):
        """Subjects as counted for GPA: papers sharing a combined key form one subject (e.g. Bangla 1st + 2nd)."""
        self.ensure_one()
        Grade = self.env['ism.grade']
        groups = {}
        for line in self.line_ids.filtered(lambda l: l.subject_type != 'non_gpa'):
            key = line.gpa_group or 'subject-%s' % line.subject_id.id
            groups.setdefault(key, self.env['ism.exam.result.line'])
            groups[key] |= line
        units = []
        for lines in groups.values():
            full = sum(lines.mapped('full_marks'))
            obtained = sum(lines.mapped('obtained_marks'))
            passed = all(lines.mapped('passed'))
            grade = Grade._for_percent(obtained * 100.0 / full) if passed and full else Grade._fail_grade()
            units.append({
                'lines': lines, 'optional': any(lines.mapped('is_optional')), 'passed': passed,
                'gp': grade.gpa if passed else 0.0, 'grade': grade,
            })
        return units

    def _compute_attendance_rate(self):
        Line = self.env['ism.attendance.line']
        for rec in self:
            year = rec.academic_year_id
            domain = [('student_id', '=', rec.student_id.id), ('state', '=', 'done'), ('subject_id', '=', False)]
            if year:
                domain += [('date', '>=', year.date_start), ('date', '<=', min(year.date_end, rec.exam_id.date_end))]
            data = dict(Line._read_group(domain, ['status'], ['__count']))
            total = sum(data.values())
            present = data.get('present', 0) + data.get('late', 0)
            rec.attendance_rate = round(present * 100.0 / total, 1) if total else 0.0

    def _compute_access_url(self):
        super()._compute_access_url()
        for rec in self:
            rec.access_url = '/my/school/result/%s' % rec.id

    def _summary_text(self):
        self.ensure_one()
        status = _('Passed') if self.result == 'pass' else _('Failed (%s subject(s))', self.failed_subjects)
        return _('Dear Guardian, result of %(exam)s - %(student)s (ID %(code)s, %(klass)s, Roll %(roll)s): '
                 'GPA %(gpa).2f (%(grade)s), Total %(total)s/%(full)s, Merit %(position)s. %(status)s. '
                 '- %(school)s',
                 exam=self.exam_id.name, student=self.student_id.name, code=self.student_code,
                 klass=self.section_id.display_name or self.class_id.name, roll=self.roll_no, gpa=self.gpa,
                 grade=self.grade_id.name or '', total='%g' % self.total_marks, full='%g' % self.total_full_marks,
                 position=self.position or '-', status=status, school=self.company_id.name)

    def _marksheet_attachment(self):
        """PDF mark sheet stored as an attachment (for WhatsApp Cloud API documents)."""
        self.ensure_one()
        pdf, _fmt = self.env['ir.actions.report'].sudo()._render_qweb_pdf(
            'ideal_school_management.action_report_marksheet', self.ids)
        name = 'Marksheet-%s-%s.pdf' % (self.student_code, self.exam_id.name.replace('/', '-'))
        return self.env['ir.attachment'].sudo().create({
            'name': name, 'type': 'binary', 'datas': base64.b64encode(pdf), 'mimetype': 'application/pdf',
            'res_model': self._name, 'res_id': self.id,
        })

    def _send(self, email=True, whatsapp=True):
        """Send published results to guardians. Returns the WhatsApp messages created."""
        unpublished = self.filtered(lambda r: r.state != 'published')
        if unpublished:
            raise UserError(_('Publish the results before sending them (%s).',
                              ', '.join(unpublished.exam_id.mapped('name'))))
        template = self.env.ref('ideal_school_management.mail_template_result')
        cloud = self.env['ism.whatsapp.message']._get_mode() == 'cloud'
        messages = self.env['ism.whatsapp.message']
        now = fields.Datetime.now()
        for result in self:
            sent, mails = result.student_id._notify_guardians(
                lambda s, r=result: r._summary_text(), 'result', record=result, email_template=template,
                attachment=(lambda s, r=result: r._marksheet_attachment()) if cloud else False,
                whatsapp=whatsapp, email=email)
            messages |= sent
            vals = {}
            if mails:
                vals['email_sent'] = now
            if sent:
                vals['whatsapp_sent'] = now
            if vals:
                result.write(vals)
        return messages

    def action_send(self):
        action = self.env['ir.actions.act_window']._for_xml_id('ideal_school_management.action_ism_result_send')
        action['context'] = {'default_result_ids': [(6, 0, self.ids)]}
        return action

    def action_print(self):
        return self.env.ref('ideal_school_management.action_report_marksheet').report_action(self)


class IsmExamResultLine(models.Model):
    _name = 'ism.exam.result.line'
    _description = 'Subject Marks'
    _order = 'result_id, sequence, id'

    result_id = fields.Many2one('ism.exam.result', required=True, ondelete='cascade', index=True)
    exam_subject_id = fields.Many2one('ism.exam.subject', string='Routine Line', ondelete='set null')
    exam_id = fields.Many2one(related='result_id.exam_id', store=True, index=True)
    student_id = fields.Many2one(related='result_id.student_id', store=True, index=True)
    roll_no = fields.Integer(related='result_id.roll_no', store=True)
    class_id = fields.Many2one(related='result_id.class_id', store=True, index=True)
    section_id = fields.Many2one(related='result_id.section_id', store=True, index=True)
    state = fields.Selection(related='result_id.state', store=True)
    subject_id = fields.Many2one('ism.subject', string='Subject', required=True, index=True)
    sequence = fields.Integer(related='subject_id.sequence', store=True)
    subject_type = fields.Selection(related='subject_id.subject_type', store=True)
    gpa_group = fields.Char(related='subject_id.gpa_group', store=True)
    is_optional = fields.Boolean(string='4th Subject')
    full_marks = fields.Float(default=100)
    pass_marks = fields.Float(default=33)
    cq_full = fields.Float(string='CQ Full')
    cq_pass = fields.Float(string='CQ Pass')
    mcq_full = fields.Float(string='MCQ Full')
    mcq_pass = fields.Float(string='MCQ Pass')
    practical_full = fields.Float(string='Practical Full')
    practical_pass = fields.Float(string='Practical Pass')
    has_parts = fields.Boolean(compute='_compute_has_parts')
    cq_marks = fields.Float(string='CQ')
    mcq_marks = fields.Float(string='MCQ')
    practical_marks = fields.Float(string='Practical')
    marks = fields.Float(string='Marks', help='Total marks when the subject has no CQ / MCQ / Practical parts.')
    is_absent = fields.Boolean(string='Absent')
    marks_entered = fields.Boolean(readonly=True, copy=False)
    obtained_marks = fields.Float(compute='_compute_grade', store=True, string='Obtained')
    passed = fields.Boolean(compute='_compute_grade', store=True)
    grade_id = fields.Many2one('ism.grade', compute='_compute_grade', store=True, string='Grade')
    gpa = fields.Float(compute='_compute_grade', store=True, digits=(3, 2), string='Point')
    highest_marks = fields.Float(compute='_compute_highest_marks', string='Highest')

    @api.depends('cq_full', 'mcq_full', 'practical_full')
    def _compute_has_parts(self):
        for rec in self:
            rec.has_parts = bool(rec.cq_full or rec.mcq_full or rec.practical_full)

    @api.constrains('marks', 'cq_marks', 'mcq_marks', 'practical_marks', 'full_marks')
    def _check_marks(self):
        for rec in self:
            checks = [(rec.cq_marks, rec.cq_full, 'CQ'), (rec.mcq_marks, rec.mcq_full, 'MCQ'),
                      (rec.practical_marks, rec.practical_full, _('Practical'))] if rec.has_parts \
                else [(rec.marks, rec.full_marks, _('Marks'))]
            for value, full, label in checks:
                if value < 0 or value > full:
                    raise ValidationError(_('%(part)s of %(subject)s for %(student)s must be between 0 and %(full)s.',
                                            part=label, subject=rec.subject_id.name,
                                            student=rec.student_id.name, full='%g' % full))

    @api.depends('marks', 'cq_marks', 'mcq_marks', 'practical_marks', 'full_marks', 'pass_marks', 'is_absent',
                 'cq_pass', 'mcq_pass', 'practical_pass', 'cq_full', 'mcq_full', 'practical_full')
    def _compute_grade(self):
        Grade = self.env['ism.grade']
        fail = Grade._fail_grade()
        for rec in self:
            if rec.is_absent:
                obtained, passed = 0.0, False
            elif rec.has_parts:
                obtained = rec.cq_marks + rec.mcq_marks + rec.practical_marks
                passed = obtained >= rec.pass_marks and all(
                    value >= pass_mark for value, full, pass_mark in [
                        (rec.cq_marks, rec.cq_full, rec.cq_pass), (rec.mcq_marks, rec.mcq_full, rec.mcq_pass),
                        (rec.practical_marks, rec.practical_full, rec.practical_pass)] if full)
            else:
                obtained = rec.marks
                passed = obtained >= rec.pass_marks
            rec.obtained_marks = obtained
            rec.passed = passed
            grade = Grade._for_percent(obtained * 100.0 / rec.full_marks) if passed and rec.full_marks else fail
            rec.grade_id = grade
            rec.gpa = grade.gpa if passed else 0.0

    def _compute_highest_marks(self):
        data = self._read_group([('exam_id', 'in', self.exam_id.ids), ('subject_id', 'in', self.subject_id.ids)],
                                ['exam_id', 'class_id', 'subject_id'], ['obtained_marks:max'])
        highest = {(e.id, c.id, s.id): m for e, c, s, m in data}
        for rec in self:
            rec.highest_marks = highest.get((rec.exam_id.id, rec.class_id.id, rec.subject_id.id), 0.0)

    def write(self, vals):
        if {'marks', 'cq_marks', 'mcq_marks', 'practical_marks', 'is_absent'} & set(vals):
            locked = self.filtered(lambda l: l.state in ('published', 'cancel'))
            if locked:
                raise UserError(_('Results of %s are published: unpublish them to change marks.',
                                  ', '.join(locked.exam_id.mapped('name'))))
            vals['marks_entered'] = True
        return super().write(vals)
