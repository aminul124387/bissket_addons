from odoo import _, api, fields, models

from .hms_common import SERVICE_CATEGORIES


class HmsDoctor(models.Model):
    _name = 'hms.doctor'
    _description = 'Doctor'
    _inherits = {'res.partner': 'partner_id'}
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name'
    _rec_names_search = ['name', 'code', 'mobile']

    partner_id = fields.Many2one('res.partner', required=True, ondelete='restrict', index=True)
    code = fields.Char(string='Doctor Code', readonly=True, copy=False, default='New')
    department_id = fields.Many2one('hms.department', string='Department', tracking=True)
    designation = fields.Char()
    degree = fields.Char(string='Degrees')
    bmdc_no = fields.Char(string='BMDC Reg. No')
    doctor_type = fields.Selection([
        ('inhouse', 'In-house'),
        ('consultant', 'Consultant'),
        ('part_time', 'Part Time'),
        ('outside', 'Outside / Referring'),
    ], default='consultant', required=True, tracking=True)
    gender = fields.Selection([('male', 'Male'), ('female', 'Female'), ('other', 'Other')], default='male')
    user_id = fields.Many2one('res.users', string='Related User',
                              help='Login user of the doctor; used for "My Appointments".')
    consultation_fee = fields.Monetary(currency_field='fee_currency_id', tracking=True)
    followup_fee = fields.Monetary(currency_field='fee_currency_id')
    report_fee = fields.Monetary(string='Report Show Fee', currency_field='fee_currency_id')
    visit_fee = fields.Monetary(string='IPD Visit Fee', currency_field='fee_currency_id')
    fee_currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id)
    room_no = fields.Char(string='Chamber / Room')
    schedule_ids = fields.One2many('hms.doctor.schedule', 'doctor_id', string='Schedule')
    commission_rule_ids = fields.One2many('hms.commission.rule', 'doctor_id', string='Commission Rules')
    broker_ids = fields.Many2many('hms.broker', 'hms_doctor_broker_rel', 'doctor_id', 'broker_id',
                                  string='Linked Brokers')
    description = fields.Html()
    state = fields.Selection([('active', 'Active'), ('inactive', 'Inactive')], string='Status', default='active', tracking=True)

    appointment_count = fields.Integer(compute='_compute_counts')
    commission_due = fields.Monetary(compute='_compute_counts', currency_field='fee_currency_id')

    def _compute_counts(self):
        appt = dict(self.env['hms.appointment']._read_group(
            [('doctor_id', 'in', self.ids)], ['doctor_id'], ['__count']))
        due = dict(self.env['hms.commission']._read_group(
            [('partner_id', 'in', self.partner_id.ids), ('state', '=', 'confirmed')], ['partner_id'], ['amount:sum']))
        for rec in self:
            rec.appointment_count = appt.get(rec, 0)
            rec.commission_due = due.get(rec.partner_id, 0.0)

    @api.depends('name', 'code', 'designation')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = f"{rec.name or ''}" + (f" ({rec.code})" if rec.code and rec.code != 'New' else '')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('code', 'New') == 'New':
                vals['code'] = self.env['ir.sequence'].next_by_code('hms.doctor') or 'New'
        return super().create(vals_list)

    def action_view_appointments(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Appointments'), 'res_model': 'hms.appointment',
                'view_mode': 'list,calendar,form', 'domain': [('doctor_id', '=', self.id)],
                'context': {'default_doctor_id': self.id}}

    def action_view_commissions(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Commissions'), 'res_model': 'hms.commission',
                'view_mode': 'list,pivot,form', 'domain': [('partner_id', '=', self.partner_id.id)]}

    def get_fee(self, visit_type):
        self.ensure_one()
        if visit_type == 'follow_up':
            return self.followup_fee or self.consultation_fee
        if visit_type == 'report':
            return self.report_fee
        return self.consultation_fee


