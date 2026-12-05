from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .madrasha_config import BLOOD_GROUPS, GENDERS

RESIDENTIAL = [
    ('residential', 'Residential (Hostel)'),
    ('non_residential', 'Non-Residential'),
    ('day', 'Day Scholar'),
]

FEE_CATEGORIES = [
    ('admission', 'Admission Fee'),
    ('monthly', 'Monthly Fee'),
    ('exam', 'Exam Fee'),
    ('hostel', 'Hostel / Boarding'),
    ('transport', 'Transport'),
    ('book', 'Books & Stationery'),
    ('other', 'Other'),
]


class MadrashaStudent(models.Model):
    _name = 'madrasha.student'
    _description = 'Student'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'image.mixin']
    _order = 'class_id, roll_no, name'

    name = fields.Char(required=True, tracking=True)
    name_bn = fields.Char(string='Name (Bangla / Arabic)')
    registration_no = fields.Char(string='Registration No.', readonly=True, copy=False, default='New', index=True)
    roll_no = fields.Integer(string='Roll No.')
    active = fields.Boolean(default=True)
    color = fields.Integer()
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    state = fields.Selection([
        ('active', 'Studying'),
        ('suspended', 'Suspended'),
        ('transferred', 'Transferred'),
        ('graduated', 'Graduated (Alumni)'),
        ('dropped', 'Dropped Out'),
    ], default='active', required=True, tracking=True)

    # Academic
    class_id = fields.Many2one('madrasha.class', string='Class', required=True, tracking=True, index=True)
    section_id = fields.Many2one('madrasha.section', string='Section', tracking=True,
                                 domain="[('class_id', '=', class_id)]")
    student_type_id = fields.Many2one(related='class_id.student_type_id', store=True, string='Student Type',
                                      index=True)
    is_hifz = fields.Boolean(related='student_type_id.is_hifz')
    academic_year_id = fields.Many2one('madrasha.academic.year', string='Academic Year',
                                       default=lambda self: self.env['madrasha.academic.year']._get_current())
    admission_date = fields.Date(default=fields.Date.context_today)
    admission_id = fields.Many2one('madrasha.admission', string='Admission Application', readonly=True, copy=False)
    residential_status = fields.Selection(RESIDENTIAL, default='non_residential', required=True)
    previous_institute = fields.Char()
    scholarship_percent = fields.Float(string='Scholarship / Discount (%)', tracking=True,
                                       help='Discount applied on fees marked "Apply Scholarship" (monthly fee, hostel...).')

    # Personal
    gender = fields.Selection(GENDERS, default='male', required=True)
    date_of_birth = fields.Date()
    age = fields.Integer(compute='_compute_age')
    blood_group = fields.Selection(BLOOD_GROUPS)
    birth_cert_no = fields.Char(string='Birth Certificate No.')
    nationality_id = fields.Many2one('res.country', string='Nationality',
                                     default=lambda self: self.env.ref('base.bd', raise_if_not_found=False))

    # Family
    father_name = fields.Char()
    father_phone = fields.Char()
    father_occupation = fields.Char()
    mother_name = fields.Char()
    mother_phone = fields.Char()
    guardian_name = fields.Char()
    guardian_relation = fields.Char(default='Father')
    guardian_phone = fields.Char(tracking=True)
    guardian_email = fields.Char()
    present_address = fields.Text()
    permanent_address = fields.Text()

    # Other
    awards = fields.Text(string='Awards & Achievements')
    remarks = fields.Html()
    partner_id = fields.Many2one('res.partner', string='Billing Contact', readonly=True, copy=False,
                                 help='Contact used on fee invoices (created automatically).')

    # Hifz
    hifz_log_ids = fields.One2many('madrasha.hifz.log', 'student_id', string='Hifz Log')
    current_para = fields.Integer(string='Current Para (Juz)', compute='_compute_current_para', store=True)
    completed_paras = fields.Integer(string='Completed Paras', tracking=True)

    # Attendance / results
    attendance_line_ids = fields.One2many('madrasha.attendance.line', 'student_id', string='Attendance')
    attendance_rate = fields.Float(string='Attendance (%)', compute='_compute_attendance')
    present_days = fields.Integer(compute='_compute_attendance')
    absent_days = fields.Integer(compute='_compute_attendance')
    result_ids = fields.One2many('madrasha.exam.result', 'student_id', string='Exam Results')
    result_count = fields.Integer(compute='_compute_result_count')

    # Fees
    invoice_ids = fields.One2many('account.move', 'student_id', string='Fee Invoices',
                                  groups='al_ishra_madrasha.group_madrasha_accountant')
    invoice_count = fields.Integer(compute='_compute_fees', groups='al_ishra_madrasha.group_madrasha_accountant')
    fee_billed = fields.Monetary(compute='_compute_fees', string='Total Billed',
                                 groups='al_ishra_madrasha.group_madrasha_accountant')
    fee_due = fields.Monetary(compute='_compute_fees', string='Fee Due',
                              groups='al_ishra_madrasha.group_madrasha_accountant')

    _registration_no_uniq = models.Constraint('UNIQUE(registration_no)', 'Registration number must be unique.')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('registration_no', 'New') == 'New':
                vals['registration_no'] = self.env['ir.sequence'].next_by_code('madrasha.student') or 'New'
        students = super().create(vals_list)
        for student in students:
            if not student.roll_no:
                student.roll_no = student._next_roll_no()
        students._ensure_partner()
        return students

    def write(self, vals):
        res = super().write(vals)
        if {'name', 'guardian_phone', 'guardian_email', 'present_address'} & set(vals):
            for student in self.filtered('partner_id'):
                student.partner_id.sudo().write(student._partner_vals())
        return res

    def _next_roll_no(self):
        self.ensure_one()
        domain = [('class_id', '=', self.class_id.id), ('id', '!=', self.id), ('state', '=', 'active')]
        if self.section_id:
            domain.append(('section_id', '=', self.section_id.id))
        return max(self.search(domain).mapped('roll_no') or [0]) + 1

    def _partner_vals(self):
        self.ensure_one()
        return {
            'name': self.name,
            'phone': self.guardian_phone or self.father_phone,
            'email': self.guardian_email,
            'street': (self.present_address or '')[:128],
            'comment': _('Student %(reg)s, guardian: %(guardian)s',
                         reg=self.registration_no, guardian=self.guardian_name or self.father_name or ''),
        }

    def _ensure_partner(self):
        for student in self.filtered(lambda s: not s.partner_id):
            vals = student._partner_vals()
            vals.update(company_id=False, customer_rank=1)
            student.partner_id = self.env['res.partner'].sudo().create(vals)

    @api.depends('date_of_birth')
    def _compute_age(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.age = relativedelta(today, rec.date_of_birth).years if rec.date_of_birth else 0

    @api.depends('hifz_log_ids.sabaq_para')
    def _compute_current_para(self):
        for rec in self:
            rec.current_para = max(rec.hifz_log_ids.mapped('sabaq_para') or [0])

    def _compute_attendance(self):
        data = self.env['madrasha.attendance.line']._read_group(
            [('student_id', 'in', self.ids)], ['student_id', 'status'], ['__count'])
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

    def _compute_result_count(self):
        data = self.env['madrasha.exam.result']._read_group(
            [('student_id', 'in', self.ids)], ['student_id'], ['__count'])
        counts = {s.id: n for s, n in data}
        for rec in self:
            rec.result_count = counts.get(rec.id, 0)

    def _compute_fees(self):
        for rec in self:
            moves = rec.invoice_ids.filtered(lambda m: m.state == 'posted' and m.move_type == 'out_invoice')
            rec.invoice_count = len(rec.invoice_ids)
            rec.fee_billed = sum(moves.mapped('amount_total'))
            rec.fee_due = sum(moves.mapped('amount_residual'))

    @api.onchange('class_id')
    def _onchange_class_id(self):
        if self.section_id and self.section_id.class_id != self.class_id:
            self.section_id = False

    # ------------------------------------------------------------------
    # Fees
    # ------------------------------------------------------------------
    def _create_fee_invoice(self, fee_lines, category, fee_month=False, exam=False, invoice_date=False,
                            post=True):
        """Create a customer invoice for this student.

        :param fee_lines: list of (madrasha.fee.type record, amount)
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
            'student_id': self.id,
            'madrasha_class_id': self.class_id.id,
            'madrasha_fee_category': category,
            'fee_month': fee_month or False,
            'madrasha_exam_id': exam.id if exam else False,
            'invoice_line_ids': lines,
        })
        if post:
            move.action_post()
        return move

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def action_view_invoices(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('al_ishra_madrasha.action_madrasha_fee_invoice')
        action['domain'] = [('student_id', '=', self.id)]
        action['context'] = {'default_student_id': self.id, 'default_move_type': 'out_invoice',
                             'default_partner_id': self.partner_id.id}
        return action

    def action_view_attendance(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('al_ishra_madrasha.action_madrasha_attendance_line')
        action['domain'] = [('student_id', '=', self.id)]
        action['context'] = {}
        return action

    def action_view_results(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('al_ishra_madrasha.action_madrasha_exam_result')
        action['domain'] = [('student_id', '=', self.id)]
        action['context'] = {}
        return action

    def action_view_hifz(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('al_ishra_madrasha.action_madrasha_hifz_log')
        action['domain'] = [('student_id', '=', self.id)]
        action['context'] = {'default_student_id': self.id}
        return action

    def action_generate_fees(self):
        action = self.env['ir.actions.act_window']._for_xml_id('al_ishra_madrasha.action_madrasha_fee_generate')
        action['context'] = {'default_student_ids': [(6, 0, self.ids)]}
        return action

    def action_send_due_reminder(self):
        template = self.env.ref('al_ishra_madrasha.mail_template_fee_due')
        sent, no_email = 0, []
        for student in self:
            moves = student.sudo().invoice_ids.filtered(
                lambda m: m.state == 'posted' and m.payment_state in ('not_paid', 'partial'))
            if not moves:
                continue
            if not student.partner_id.email:
                no_email.append(student.name)
                continue
            for move in moves:
                template.send_mail(move.id)
                sent += 1
        if no_email and not sent:
            raise UserError(_('No guardian e-mail for: %s', ', '.join(no_email)))
        message = _('%s due reminder(s) sent.', sent)
        if no_email:
            message += ' ' + _('Skipped (no e-mail): %s', ', '.join(no_email))
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'type': 'warning' if no_email else 'success', 'message': message},
        }

    def action_print_id_card(self):
        return self.env.ref('al_ishra_madrasha.action_report_student_id_card').report_action(self)

    def action_promote(self):
        """Move students to the next class of the same student type (by sequence)."""
        for student in self:
            next_class = self.env['madrasha.class'].search([
                ('student_type_id', '=', student.student_type_id.id),
                ('sequence', '>', student.class_id.sequence),
            ], order='sequence', limit=1)
            if not next_class:
                student.state = 'graduated'
                continue
            student.write({'class_id': next_class.id, 'section_id': False, 'roll_no': 0})
            student.roll_no = student._next_roll_no()
            student.message_post(body=_('Promoted to %s.', next_class.name))
