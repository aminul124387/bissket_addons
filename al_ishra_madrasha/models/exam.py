from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class MadrashaExam(models.Model):
    _name = 'madrasha.exam'
    _description = 'Exam'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_start desc, id desc'

    name = fields.Char(required=True, tracking=True)
    exam_type = fields.Selection([
        ('class_test', 'Class Test'),
        ('monthly', 'Monthly Exam'),
        ('quarterly', 'First Term (Quarterly)'),
        ('half_yearly', 'Half Yearly'),
        ('annual', 'Annual / Final'),
        ('hifz_test', 'Hifz Test (Shunani)'),
        ('board', 'Board Exam (Befaq / Alia)'),
    ], default='half_yearly', required=True)
    academic_year_id = fields.Many2one('madrasha.academic.year', string='Academic Year',
                                       default=lambda self: self.env['madrasha.academic.year']._get_current())
    class_ids = fields.Many2many('madrasha.class', string='Classes', required=True)
    date_start = fields.Date(string='Start Date', required=True, default=fields.Date.context_today)
    date_end = fields.Date(string='End Date', required=True, default=fields.Date.context_today)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('scheduled', 'Scheduled'),
        ('marking', 'Marks Entry'),
        ('published', 'Result Published'),
        ('cancel', 'Cancelled'),
    ], default='draft', tracking=True, required=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    fee_type_id = fields.Many2one('madrasha.fee.type', string='Exam Fee', domain=[('category', '=', 'exam')])
    fee_amount = fields.Monetary(string='Exam Fee Amount')
    subject_line_ids = fields.One2many('madrasha.exam.subject', 'exam_id', string='Exam Timetable')
    result_ids = fields.One2many('madrasha.exam.result', 'exam_id', string='Results')
    result_count = fields.Integer(compute='_compute_result_stats')
    pass_count = fields.Integer(compute='_compute_result_stats')
    fail_count = fields.Integer(compute='_compute_result_stats')
    pass_rate = fields.Float(compute='_compute_result_stats', string='Pass Rate (%)')
    note = fields.Html()

    @api.constrains('date_start', 'date_end')
    def _check_dates(self):
        for rec in self:
            if rec.date_end < rec.date_start:
                raise ValidationError(_('The exam %s ends before it starts.', rec.name))

    @api.depends('result_ids.result')
    def _compute_result_stats(self):
        for rec in self:
            results = rec.result_ids.mapped('result')
            rec.result_count = len(results)
            rec.pass_count = results.count('pass')
            rec.fail_count = results.count('fail')
            rec.pass_rate = round(rec.pass_count * 100.0 / len(results), 1) if results else 0.0

    @api.onchange('fee_type_id')
    def _onchange_fee_type_id(self):
        if self.fee_type_id:
            self.fee_amount = self.fee_type_id.amount

    def action_load_subjects(self):
        """Fill the timetable with every subject of the selected classes."""
        for exam in self:
            existing = {(l.class_id.id, l.subject_id.id) for l in exam.subject_line_ids}
            vals = []
            day = exam.date_start
            for klass in exam.class_ids:
                for subject in klass.subject_ids:
                    if (klass.id, subject.id) in existing:
                        continue
                    vals.append((0, 0, {
                        'class_id': klass.id, 'subject_id': subject.id, 'date': day,
                        'full_marks': subject.full_marks, 'pass_marks': subject.pass_marks,
                    }))
            exam.subject_line_ids = vals

    def action_schedule(self):
        for exam in self:
            if not exam.subject_line_ids:
                exam.action_load_subjects()
            if not exam.subject_line_ids:
                raise UserError(_('Add subjects to the exam timetable of %s first.', exam.name))
        self.write({'state': 'scheduled'})

    def action_generate_results(self):
        """Create one result sheet per student with one line per subject of the student's class."""
        Result = self.env['madrasha.exam.result']
        for exam in self:
            if not exam.subject_line_ids:
                raise UserError(_('Add subjects to the exam timetable of %s first.', exam.name))
            done = set(exam.result_ids.student_id.ids)
            students = self.env['madrasha.student'].search(
                [('class_id', 'in', exam.class_ids.ids), ('state', '=', 'active')])
            for student in students.filtered(lambda s: s.id not in done):
                subjects = exam.subject_line_ids.filtered(lambda l: l.class_id == student.class_id)
                if not subjects:
                    continue
                Result.create({
                    'exam_id': exam.id,
                    'student_id': student.id,
                    'class_id': student.class_id.id,
                    'section_id': student.section_id.id,
                    'line_ids': [(0, 0, {
                        'subject_id': l.subject_id.id, 'full_marks': l.full_marks, 'pass_marks': l.pass_marks,
                    }) for l in subjects],
                })
            if exam.state in ('draft', 'scheduled'):
                exam.state = 'marking'
        return self.action_view_results()

    def action_compute_positions(self):
        for exam in self:
            for klass in exam.result_ids.class_id:
                results = exam.result_ids.filtered(lambda r: r.class_id == klass)
                ranked = results.sorted(lambda r: (r.result != 'pass', -r.gpa, -r.total_marks))
                for pos, result in enumerate(ranked, start=1):
                    result.position = pos

    def action_publish(self):
        for exam in self:
            if not exam.result_ids:
                raise UserError(_('Generate results for %s first.', exam.name))
        self.action_compute_positions()
        self.write({'state': 'published'})

    def action_cancel(self):
        self.write({'state': 'cancel'})

    def action_draft(self):
        self.write({'state': 'draft'})

    def action_generate_exam_fees(self):
        self.ensure_one()
        if not self.fee_type_id or self.fee_amount <= 0:
            raise UserError(_('Set the exam fee and amount first.'))
        students = self.env['madrasha.student'].search(
            [('class_id', 'in', self.class_ids.ids), ('state', '=', 'active')])
        billed = self.env['account.move'].search([
            ('madrasha_exam_id', '=', self.id), ('state', '!=', 'cancel'),
        ]).student_id
        moves = self.env['account.move']
        for student in students - billed:
            moves |= student._create_fee_invoice([(self.fee_type_id, self.fee_amount)], 'exam', exam=self)
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'type': 'success', 'message': _('%s exam fee invoice(s) created.', len(moves))},
        }

    def action_view_results(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('al_ishra_madrasha.action_madrasha_exam_result')
        action['domain'] = [('exam_id', '=', self.id)]
        action['context'] = {'default_exam_id': self.id}
        return action

    def action_print_results(self):
        return self.env.ref('al_ishra_madrasha.action_report_result_card').report_action(self.result_ids)


class MadrashaExamSubject(models.Model):
    _name = 'madrasha.exam.subject'
    _description = 'Exam Timetable Line'
    _order = 'date, start_time, class_id'

    exam_id = fields.Many2one('madrasha.exam', required=True, ondelete='cascade', index=True)
    class_id = fields.Many2one('madrasha.class', string='Class', required=True)
    subject_id = fields.Many2one('madrasha.subject', string='Subject', required=True)
    date = fields.Date()
    start_time = fields.Float(default=9.0)
    end_time = fields.Float(default=12.0)
    room = fields.Char()
    invigilator_id = fields.Many2one('madrasha.teacher', string='Invigilator')
    full_marks = fields.Float(default=100)
    pass_marks = fields.Float(default=33)

    _exam_class_subject_uniq = models.Constraint(
        'UNIQUE(exam_id, class_id, subject_id)', 'A subject is listed twice for the same class in this exam.')


class MadrashaExamResult(models.Model):
    _name = 'madrasha.exam.result'
    _description = 'Exam Result'
    _inherit = ['mail.thread']
    _order = 'exam_id desc, class_id, position, student_id'
    _rec_name = 'student_id'

    exam_id = fields.Many2one('madrasha.exam', required=True, ondelete='cascade', index=True)
    student_id = fields.Many2one('madrasha.student', string='Student', required=True, index=True)
    registration_no = fields.Char(related='student_id.registration_no')
    roll_no = fields.Integer(related='student_id.roll_no')
    class_id = fields.Many2one('madrasha.class', string='Class', required=True, index=True)
    section_id = fields.Many2one('madrasha.section', string='Section')
    student_type_id = fields.Many2one(related='class_id.student_type_id', store=True)
    academic_year_id = fields.Many2one(related='exam_id.academic_year_id', store=True)
    state = fields.Selection(related='exam_id.state', store=True)
    line_ids = fields.One2many('madrasha.exam.result.line', 'result_id', string='Marks')
    total_marks = fields.Float(compute='_compute_totals', store=True, string='Obtained')
    total_full_marks = fields.Float(compute='_compute_totals', store=True, string='Full Marks')
    percentage = fields.Float(compute='_compute_totals', store=True, aggregator='avg')
    gpa = fields.Float(compute='_compute_totals', store=True, digits=(3, 2), aggregator='avg', string='GPA')
    grade_id = fields.Many2one('madrasha.grade', compute='_compute_totals', store=True, string='Grade')
    result = fields.Selection([('pass', 'Pass'), ('fail', 'Fail')], compute='_compute_totals', store=True)
    position = fields.Integer(string='Merit Position')
    remark = fields.Char()

    _exam_student_uniq = models.Constraint('UNIQUE(exam_id, student_id)', 'A student has two results in one exam.')

    @api.depends('line_ids.obtained_marks', 'line_ids.full_marks', 'line_ids.passed', 'line_ids.gpa')
    def _compute_totals(self):
        Grade = self.env['madrasha.grade']
        for rec in self:
            lines = rec.line_ids
            rec.total_marks = sum(lines.mapped('obtained_marks'))
            rec.total_full_marks = sum(lines.mapped('full_marks'))
            rec.percentage = round(rec.total_marks * 100.0 / rec.total_full_marks, 2) if rec.total_full_marks else 0.0
            failed = not lines or any(not l.passed for l in lines)
            rec.result = 'fail' if failed else 'pass'
            if failed:
                rec.gpa = 0.0
                rec.grade_id = Grade.search([('is_fail', '=', True)], limit=1)
            else:
                rec.gpa = round(sum(lines.mapped('gpa')) / len(lines), 2)
                rec.grade_id = Grade._for_percent(rec.percentage)

    def action_print(self):
        return self.env.ref('al_ishra_madrasha.action_report_result_card').report_action(self)


class MadrashaExamResultLine(models.Model):
    _name = 'madrasha.exam.result.line'
    _description = 'Subject Marks'
    _order = 'result_id, id'

    result_id = fields.Many2one('madrasha.exam.result', required=True, ondelete='cascade', index=True)
    subject_id = fields.Many2one('madrasha.subject', string='Subject', required=True)
    full_marks = fields.Float(default=100)
    pass_marks = fields.Float(default=33)
    obtained_marks = fields.Float(string='Marks')
    is_absent = fields.Boolean(string='Absent')
    passed = fields.Boolean(compute='_compute_grade', store=True)
    grade_id = fields.Many2one('madrasha.grade', compute='_compute_grade', store=True, string='Grade')
    gpa = fields.Float(compute='_compute_grade', store=True, digits=(3, 2), string='Point')

    @api.constrains('obtained_marks', 'full_marks')
    def _check_marks(self):
        for rec in self:
            if rec.obtained_marks < 0 or rec.obtained_marks > rec.full_marks:
                raise ValidationError(_('Marks of %(subject)s must be between 0 and %(full)s.',
                                        subject=rec.subject_id.name, full=rec.full_marks))

    @api.depends('obtained_marks', 'full_marks', 'pass_marks', 'is_absent')
    def _compute_grade(self):
        Grade = self.env['madrasha.grade']
        for rec in self:
            marks = 0.0 if rec.is_absent else rec.obtained_marks
            rec.passed = not rec.is_absent and marks >= rec.pass_marks
            percent = marks * 100.0 / rec.full_marks if rec.full_marks else 0.0
            grade = Grade._for_percent(percent) if rec.passed else Grade.search([('is_fail', '=', True)], limit=1)
            rec.grade_id = grade
            rec.gpa = grade.gpa if rec.passed else 0.0