class HmsDoctorSchedule(models.Model):
    _name = 'hms.doctor.schedule'
    _description = 'Doctor Schedule'
    _order = 'weekday, hour_from'

    doctor_id = fields.Many2one('hms.doctor', required=True, ondelete='cascade')
    weekday = fields.Selection([
        ('0', 'Monday'), ('1', 'Tuesday'), ('2', 'Wednesday'), ('3', 'Thursday'),
        ('4', 'Friday'), ('5', 'Saturday'), ('6', 'Sunday')], required=True)
    hour_from = fields.Float(required=True, default=17.0)
    hour_to = fields.Float(required=True, default=21.0)
    max_patients = fields.Integer(default=30)
    room_no = fields.Char()


class HmsBroker(models.Model):
    _name = 'hms.broker'
    _description = 'Referral / Broker'
    _inherits = {'res.partner': 'partner_id'}
    _inherit = ['mail.thread']
    _order = 'name'
    _rec_names_search = ['name', 'code', 'mobile']

    partner_id = fields.Many2one('res.partner', required=True, ondelete='restrict', index=True)
    code = fields.Char(string='Broker Code', readonly=True, copy=False, default='New')
    broker_type = fields.Selection([('agent', 'Agent / Marketing'), ('rmp', 'RMP / Village Doctor'),
                                    ('pharmacy', 'Pharmacy'), ('other', 'Other')], default='agent')
    doctor_ids = fields.Many2many('hms.doctor', 'hms_doctor_broker_rel', 'broker_id', 'doctor_id', string='Doctors')
    commission_rule_ids = fields.One2many('hms.commission.rule', 'broker_id', string='Commission Rules')
    state = fields.Selection([('active', 'Active'), ('inactive', 'Inactive')], string='Status', default='active', tracking=True)
    commission_due = fields.Monetary(compute='_compute_commission_due', currency_field='company_currency_id')
    company_currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id)

    def _compute_commission_due(self):
        due = dict(self.env['hms.commission']._read_group(
            [('partner_id', 'in', self.partner_id.ids), ('state', '=', 'confirmed')], ['partner_id'], ['amount:sum']))
        for rec in self:
            rec.commission_due = due.get(rec.partner_id, 0.0)

    @api.depends('name', 'code')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = f"{rec.name or ''}" + (f" ({rec.code})" if rec.code and rec.code != 'New' else '')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('code', 'New') == 'New':
                vals['code'] = self.env['ir.sequence'].next_by_code('hms.broker') or 'New'
        return super().create(vals_list)

    def action_view_commissions(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Commissions'), 'res_model': 'hms.commission',
                'view_mode': 'list,pivot,form', 'domain': [('partner_id', '=', self.partner_id.id)]}


class ResPartner(models.Model):
    _inherit = 'res.partner'

    # Odoo 19 dropped res.partner.mobile; the hospital front desk works by mobile number.
    mobile = fields.Char(string='Mobile', index='btree_not_null')

    is_hms_corporate = fields.Boolean(string='Hospital Corporate Client')
    is_insurance_company = fields.Boolean(string='Insurance Company')
    hms_corporate_discount_ids = fields.One2many('hms.corporate.discount', 'partner_id', string='Corporate Discounts')

    def _hms_corporate_discount(self, category):
        """Discount % this corporate grants for a service category."""
        self.ensure_one()
        line = self.hms_corporate_discount_ids.filtered(lambda l: l.category == category)[:1] or \
            self.hms_corporate_discount_ids.filtered(lambda l: not l.category)[:1]
        return line.discount_percent if line else 0.0


class HmsCorporateDiscount(models.Model):
    _name = 'hms.corporate.discount'
    _description = 'Corporate Discount'

    partner_id = fields.Many2one('res.partner', required=True, ondelete='cascade')
    category = fields.Selection(SERVICE_CATEGORIES, help='Leave empty to apply to all categories.')
    discount_percent = fields.Float(required=True)
    valid_until = fields.Date()
