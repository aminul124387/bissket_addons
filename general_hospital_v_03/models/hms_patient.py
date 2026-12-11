from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .hms_common import BLOOD_GROUPS


class HmsPatient(models.Model):
    _name = 'hms.patient'
    _description = 'Patient'
    _inherits = {'res.partner': 'partner_id'}
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'
    _rec_names_search = ['name', 'code', 'mobile', 'phone']

    partner_id = fields.Many2one('res.partner', required=True, ondelete='restrict', index=True)
    code = fields.Char(string='Patient ID', readonly=True, copy=False, default='New', index=True)
    duplicate_patient_ids = fields.Many2many('hms.patient', compute='_compute_duplicate_patient_ids',
                                             string='Same Mobile Number',
                                             help='Other patients registered with this mobile number.')
    gender = fields.Selection([('male', 'Male'), ('female', 'Female'), ('other', 'Other')],
                              default='male', required=True, tracking=True)
    date_of_birth = fields.Date(tracking=True)
    age_years = fields.Integer(string='Age (Years)', compute='_compute_age', inverse='_inverse_age', store=True)
    age_display = fields.Char(string='Age', compute='_compute_age_display')
    blood_group = fields.Selection(BLOOD_GROUPS)
    marital_status = fields.Selection([('single', 'Single'), ('married', 'Married'), ('widowed', 'Widowed'),
                                       ('divorced', 'Divorced')])
    guardian_name = fields.Char(string="Father / Husband Name")
    mother_name = fields.Char()
    nid = fields.Char(string='NID / Birth Reg. No')
    religion = fields.Selection([('islam', 'Islam'), ('hinduism', 'Hinduism'), ('buddhism', 'Buddhism'),
                                 ('christianity', 'Christianity'), ('other', 'Other')])
    occupation = fields.Char()
    emergency_contact = fields.Char()
    emergency_phone = fields.Char()
    corporate_id = fields.Many2one('res.partner', string='Corporate Client', domain=[('is_hms_corporate', '=', True)],
                                   tracking=True)
    family_doctor_id = fields.Many2one('hms.doctor', string='Family Physician')
    allergies = fields.Text()
    medical_history = fields.Text(string='Past Medical History')
    notes = fields.Text(string='General Notes')
    deceased = fields.Boolean()
    date_of_death = fields.Date()
    cause_of_death = fields.Char()
    disease_ids = fields.One2many('hms.patient.disease', 'patient_id', string='Diseases')
    vaccination_ids = fields.One2many('hms.patient.vaccination', 'patient_id', string='Vaccinations')
    insurance_policy_ids = fields.One2many('hms.insurance.policy', 'patient_id', string='Insurance Policies')

    appointment_ids = fields.One2many('hms.appointment', 'patient_id')
    admission_ids = fields.One2many('hms.admission', 'patient_id')
    bill_ids = fields.One2many('hms.bill', 'patient_id')
    lab_test_ids = fields.One2many('hms.lab.test', 'patient_id')
    prescription_ids = fields.One2many('hms.prescription', 'patient_id')
    payment_ids = fields.One2many('account.payment', 'hms_patient_id', string='Payments')
    portal_user_id = fields.Many2one('res.users', string='Portal Login', copy=False, readonly=True)
    appointment_count = fields.Integer(compute='_compute_counts')
    admission_count = fields.Integer(compute='_compute_counts')
    bill_count = fields.Integer(compute='_compute_counts')
    lab_test_count = fields.Integer(compute='_compute_counts')
    prescription_count = fields.Integer(compute='_compute_counts')
    total_billed = fields.Monetary(compute='_compute_financials', currency_field='currency_id')
    total_due = fields.Monetary(compute='_compute_financials', currency_field='currency_id')
    total_paid = fields.Monetary(compute='_compute_financials', currency_field='currency_id')
    total_discount = fields.Monetary(compute='_compute_financials', currency_field='currency_id')
    is_admitted = fields.Boolean(compute='_compute_is_admitted')
    current_admission_id = fields.Many2one('hms.admission', compute='_compute_is_admitted')

    @api.depends('date_of_birth')
    def _compute_age(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.age_years = relativedelta(today, rec.date_of_birth).years if rec.date_of_birth else 0

    def _inverse_age(self):
        today = fields.Date.context_today(self)
        for rec in self:
            if rec.age_years and (not rec.date_of_birth or relativedelta(today, rec.date_of_birth).years != rec.age_years):
                rec.date_of_birth = today - relativedelta(years=rec.age_years)

    @api.depends('date_of_birth')
    def _compute_age_display(self):
        today = fields.Date.context_today(self)
        for rec in self:
            if not rec.date_of_birth:
                rec.age_display = False
                continue
            delta = relativedelta(today, rec.date_of_birth)
            if delta.years:
                rec.age_display = _('%(y)sY %(m)sM', y=delta.years, m=delta.months)
            elif delta.months:
                rec.age_display = _('%(m)sM %(d)sD', m=delta.months, d=delta.days)
            else:
                rec.age_display = _('%(d)s Days', d=delta.days)

    def _compute_counts(self):
        for rec in self:
            rec.appointment_count = len(rec.appointment_ids)
            rec.admission_count = len(rec.admission_ids)
            rec.bill_count = len(rec.bill_ids)
            rec.lab_test_count = len(rec.lab_test_ids)
            rec.prescription_count = len(rec.prescription_ids)

    def _compute_financials(self):
        for rec in self:
            bills = rec.bill_ids.filtered(lambda b: b.state == 'confirmed')
            rec.total_billed = sum(bills.mapped('amount_net'))
            rec.total_due = sum(bills.mapped('amount_due'))
            rec.total_paid = sum(bills.mapped('amount_paid'))
            rec.total_discount = sum(bills.mapped('amount_discount'))

    def _compute_is_admitted(self):
        for rec in self:
            adm = rec.admission_ids.filtered(lambda a: a.state in ('admitted', 'billing'))[:1]
            rec.is_admitted = bool(adm)
            rec.current_admission_id = adm

    @api.depends('name', 'code')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = f"[{rec.code}] {rec.name}" if rec.code and rec.code != 'New' else (rec.name or '')

    @api.constrains('date_of_birth', 'date_of_death')
    def _check_dates(self):
        today = fields.Date.context_today(self)
        for rec in self:
            if rec.date_of_birth and rec.date_of_birth > today:
                raise ValidationError(_('Date of birth cannot be in the future.'))
            if rec.date_of_death and rec.date_of_birth and rec.date_of_death < rec.date_of_birth:
                raise ValidationError(_('Date of death cannot be before date of birth.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('code', 'New') == 'New':
                vals['code'] = self.env['ir.sequence'].next_by_code('hms.patient') or 'New'
            if vals.get('name'):
                vals['name'] = vals['name'].strip().title()
        return super().create(vals_list)

    @api.ondelete(at_uninstall=False)
    def _unlink_if_no_history(self):
        for rec in self:
            if rec.appointment_ids or rec.admission_ids or rec.bill_ids:
                raise UserError(_('Patient %s has appointments, admissions or bills and cannot be deleted. '
                                  'Archive it instead.', rec.display_name))

    # ---- smart buttons ----
    def _action_open(self, model, title, extra_ctx=None):
        self.ensure_one()
        ctx = {'default_patient_id': self.id}
        ctx.update(extra_ctx or {})
        return {
            'type': 'ir.actions.act_window', 'name': title, 'res_model': model,
            'view_mode': 'list,form', 'domain': [('patient_id', '=', self.id)], 'context': ctx,
        }

    def action_view_appointments(self):
        return self._action_open('hms.appointment', _('Appointments'))

    def action_view_admissions(self):
        return self._action_open('hms.admission', _('Admissions'))

    def action_view_bills(self):
        return self._action_open('hms.bill', _('Bills'))

    def action_view_lab_tests(self):
        return self._action_open('hms.lab.test', _('Investigations'))

    def action_view_prescriptions(self):
        return self._action_open('hms.prescription', _('Prescriptions'))

    def action_new_appointment(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'hms.appointment', 'view_mode': 'form',
                'context': {'default_patient_id': self.id}}

    def action_new_investigation(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'hms.bill', 'view_mode': 'form',
                'context': {'default_patient_id': self.id, 'default_bill_type': 'investigation'}}

    def action_new_admission(self):
        self.ensure_one()
        if self.is_admitted:
            raise UserError(_('%s is already admitted (%s).', self.name, self.current_admission_id.name))
        return {'type': 'ir.actions.act_window', 'res_model': 'hms.admission', 'view_mode': 'form',
                'context': {'default_patient_id': self.id}}

    def action_grant_portal(self):
        """Create a patient login (portal) to see own appointments, reports and bills."""
        group = self.env.ref('general_hospital_v_03.group_hms_patient')
        for rec in self:
            if rec.portal_user_id:
                continue
            login = rec.email or rec.mobile
            if not login:
                raise UserError(_('Set an email or mobile for %s first.', rec.name))
            user = self.env['res.users'].sudo().with_context(no_reset_password=not rec.email).create({
                'name': rec.name, 'login': login, 'partner_id': rec.partner_id.id,
                'group_ids': [(6, 0, [group.id])],
            })
            rec.portal_user_id = user
            rec.message_post(body=_('Patient portal login created: %s', login))
        return True

    def action_view_payments(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Payments'), 'res_model': 'account.payment',
                'view_mode': 'list,form', 'domain': [('hms_patient_id', '=', self.id)]}

    def action_print_history(self):
        return self.env.ref('general_hospital_v_03.action_report_patient_history').report_action(self)

    def action_print_card(self):
        return self.env.ref('general_hospital_v_03.action_report_patient_card').report_action(self)


    @api.depends('mobile')
    def _compute_duplicate_patient_ids(self):
        """Warn reception before a patient is registered twice. Family members often share one phone,
        so this only warns; it never blocks."""
        for rec in self:
            digits = ''.join(ch for ch in (rec.mobile or '') if ch.isdigit())[-10:]
            if len(digits) < 10:
                rec.duplicate_patient_ids = False
                continue
            # numbers are typed many ways (01711-555666, +88 01711 555666): match on the last 10 digits
            domain = [('mobile', 'ilike', digits[-4:])]
            if rec._origin.id:
                domain.append(('id', '!=', rec._origin.id))
            rec.duplicate_patient_ids = self.search(domain, limit=200).filtered(
                lambda p: ''.join(ch for ch in (p.mobile or '') if ch.isdigit())[-10:] == digits)[:5]


class HmsDisease(models.Model):
    _name = 'hms.disease'
    _description = 'Disease / Diagnosis'
    _order = 'name'

    name = fields.Char(required=True)
    code = fields.Char(string='ICD Code')
    category = fields.Char()
    active = fields.Boolean(default=True)


class HmsPatientDisease(models.Model):
    _name = 'hms.patient.disease'
    _description = 'Patient Disease'
    _order = 'diagnosed_date desc'

    patient_id = fields.Many2one('hms.patient', required=True, ondelete='cascade')
    disease_id = fields.Many2one('hms.disease', required=True)
    diagnosed_date = fields.Date(default=fields.Date.context_today)
    doctor_id = fields.Many2one('hms.doctor')
    status = fields.Selection([('active', 'Active'), ('chronic', 'Chronic'), ('cured', 'Cured')], default='active')
    notes = fields.Char()


class HmsPatientVaccination(models.Model):
    _name = 'hms.patient.vaccination'
    _description = 'Patient Vaccination'
    _order = 'date desc'

    patient_id = fields.Many2one('hms.patient', required=True, ondelete='cascade')
    vaccine_id = fields.Many2one('product.product', string='Vaccine', required=True)
    dose_number = fields.Integer(default=1)
    date = fields.Date(default=fields.Date.context_today)
    next_dose_date = fields.Date()
    batch_no = fields.Char()
    given_by = fields.Many2one('res.users', default=lambda self: self.env.user)
    notes = fields.Char()
