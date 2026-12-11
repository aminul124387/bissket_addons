import re

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .school_config import BLOOD_GROUPS, DIVISIONS, GENDERS, GROUPS, RELIGIONS, SHIFTS, VERSIONS

FEE_CATEGORIES = [
    ('admission', 'Admission Fee'),
    ('session', 'Session / Annual Fee'),
    ('monthly', 'Monthly Tuition Fee'),
    ('exam', 'Exam Fee'),
    ('certificate', 'Certificate Fee'),
    ('transport', 'Transport'),
    ('other', 'Other'),
]


class IsmStudent(models.Model):
    _name = 'ism.student'
    _description = 'Student'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'image.mixin']
    _order = 'class_sequence, section_id, roll_no, name'

    name = fields.Char(required=True, tracking=True)
    name_bn = fields.Char(string='Name (Bangla)')
    student_code = fields.Char(string='Student ID', readonly=True, copy=False, default='New', index=True)
    roll_no = fields.Integer(string='Roll No.', tracking=True)
    state = fields.Selection([
        ('active', 'Studying'),
        ('suspended', 'Suspended'),
        ('transferred', 'Transferred (TC)'),
        ('passed_out', 'Passed Out (Alumni)'),
        ('dropped', 'Dropped Out'),
    ], default='active', required=True, tracking=True, index=True)
    active = fields.Boolean(default=True)
    color = fields.Integer()
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    currency_id = fields.Many2one(related='company_id.currency_id')

    # Academic
    academic_year_id = fields.Many2one('ism.academic.year', string='Session',
                                       default=lambda self: self.env['ism.academic.year']._get_current())
    class_id = fields.Many2one('ism.class', string='Class', required=True, tracking=True, index=True)
    class_sequence = fields.Integer(related='class_id.sequence', store=True)
    section_id = fields.Many2one('ism.section', string='Section', tracking=True, index=True,
                                 domain="[('class_id', '=', class_id)]")
    shift = fields.Selection(related='section_id.shift', store=True)
    version = fields.Selection(related='section_id.version', store=True)
    has_groups = fields.Boolean(related='class_id.has_groups')
    group = fields.Selection(GROUPS, tracking=True)
    optional_subject_id = fields.Many2one('ism.subject', string='4th Subject',
                                          domain="[('subject_type', '=', 'optional'), ('class_ids', 'in', class_id)]")
    admission_date = fields.Date(default=fields.Date.context_today)
    admission_id = fields.Many2one('ism.admission', string='Admission Application', readonly=True, copy=False)
    previous_school = fields.Char()
    scholarship_percent = fields.Float(string='Waiver / Scholarship (%)', tracking=True,
                                       help='Discount on fees marked "Apply Waiver" (e.g. monthly tuition).')
    board_registration_no = fields.Char(string='Board Registration No.', help='SSC / HSC registration.')

    # Personal
    gender = fields.Selection(GENDERS, default='male', required=True)
    religion = fields.Selection(RELIGIONS, default='islam', required=True)
    date_of_birth = fields.Date()
    age = fields.Integer(compute='_compute_age')
    blood_group = fields.Selection(BLOOD_GROUPS)
    birth_reg_no = fields.Char(string='Birth Registration No.', help='17-digit Online Birth Registration number.')
    nationality_id = fields.Many2one('res.country', string='Nationality',
                                     default=lambda self: self.env.ref('base.bd', raise_if_not_found=False))
    special_needs = fields.Char(string='Special Needs / Health Note')

    # Family
    father_name = fields.Char()
    father_name_bn = fields.Char(string="Father's Name (Bangla)")
    father_nid = fields.Char(string="Father's NID")
    mother_name = fields.Char()
    mother_name_bn = fields.Char(string="Mother's Name (Bangla)")
    mother_nid = fields.Char(string="Mother's NID")
    guardian_ids = fields.Many2many('ism.guardian', 'ism_student_guardian_rel', 'student_id', 'guardian_id',
                                    string='Guardians')
    primary_guardian_id = fields.Many2one('ism.guardian', string='Primary Guardian', tracking=True,
                                          domain="[('id', 'in', guardian_ids)]",
                                          help='Receives invoices, results, alerts and meeting invitations.')
    guardian_mobile = fields.Char(related='primary_guardian_id.mobile', string='Guardian Mobile')
    guardian_email = fields.Char(related='primary_guardian_id.email', string='Guardian E-mail')

    # Address
    present_address = fields.Char(string='Village / Road / House')
    post_office = fields.Char()
    upazila = fields.Char(string='Upazila / Thana')
    district = fields.Char()
    division = fields.Selection(DIVISIONS)
    permanent_address = fields.Text()

    # Billing
    partner_id = fields.Many2one('res.partner', string='Billing Contact', compute='_compute_partner_id', store=True,
                                 readonly=False, help='Primary guardian contact; invoices are addressed to it.')

    # Activity
    attendance_line_ids = fields.One2many('ism.attendance.line', 'student_id', string='Attendance')
    attendance_rate = fields.Float(string='Attendance (%)', compute='_compute_attendance')
    present_days = fields.Integer(compute='_compute_attendance')
    absent_days = fields.Integer(compute='_compute_attendance')
    result_ids = fields.One2many('ism.exam.result', 'student_id', string='Results')
    result_count = fields.Integer(compute='_compute_counts')
    submission_ids = fields.One2many('ism.homework.submission', 'student_id', string='Homework')
    homework_pending = fields.Integer(compute='_compute_counts', string='Homework Pending')
    certificate_ids = fields.One2many('ism.certificate', 'student_id', string='Certificates')
    certificate_count = fields.Integer(compute='_compute_counts')
    meeting_count = fields.Integer(compute='_compute_counts')
    document_ids = fields.One2many('ism.student.document', 'student_id', string='Documents')
    note = fields.Html()

    # Fees
    invoice_ids = fields.One2many('account.move', 'ism_student_id', string='Fee Invoices',
                                  groups='ideal_school_management.group_school_office')
    invoice_count = fields.Integer(compute='_compute_fees', groups='ideal_school_management.group_school_office')
    fee_billed = fields.Monetary(compute='_compute_fees', string='Total Billed',
                                 groups='ideal_school_management.group_school_office')
    fee_due = fields.Monetary(compute='_compute_fees', string='Fee Due', search='_search_fee_due',
                              groups='ideal_school_management.group_school_office')

    _student_code_uniq = models.Constraint('UNIQUE(student_code)', 'Student ID must be unique.')

    @api.constrains('birth_reg_no')
    def _check_birth_reg_no(self):
        for rec in self:
            if rec.birth_reg_no and not re.fullmatch(r'\d{17}', rec.birth_reg_no.strip()):
                raise ValidationError(_('Birth registration number of %s must have 17 digits.', rec.name))

    @api.constrains('roll_no', 'class_id', 'section_id', 'academic_year_id', 'state')
    def _check_roll_unique(self):
        for rec in self.filtered(lambda s: s.roll_no and s.state == 'active'):
            if self.search_count([
                ('id', '!=', rec.id), ('state', '=', 'active'), ('roll_no', '=', rec.roll_no),
                ('class_id', '=', rec.class_id.id), ('section_id', '=', rec.section_id.id),
                ('academic_year_id', '=', rec.academic_year_id.id),
            ]):
                raise ValidationError(_('Roll %(roll)s is already used in %(where)s.', roll=rec.roll_no,
                                        where=rec.section_id.display_name or rec.class_id.name))

    @api.constrains('primary_guardian_id', 'guardian_ids')
    def _check_primary_guardian(self):
        for rec in self:
            if rec.primary_guardian_id and rec.primary_guardian_id not in rec.guardian_ids:
                raise ValidationError(_('The primary guardian of %s must be one of the guardians.', rec.name))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('student_code', 'New') == 'New':
                vals['student_code'] = self.env['ir.sequence'].next_by_code('ism.student') or 'New'
        students = super().create(vals_list)
        for student in students:
            if student.guardian_ids and not student.primary_guardian_id:
                student.primary_guardian_id = student.guardian_ids[0]
            if not student.roll_no:
                student.roll_no = student._next_roll_no()
        return students

    def write(self, vals):
        res = super().write(vals)
        if 'guardian_ids' in vals:
            for student in self.filtered(lambda s: s.guardian_ids and s.primary_guardian_id not in s.guardian_ids):
                student.primary_guardian_id = student.guardian_ids[0]
        return res

    def _next_roll_no(self):
        self.ensure_one()
        domain = [('class_id', '=', self.class_id.id), ('id', '!=', self.id), ('state', '=', 'active'),
                  ('section_id', '=', self.section_id.id), ('academic_year_id', '=', self.academic_year_id.id)]
        return max(self.search(domain).mapped('roll_no') or [0]) + 1

    @api.depends('primary_guardian_id.partner_id')
    def _compute_partner_id(self):
        # guardians get their contact on creation, so no write is needed here
        for rec in self:
            if rec.primary_guardian_id.partner_id:
                rec.partner_id = rec.primary_guardian_id.partner_id
            elif not rec.partner_id:
                rec.partner_id = False

    def _ensure_partner(self):
        """Billing contact: the primary guardian; a contact for the student itself as last resort."""
        for rec in self.filtered(lambda s: not s.partner_id):
            if rec.primary_guardian_id:
                rec.primary_guardian_id._ensure_partner()
                rec.partner_id = rec.primary_guardian_id.partner_id
            else:
                rec.partner_id = self.env['res.partner'].sudo().create({
                    'name': rec.name, 'company_id': False, 'customer_rank': 1,
                    'comment': _('Student %s (no guardian on file)', rec.student_code),
                })

    @api.depends('date_of_birth')
    def _compute_age(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.age = relativedelta(today, rec.date_of_birth).years if rec.date_of_birth else 0

    def _compute_attendance(self):
        data = self.env['ism.attendance.line']._read_group(
            [('student_id', 'in', self.ids), ('state', '=', 'done')], ['student_id', 'status'], ['__count'])
        counts = {}
        for student, status, n in data:
            counts.setdefault(student.id, {})[status] = n
        for rec in self:
            c = counts.get(rec.id, {})
            present = c.get('present', 0) + c.get('late', 0)
            total = sum(c.values())
            rec.present_days = present
            rec.absent_days = c.get('absent', 0)
            rec.attendance_rate = round(present * 100.0 / total, 1) if total else 0.0

    def _compute_counts(self):
        def counter(model, domain):
            return {r.id: n for r, n in self.env[model]._read_group(domain, ['student_id'], ['__count'])}
        ids = [('student_id', 'in', self.ids)]
        results = counter('ism.exam.result', ids)
        homework = counter('ism.homework.submission', ids + [('status', 'in', ('pending', 'missing')),
                                                            ('homework_state', '=', 'assigned')])
        certificates = counter('ism.certificate', ids)
        meetings = counter('ism.meeting', ids)
        for rec in self:
            rec.result_count = results.get(rec.id, 0)
            rec.homework_pending = homework.get(rec.id, 0)
            rec.certificate_count = certificates.get(rec.id, 0)
            rec.meeting_count = meetings.get(rec.id, 0)

    def _compute_fees(self):
        for rec in self:
            moves = rec.invoice_ids.filtered(lambda m: m.state == 'posted' and m.move_type == 'out_invoice')
            rec.invoice_count = len(rec.invoice_ids)
            rec.fee_billed = sum(moves.mapped('amount_total'))
            rec.fee_due = sum(moves.mapped('amount_residual'))

    def _fee_due_sudo(self):
        self.ensure_one()
        moves = self.sudo().invoice_ids.filtered(lambda m: m.state == 'posted' and m.move_type == 'out_invoice')
        return sum(moves.mapped('amount_residual'))

    @api.onchange('class_id')
    def _onchange_class_id(self):
        if self.section_id and self.section_id.class_id != self.class_id:
            self.section_id = False
        if not self.class_id.has_groups:
            self.group = False
        if self.optional_subject_id and self.class_id not in self.optional_subject_id.class_ids:
            self.optional_subject_id = False

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _takes_subject(self, subject):
        """True if the student sits this subject (group, religion and 4th subject rules)."""
        self.ensure_one()
        if subject.subject_type == 'optional':
            return subject == self.optional_subject_id
        if subject.group and self.class_id.has_groups and subject.group != self.group:
            return False
        if subject.religion and subject.religion != self.religion:
            return False
        return True

    def _guardians_to_notify(self):
        self.ensure_one()
        return self.primary_guardian_id or self.guardian_ids[:1]

    def _notify_guardians(self, body, purpose, record=False, email_template=False, attachment=False,
                          whatsapp=True, email=True):
        """Send a message to the primary guardian by WhatsApp and/or e-mail.

        :return: (whatsapp messages created, number of e-mails sent)
        """
        messages = self.env['ism.whatsapp.message']
        mails = 0
        for student in self:
            for guardian in student._guardians_to_notify():
                if whatsapp and guardian._whatsapp_number():
                    messages |= messages._queue([{
                        'recipient': guardian.name, 'guardian_id': guardian.id, 'student_id': student.id,
                        'number': guardian._whatsapp_number(), 'body': body(student) if callable(body) else body,
                        'purpose': purpose, 'attachment_id': attachment(student).id if callable(attachment)
                        else (attachment.id if attachment else False),
                        'res_model': record._name if record else student._name,
                        'res_id': record.id if record else student.id,
                    }])
                if email and email_template and guardian.email and record:
                    email_template.send_mail(record.id, email_values={
                        'recipient_ids': [(4, guardian.partner_id.id)]})
                    mails += 1
        return messages, mails

    # ------------------------------------------------------------------
    # Fees
    # ------------------------------------------------------------------
    def _create_fee_invoice(self, fee_lines, category, fee_month=False, exam=False, admission=False,
                            invoice_date=False, post=True):
        """Create a customer invoice for this student.

        :param fee_lines: list of (ism.fee.type record, amount)
        """
        self.ensure_one()
        self._ensure_partner()
        lines = []
        for fee_type, amount in fee_lines:
            if amount <= 0:
                continue
            label = fee_type.name
            if fee_month:
                label = '%s - %s' % (label, fields.Date.to_date(fee_month).strftime('%B %Y'))
            if exam:
                label = '%s - %s' % (label, exam.name)
            lines.append((0, 0, {
                'product_id': fee_type._get_product().id,
                'name': label,
                'quantity': 1,
                'price_unit': amount,
                'tax_ids': [(5, 0, 0)],
            }))
        if not lines:
            return self.env['account.move']
        move = self.env['account.move'].with_company(self.company_id).create({
            'move_type': 'out_invoice',
            'partner_id': self.partner_id.id,
            'company_id': self.company_id.id,
            'invoice_date': invoice_date or fields.Date.context_today(self),
            'ism_student_id': self.id,
            'ism_class_id': self.class_id.id,
            'ism_section_id': self.section_id.id,
            'ism_fee_category': category,
            'ism_fee_month': fee_month or False,
            'ism_exam_id': exam.id if exam else False,
            'ism_admission_id': admission.id if admission else False,
            'invoice_line_ids': lines,
        })
        if post:
            move.action_post()
        return move

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def _action(self, xmlid, domain, context=None):
        action = self.env['ir.actions.act_window']._for_xml_id(xmlid)
        action['domain'] = domain
        action['context'] = context or {}
        return action

    def _search_fee_due(self, operator, value):
        if operator not in ('>', '>=', '=', '!=') or not isinstance(value, (int, float)):
            return NotImplemented
        groups = self.env['account.move']._read_group(
            [('ism_student_id', '!=', False), ('move_type', '=', 'out_invoice'), ('state', '=', 'posted')],
            ['ism_student_id'], ['amount_residual:sum'])
        due = {student.id: amount for student, amount in groups}
        import operator as op
        cmp = {'>': op.gt, '>=': op.ge, '=': op.eq, '!=': op.ne}[operator]
        ids = [sid for sid, amount in due.items() if cmp(amount, value)]
        if cmp(0, value):
            return ['|', ('id', 'in', ids), ('id', 'not in', list(due))]
        return [('id', 'in', ids)]

    def action_view_invoices(self):
        self.ensure_one()
        return self._action('ideal_school_management.action_ism_fee_invoice', [('ism_student_id', '=', self.id)],
                            {'default_ism_student_id': self.id, 'default_move_type': 'out_invoice',
                             'default_partner_id': self.partner_id.id})

    def action_view_attendance(self):
        self.ensure_one()
        return self._action('ideal_school_management.action_ism_attendance_line', [('student_id', '=', self.id)])

    def action_view_results(self):
        self.ensure_one()
        return self._action('ideal_school_management.action_ism_exam_result', [('student_id', '=', self.id)])

    def action_view_homework(self):
        self.ensure_one()
        return self._action('ideal_school_management.action_ism_homework_submission',
                            [('student_id', '=', self.id)])

    def action_view_certificates(self):
        self.ensure_one()
        return self._action('ideal_school_management.action_ism_certificate', [('student_id', '=', self.id)],
                            {'default_student_id': self.id})

    def action_view_meetings(self):
        self.ensure_one()
        return self._action('ideal_school_management.action_ism_meeting', [('student_id', '=', self.id)],
                            {'default_student_id': self.id,
                             'default_guardian_id': self.primary_guardian_id.id,
                             'default_teacher_id': self.section_id.teacher_id.id or self.class_id.class_teacher_id.id})

    def action_generate_fees(self):
        action = self.env['ir.actions.act_window']._for_xml_id('ideal_school_management.action_ism_fee_generate')
        action['context'] = {'default_student_ids': [(6, 0, self.ids)]}
        return action

    def action_send_due_reminder(self):
        template = self.env.ref('ideal_school_management.mail_template_fee_due')
        currency = self.env.company.currency_id
        whatsapp = self.env['ism.whatsapp.message']
        mails = 0
        for student in self:
            moves = student.sudo().invoice_ids.filtered(
                lambda m: m.state == 'posted' and m.payment_state in ('not_paid', 'partial'))
            if not moves:
                continue
            due = sum(moves.mapped('amount_residual'))
            body = _('Dear Guardian, fee of %(student)s (%(code)s, %(klass)s) is due: %(amount)s. '
                     'Please pay at the school office or online. - %(school)s',
                     student=student.name, code=student.student_code, klass=student.class_id.name,
                     amount='%s %s' % (currency.symbol, '{:,.2f}'.format(due)), school=student.company_id.name)
            messages, sent = student._notify_guardians(body, 'fee', record=moves[0], email_template=template)
            whatsapp |= messages
            mails += sent
        return self._notification_or_outbox(whatsapp, _('%s due reminder e-mail(s) sent.', mails))

    @api.model
    def _notification_or_outbox(self, messages, message):
        pending = messages.filtered(lambda m: m.state == 'pending')
        if pending:
            return self.env['ism.whatsapp.message']._action_outbox(pending)
        failed = messages.filtered(lambda m: m.state == 'failed')
        if failed:
            message += ' ' + _('%s WhatsApp message(s) failed, see WhatsApp Outbox.', len(failed))
        elif messages:
            message += ' ' + _('%s WhatsApp message(s) sent.', len(messages))
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'type': 'warning' if failed else 'success', 'message': message, 'sticky': bool(failed)},
        }

    def action_print_id_card(self):
        return self.env.ref('ideal_school_management.action_report_student_id_card').report_action(self)

    def action_promote(self):
        """Move active students to the next class (by sequence); the last class passes out."""
        for student in self.filtered(lambda s: s.state == 'active'):
            next_class = student.class_id._next_class()
            if not next_class:
                student.state = 'passed_out'
                student.message_post(body=_('Passed out from %s.', student.class_id.name))
                continue
            section = self.env['ism.section'].search([
                ('class_id', '=', next_class.id), ('name', '=', student.section_id.name),
                ('shift', '=', student.section_id.shift), ('version', '=', student.section_id.version),
            ], limit=1)
            student.write({'class_id': next_class.id, 'section_id': section.id, 'roll_no': 0,
                           'optional_subject_id': False,
                           'group': student.group if next_class.has_groups else False})
            student.roll_no = student._next_roll_no()
            student.message_post(body=_('Promoted to %s.', next_class.name))

    def action_grant_portal(self):
        guardians = self.guardian_ids
        if not guardians:
            raise UserError(_('Add a guardian first.'))
        return guardians.action_grant_portal()


class IsmStudentDocument(models.Model):
    _name = 'ism.student.document'
    _description = 'Student Document'
    _order = 'id desc'

    student_id = fields.Many2one('ism.student', required=True, ondelete='cascade', index=True)
    document_type = fields.Selection([
        ('birth_certificate', 'Birth Certificate'),
        ('transfer_certificate', 'Transfer Certificate (previous school)'),
        ('testimonial', 'Testimonial'),
        ('marksheet', 'Previous Mark Sheet'),
        ('photo', 'Photo'),
        ('guardian_nid', 'Guardian NID'),
        ('vaccination', 'Vaccination Card'),
        ('other', 'Other'),
    ], required=True, default='birth_certificate')
    name = fields.Char(string='Description')
    file = fields.Binary(attachment=True, required=True)
    file_name = fields.Char()
