from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .hms_common import period_range


class HmsAppointment(models.Model):
    _name = 'hms.appointment'
    _description = 'OPD Appointment'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'appointment_datetime desc, serial_no'

    name = fields.Char(string='Appointment No', readonly=True, copy=False, default='New', index=True)
    patient_id = fields.Many2one('hms.patient', required=True, tracking=True, index=True)
    patient_mobile = fields.Char(related='patient_id.mobile')
    patient_age = fields.Char(related='patient_id.age_display')
    patient_gender = fields.Selection(related='patient_id.gender')
    doctor_id = fields.Many2one('hms.doctor', required=True, tracking=True, index=True,
                                domain=[('state', '=', 'active')])
    department_id = fields.Many2one('hms.department', compute='_compute_department', store=True, readonly=False)
    appointment_datetime = fields.Datetime(string='Date & Time', required=True, default=fields.Datetime.now,
                                           tracking=True, index=True)
    appointment_date = fields.Date(compute='_compute_date', store=True, index=True)
    serial_no = fields.Integer(string='Serial', readonly=True, copy=False)
    visit_type = fields.Selection([('new', 'New Patient'), ('follow_up', 'Follow-up'), ('report', 'Report Show')],
                                  compute='_compute_visit_type', store=True, readonly=False, precompute=True,
                                  required=True, tracking=True)
    referred_by_id = fields.Many2one('hms.doctor', string='Referred By (Doctor)')
    broker_id = fields.Many2one('hms.broker', string='Referral / Broker')
    fee = fields.Monetary(compute='_compute_fee', store=True, readonly=False, tracking=True)
    discount_value = fields.Float(string='Discount (%)')
    discount_reason = fields.Char()
    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id)
    chief_complaint = fields.Text()
    vitals_bp = fields.Char(string='BP')
    vitals_pulse = fields.Char(string='Pulse')
    vitals_temp = fields.Char(string='Temp')
    vitals_weight = fields.Float(string='Weight (kg)')
    vitals_spo2 = fields.Char(string='SpO2')
    notes = fields.Text()
    state = fields.Selection([
        ('draft', 'Draft'),
        ('confirmed', 'Paid / Confirmed'),
        ('checked_in', 'Waiting'),
        ('in_consultation', 'In Consultation'),
        ('done', 'Done'),
        ('no_show', 'No Show'),
        ('cancelled', 'Cancelled'),
    ], default='draft', tracking=True, index=True, copy=False)
    bill_id = fields.Many2one('hms.bill', readonly=True, copy=False)
    amount_due = fields.Monetary(related='bill_id.amount_due')
    payment_status = fields.Selection(related='bill_id.payment_status')
    prescription_ids = fields.One2many('hms.prescription', 'appointment_id')
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)
    user_id = fields.Many2one('res.users', string='Booked By', default=lambda self: self.env.user, readonly=True)
    color = fields.Integer(compute='_compute_color')

    @api.depends('doctor_id')
    def _compute_department(self):
        for appt in self:
            appt.department_id = appt.doctor_id.department_id

    @api.depends('appointment_datetime')
    def _compute_date(self):
        for appt in self:
            appt.appointment_date = fields.Date.context_today(appt, appt.appointment_datetime) \
                if appt.appointment_datetime else False

    @api.depends('doctor_id', 'visit_type')
    def _compute_fee(self):
        for appt in self:
            appt.fee = appt.doctor_id.get_fee(appt.visit_type) if appt.doctor_id else 0.0

    @api.depends('state')
    def _compute_color(self):
        colors = {'draft': 0, 'confirmed': 4, 'checked_in': 3, 'in_consultation': 2, 'done': 10,
                  'no_show': 1, 'cancelled': 1}
        for appt in self:
            appt.color = colors.get(appt.state, 0)

    @api.depends('patient_id', 'doctor_id')
    def _compute_visit_type(self):
        """Auto-detect follow-up visits inside the configured validity window."""
        days = self.env.company.hms_followup_days or 0
        since = fields.Datetime.now() - timedelta(days=days)
        for appt in self:
            if appt.visit_type == 'report':
                continue
            last = False
            if days and appt.patient_id and appt.doctor_id:
                last = self.search([
                    ('patient_id', '=', appt.patient_id._origin.id), ('doctor_id', '=', appt.doctor_id._origin.id),
                    ('state', 'not in', ('draft', 'cancelled', 'no_show')), ('appointment_datetime', '>=', since),
                    ('id', '!=', appt._origin.id or 0)], limit=1)
            appt.visit_type = 'follow_up' if last else 'new'

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('hms.appointment') or 'New'
        return super().create(vals_list)

    @api.ondelete(at_uninstall=False)
    def _unlink_draft(self):
        if any(a.state not in ('draft', 'cancelled') or a.bill_id for a in self):
            raise UserError(_('Only draft appointments without bill can be deleted.'))

    def _next_serial(self):
        self.ensure_one()
        # serialize serial numbers per doctor (stable key: hms namespace + doctor id)
        self.env.cr.execute("SELECT pg_advisory_xact_lock(%s, %s)", (74710, self.doctor_id.id))
        last = self.search([('doctor_id', '=', self.doctor_id.id), ('appointment_date', '=', self.appointment_date),
                            ('serial_no', '>', 0)], order='serial_no desc', limit=1)
        return (last.serial_no or 0) + 1

    def _check_schedule_capacity(self):
        self.ensure_one()
        weekday = str(fields.Datetime.context_timestamp(self, self.appointment_datetime).weekday())
        slots = self.doctor_id.schedule_ids.filtered(lambda s: s.weekday == weekday)
        if self.doctor_id.schedule_ids and not slots:
            self.message_post(body=_('Note: %s has no schedule on this day.', self.doctor_id.name))
        cap = sum(slots.mapped('max_patients'))
        if cap and self.serial_no > cap:
            self.message_post(body=_('Serial %(s)s is above the doctor\'s capacity of %(c)s for the day.',
                                     s=self.serial_no, c=cap))

    def action_confirm(self):
        """Create the OPD bill (posts invoice) and give the serial number."""
        product = self.env.company.hms_consultation_product_id
        if not product:
            raise UserError(_('Set the Consultation Fee item in Hospital settings.'))
        for appt in self:
            if appt.state != 'draft':
                raise UserError(_('Appointment %s is already confirmed.', appt.name))
            appt.serial_no = appt._next_serial()
            appt._check_schedule_capacity()
            if appt.fee > 0:
                bill = self.env['hms.bill'].create({
                    'bill_type': 'opd', 'patient_id': appt.patient_id.id, 'doctor_id': appt.doctor_id.id,
                    'referred_by_id': appt.referred_by_id.id, 'broker_id': appt.broker_id.id,
                    'department_id': appt.department_id.id, 'appointment_id': appt.id,
                    'date': fields.Datetime.now(),
                    'corporate_id': appt.patient_id.corporate_id.id,
                    'discount_type': 'percent', 'discount_value': appt.discount_value,
                    'discount_reason': appt.discount_reason,
                    'line_ids': [(0, 0, {
                        'product_id': product.id,
                        'name': _('Consultation (%(v)s) - %(d)s', d=appt.doctor_id.name,
                                  v=dict(self._fields['visit_type'].selection)[appt.visit_type]),
                        'quantity': 1, 'price_unit': appt.fee, 'category': 'opd',
                        'department_id': appt.department_id.id, 'doctor_id': appt.doctor_id.id,
                    })],
                })
                appt.bill_id = bill
                res = bill.with_context(hms_no_payment_wizard=True).action_confirm()
                if bill.state == 'to_approve':
                    appt.message_post(body=_('Discount waiting for approval on %s.', bill.name))
                    continue
            appt.state = 'confirmed'
        if len(self) == 1 and self.bill_id and self.bill_id.state == 'confirmed' and self.bill_id.amount_due > 0:
            return self.bill_id.action_register_payment()
        return True

    def action_check_in(self):
        self.filtered(lambda a: a.state == 'confirmed').write({'state': 'checked_in'})
        return True

    def action_start(self):
        for appt in self:
            if appt.state not in ('confirmed', 'checked_in'):
                raise UserError(_('Appointment must be paid / confirmed first.'))
            appt.state = 'in_consultation'
        return True

    def action_done(self):
        self.filtered(lambda a: a.state in ('confirmed', 'checked_in', 'in_consultation')).write({'state': 'done'})
        return True

    def action_no_show(self):
        self.filtered(lambda a: a.state in ('draft', 'confirmed', 'checked_in')).write({'state': 'no_show'})
        return True

    def action_cancel(self):
        for appt in self:
            if appt.state == 'done':
                raise UserError(_('Completed appointments cannot be cancelled.'))
            if appt.bill_id and appt.bill_id.state == 'confirmed':
                return appt.bill_id.action_open_cancel_wizard()
            if appt.bill_id and appt.bill_id.state in ('draft', 'to_approve'):
                appt.bill_id.state = 'cancelled'
            appt.state = 'cancelled'
        return True

    def action_prescription(self):
        self.ensure_one()
        presc = self.prescription_ids[:1]
        if not self.env.user.has_group('general_hospital_v_03.group_hms_doctor'):
            # reception / nurses may look at the prescription but only the doctor writes it
            if not presc:
                raise UserError(_('Dr. %(doctor)s has not written the prescription for %(patient)s yet.',
                                  doctor=self.doctor_id.name or '', patient=self.patient_id.name))
            return {'type': 'ir.actions.act_window', 'res_model': 'hms.prescription', 'view_mode': 'form',
                    'res_id': presc.id}
        if self.state in ('confirmed', 'checked_in'):
            self.state = 'in_consultation'
        return {'type': 'ir.actions.act_window', 'res_model': 'hms.prescription', 'view_mode': 'form',
                'res_id': presc.id or False,
                'context': {'default_appointment_id': self.id, 'default_patient_id': self.patient_id.id,
                            'default_doctor_id': self.doctor_id.id}}

    def action_view_bill(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'hms.bill', 'view_mode': 'form',
                'res_id': self.bill_id.id}

    def action_print_slip(self):
        return self.env.ref('general_hospital_v_03.action_report_appointment_slip').report_action(self)

    @api.model
    def get_today_queue(self, doctor_id=False):
        start, end, _s, _e = period_range(self.env, 'today')
        domain = [('appointment_datetime', '>=', start), ('appointment_datetime', '<', end),
                  ('state', 'in', ('confirmed', 'checked_in', 'in_consultation'))]
        if doctor_id:
            domain.append(('doctor_id', '=', doctor_id))
        return self.search_read(domain, ['serial_no', 'patient_id', 'doctor_id', 'state'], order='serial_no')
