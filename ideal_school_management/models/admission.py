from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .guardian import RELATIONS
from .school_config import BLOOD_GROUPS, GENDERS, GROUPS, RELIGIONS, SHIFTS, VERSIONS, check_bd_mobile


class IsmAdmission(models.Model):
    _name = 'ism.admission'
    _description = 'Admission Application'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'application_date desc, id desc'

    name = fields.Char(string='Application No.', readonly=True, copy=False, default='New')
    application_date = fields.Date(default=fields.Date.context_today, required=True)
    source = fields.Selection([('office', 'School Office'), ('online', 'Online Form')], default='office',
                              required=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('submitted', 'Submitted'),
        ('test', 'Admission Test'),
        ('selected', 'Selected'),
        ('waiting', 'Waiting List'),
        ('enrolled', 'Admitted'),
        ('rejected', 'Rejected'),
    ], default='draft', tracking=True, required=True, index=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    currency_id = fields.Many2one(related='company_id.currency_id')

    # Applicant
    student_name = fields.Char(required=True, tracking=True)
    name_bn = fields.Char(string='Name (Bangla)')
    image_1920 = fields.Image(max_width=1920, max_height=1920)
    gender = fields.Selection(GENDERS, default='male', required=True)
    religion = fields.Selection(RELIGIONS, default='islam', required=True)
    date_of_birth = fields.Date()
    blood_group = fields.Selection(BLOOD_GROUPS)
    birth_reg_no = fields.Char(string='Birth Registration No.')
    previous_school = fields.Char()
    previous_class = fields.Char()
    previous_result = fields.Char(help='e.g. GPA 5.00 in PSC / Class 5')

    # Family
    father_name = fields.Char()
    father_nid = fields.Char(string="Father's NID")
    mother_name = fields.Char()
    mother_nid = fields.Char(string="Mother's NID")
    guardian_name = fields.Char(required=True)
    guardian_relation = fields.Selection(RELATIONS, default='father', required=True)
    guardian_mobile = fields.Char(required=True)
    guardian_email = fields.Char()
    guardian_occupation = fields.Char()
    present_address = fields.Char(string='Address')
    upazila = fields.Char(string='Upazila / Thana')
    district = fields.Char()

    # Requested placement
    academic_year_id = fields.Many2one('ism.academic.year', string='Session',
                                       default=lambda self: self.env['ism.academic.year']._get_current())
    class_id = fields.Many2one('ism.class', string='Class', required=True)
    has_groups = fields.Boolean(related='class_id.has_groups')
    group = fields.Selection(GROUPS)
    shift = fields.Selection(SHIFTS, default='morning')
    version = fields.Selection(VERSIONS, default='bangla')
    section_id = fields.Many2one('ism.section', string='Section',
                                 domain="[('class_id', '=', class_id)]")

    # Admission test
    test_date = fields.Datetime(string='Test Date & Time', tracking=True)
    test_venue = fields.Char()
    test_marks = fields.Float(tracking=True)
    test_full_marks = fields.Float(default=100)
    merit_position = fields.Integer(readonly=True)
    interview_note = fields.Text()
    reject_reason = fields.Text()

    # Fee
    fee_type_id = fields.Many2one('ism.fee.type', string='Admission Fee', domain=[('category', '=', 'admission')],
                                  default=lambda self: self.env['ism.fee.type'].search(
                                      [('category', '=', 'admission')], limit=1))
    fee_amount = fields.Monetary(compute='_compute_fee_amount', store=True, readonly=False)
    require_payment = fields.Boolean(string='Admit Only After Payment', default=False,
                                     help='The applicant becomes a student only when the admission fee is paid.')
    invoice_id = fields.Many2one('account.move', string='Admission Invoice', readonly=True, copy=False)
    invoice_payment_state = fields.Selection(related='invoice_id.payment_state', string='Fee Status')
    student_id = fields.Many2one('ism.student', string='Student', readonly=True, copy=False)
    guardian_id = fields.Many2one('ism.guardian', string='Guardian', readonly=True, copy=False)

    @api.constrains('guardian_mobile')
    def _check_mobile(self):
        for rec in self:
            check_bd_mobile(rec.guardian_mobile, rec.env._('Guardian mobile'), rec.env)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('ism.admission') or 'New'
        return super().create(vals_list)

    @api.depends('fee_type_id', 'class_id')
    def _compute_fee_amount(self):
        for rec in self:
            rec.fee_amount = rec.fee_type_id._get_amount(class_id=rec.class_id) if rec.fee_type_id else 0.0

    @api.depends('name', 'student_name')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s - %s' % (rec.name, rec.student_name) if rec.student_name else rec.name

    @api.onchange('class_id', 'shift', 'version')
    def _onchange_placement(self):
        if self.section_id and (self.section_id.class_id != self.class_id or self.section_id.shift != self.shift
                                or self.section_id.version != self.version):
            self.section_id = False
        if not self.class_id.has_groups:
            self.group = False

    # ------------------------------------------------------------------
    # Workflow
    # ------------------------------------------------------------------
    def action_submit(self):
        self.filtered(lambda a: a.state == 'draft').write({'state': 'submitted'})

    def action_schedule_test(self):
        for rec in self:
            if rec.state not in ('submitted', 'draft'):
                raise UserError(_('Only submitted applications go to the admission test.'))
            if not rec.test_date:
                raise UserError(_('Set the admission test date of %s first.', rec.display_name))
        self.write({'state': 'test'})
        for rec in self:
            rec._notify(_('Dear Guardian, admission test of %(name)s (%(no)s) for %(klass)s is on %(date)s%(venue)s. '
                          'Please bring the admit slip. - %(school)s',
                          name=rec.student_name, no=rec.name, klass=rec.class_id.name,
                          date=fields.Datetime.context_timestamp(rec, rec.test_date).strftime('%d %b %Y %I:%M %p'),
                          venue=(', ' + rec.test_venue) if rec.test_venue else '', school=rec.company_id.name))

    def action_select(self):
        for rec in self:
            if rec.state not in ('submitted', 'test', 'waiting'):
                raise UserError(_('Only submitted, tested or waiting applications can be selected.'))
            if rec.class_id.capacity and rec.class_id.student_count >= rec.class_id.capacity:
                raise UserError(_('Class %s is full (capacity %s). Put the applicant on the waiting list.',
                                  rec.class_id.name, rec.class_id.capacity))
        self.write({'state': 'selected'})
        for rec in self:
            rec._create_invoice()
            rec._notify(_('Congratulations! %(name)s (%(no)s) is selected for admission to %(klass)s. '
                          'Admission fee: %(fee)s. - %(school)s',
                          name=rec.student_name, no=rec.name, klass=rec.class_id.name,
                          fee='%s %s' % (rec.currency_id.symbol, '{:,.2f}'.format(rec.fee_amount)),
                          school=rec.company_id.name))

    def action_waiting(self):
        self.filtered(lambda a: a.state in ('submitted', 'test', 'selected')).write({'state': 'waiting'})

    def action_reject(self):
        self.write({'state': 'rejected'})

    def action_reset_draft(self):
        self.filtered(lambda a: a.state in ('rejected', 'submitted', 'test', 'waiting')).write({'state': 'draft'})

    def action_compute_merit(self):
        """Rank tested applications of each class by test marks."""
        apps = self.search([('state', 'in', ('test', 'selected', 'waiting')),
                            ('class_id', 'in', self.class_id.ids)])
        for klass in apps.class_id:
            ranked = apps.filtered(lambda a: a.class_id == klass).sorted(lambda a: (-a.test_marks, a.id))
            for pos, app in enumerate(ranked, start=1):
                app.merit_position = pos
        return True

    def _guardian(self):
        self.ensure_one()
        return self.env['ism.guardian'].sudo()._find_or_create({
            'name': self.guardian_name,
            'relation': self.guardian_relation,
            'mobile': self.guardian_mobile,
            'email': self.guardian_email,
            'occupation': self.guardian_occupation,
            'address': ', '.join(p for p in [self.present_address, self.upazila, self.district] if p),
            'company_id': self.company_id.id,
        })

    def _student_vals(self, guardian):
        self.ensure_one()
        return {
            'name': self.student_name,
            'name_bn': self.name_bn,
            'image_1920': self.image_1920,
            'gender': self.gender,
            'religion': self.religion,
            'date_of_birth': self.date_of_birth,
            'blood_group': self.blood_group,
            'birth_reg_no': self.birth_reg_no,
            'previous_school': self.previous_school,
            'father_name': self.father_name,
            'father_nid': self.father_nid,
            'mother_name': self.mother_name,
            'mother_nid': self.mother_nid,
            'present_address': self.present_address,
            'upazila': self.upazila,
            'district': self.district,
            'class_id': self.class_id.id,
            'section_id': self.section_id.id,
            'group': self.group if self.class_id.has_groups else False,
            'academic_year_id': self.academic_year_id.id,
            'company_id': self.company_id.id,
            'admission_id': self.id,
            'guardian_ids': [(6, 0, guardian.ids)],
            'primary_guardian_id': guardian.id,
        }

    def _create_invoice(self):
        """Admission fee invoice (before the student exists it is addressed to the guardian)."""
        self.ensure_one()
        if self.invoice_id or not self.fee_type_id or self.fee_amount <= 0:
            return self.invoice_id
        guardian = self.guardian_id or self._guardian()
        self.guardian_id = guardian
        move = self.env['account.move'].with_company(self.company_id).create({
            'move_type': 'out_invoice',
            'partner_id': guardian.partner_id.id,
            'company_id': self.company_id.id,
            'invoice_date': fields.Date.context_today(self),
            'ism_class_id': self.class_id.id,
            'ism_fee_category': 'admission',
            'ism_admission_id': self.id,
            'invoice_line_ids': [(0, 0, {
                'product_id': self.fee_type_id._get_product().id,
                'name': '%s - %s (%s)' % (self.fee_type_id.name, self.student_name, self.name),
                'quantity': 1,
                'price_unit': self.fee_amount,
                'tax_ids': [(5, 0, 0)],
            })],
        })
        move.action_post()
        self.invoice_id = move
        return move

    def action_enroll(self):
        for rec in self:
            if rec.state != 'selected':
                raise UserError(_('Select the applicant %s before admitting.', rec.display_name))
            invoice = rec._create_invoice()
            if rec.require_payment and invoice and invoice.payment_state not in ('paid', 'in_payment'):
                raise UserError(_('The admission fee of %s is not paid yet.', rec.display_name))
            guardian = rec.guardian_id or rec._guardian()
            student = self.env['ism.student'].create(rec._student_vals(guardian))
            if invoice:
                invoice.sudo().write({'ism_student_id': student.id, 'ism_section_id': student.section_id.id})
            rec.write({'state': 'enrolled', 'student_id': student.id, 'guardian_id': guardian.id})
            rec.message_post(body=_('Admitted as student %s.', student.student_code))
            rec._notify(_('Welcome to %(school)s! %(name)s is admitted to %(klass)s. Student ID: %(code)s, '
                          'Roll: %(roll)s.', school=rec.company_id.name, name=student.name,
                          klass=student.section_id.display_name or student.class_id.name,
                          code=student.student_code, roll=student.roll_no))
        return self.action_view_student() if len(self) == 1 else True

    def _notify(self, body):
        """WhatsApp message to the applicant's guardian (click-to-chat or Cloud API)."""
        self.ensure_one()
        if not self.guardian_mobile:
            return self.env['ism.whatsapp.message']
        return self.env['ism.whatsapp.message']._queue([{
            'recipient': self.guardian_name, 'number': self.guardian_mobile, 'body': body,
            'purpose': 'admission', 'res_model': self._name, 'res_id': self.id,
            'guardian_id': self.guardian_id.id,
        }])

    def action_view_student(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'ism.student', 'res_id': self.student_id.id,
                'view_mode': 'form', 'target': 'current'}

    def action_view_invoice(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'account.move', 'res_id': self.invoice_id.id,
                'view_mode': 'form', 'target': 'current'}
