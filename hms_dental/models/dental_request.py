"""Online dental appointment requests (public web form) confirmed by the reception."""
from datetime import datetime, time

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import UserError

TIME_SLOTS = [
    ('morning', 'Morning (9 am - 12 pm)'),
    ('afternoon', 'Afternoon (12 pm - 4 pm)'),
    ('evening', 'Evening (4 pm - 9 pm)'),
]
SLOT_START = {'morning': time(10, 0), 'afternoon': time(14, 0), 'evening': time(18, 0)}


class HmsDentalRequest(models.Model):
    _name = 'hms.dental.request'
    _description = 'Online Dental Appointment Request'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(string='Request No', readonly=True, copy=False, default='New', index=True)
    patient_name = fields.Char(required=True, tracking=True)
    mobile = fields.Char(required=True, tracking=True)
    email = fields.Char()
    gender = fields.Selection([('male', 'Male'), ('female', 'Female'), ('other', 'Other')], default='male')
    age = fields.Integer()
    preferred_date = fields.Date(required=True, tracking=True)
    time_slot = fields.Selection(TIME_SLOTS, string='Preferred Time', default='evening', required=True)
    dentist_id = fields.Many2one('hms.doctor', string='Dentist', tracking=True,
                                 domain=[('is_dentist', '=', True), ('state', '=', 'active')])
    complaint = fields.Text(string='Problem / Reason')
    is_new_patient = fields.Boolean(compute='_compute_existing_patient')
    existing_patient_id = fields.Many2one('hms.patient', compute='_compute_existing_patient',
                                          string='Matching Patient')
    patient_id = fields.Many2one('hms.patient', readonly=True, copy=False)
    appointment_id = fields.Many2one('hms.appointment', readonly=True, copy=False)
    case_id = fields.Many2one('hms.dental.case', string='Dental Case', readonly=True, copy=False)
    appointment_datetime = fields.Datetime(string='Confirmed Time', copy=False,
                                           help='Leave empty to use the preferred date and time.')
    create_portal_user = fields.Boolean(string='Give Patient Portal Login', default=True,
                                        help='The patient can then see the dental case, treatment plan and '
                                             'prescriptions online.')
    reject_reason = fields.Char()
    state = fields.Selection([
        ('new', 'New'),
        ('confirmed', 'Confirmed'),
        ('rejected', 'Rejected'),
        ('cancelled', 'Cancelled'),
    ], default='new', required=True, tracking=True, index=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)

    @api.depends('mobile')
    def _compute_existing_patient(self):
        Patient = self.env['hms.patient']
        for req in self:
            patient = req.patient_id or (Patient.search([('mobile', '=', req.mobile.strip())], limit=1)
                                         if req.mobile else Patient)
            req.existing_patient_id = patient
            req.is_new_patient = not patient

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('hms.dental.request') or 'New'
        requests = super().create(vals_list)
        requests._notify_reception()
        return requests

    def _notify_reception(self):
        group = self.env.ref('general_hospital_v_03.group_hms_user', raise_if_not_found=False)
        todo = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
        if not group or not todo:
            return
        users = group.user_ids.filtered(lambda u: not u.share)[:3]
        for req in self:
            for user in users:
                req.activity_schedule(activity_type_id=todo.id, user_id=user.id,
                                      summary=_('Confirm dental appointment request %s', req.name))

    def _appointment_datetime(self):
        self.ensure_one()
        if self.appointment_datetime:
            return self.appointment_datetime
        tz = pytz.timezone(self.env.user.tz or 'Asia/Dhaka')
        local = tz.localize(datetime.combine(self.preferred_date, SLOT_START.get(self.time_slot, time(18, 0))))
        return local.astimezone(pytz.utc).replace(tzinfo=None)

    def _find_or_create_patient(self):
        self.ensure_one()
        patient = self.existing_patient_id
        if not patient:
            patient = self.env['hms.patient'].create({
                'name': self.patient_name, 'mobile': self.mobile.strip(), 'email': self.email or False,
                'gender': self.gender or 'male', 'age_years': self.age or 0,
            })
        elif self.email and not patient.email:
            patient.email = self.email
        return patient

    def action_confirm(self):
        """Register the patient, book the appointment, open the dental case and tell the patient."""
        template = self.env.ref('hms_dental.mail_template_dental_request_confirmed', raise_if_not_found=False)
        for req in self:
            if req.state != 'new':
                raise UserError(_('Request %s is not new.', req.name))
            if not req.dentist_id:
                raise UserError(_('Choose the dentist for request %s.', req.name))
            patient = req._find_or_create_patient()
            appointment = self.env['hms.appointment'].create({
                'patient_id': patient.id, 'doctor_id': req.dentist_id.id,
                'appointment_datetime': req._appointment_datetime(),
                'chief_complaint': req.complaint or False,
                'notes': _('Online request %s', req.name),
            })
            case = self.env['hms.dental.case'].create({
                'patient_id': patient.id, 'dentist_id': req.dentist_id.id, 'appointment_id': appointment.id,
                'request_id': req.id, 'chief_complaint': req.complaint or False,
            })
            req.write({'state': 'confirmed', 'patient_id': patient.id, 'appointment_id': appointment.id,
                       'case_id': case.id, 'appointment_datetime': appointment.appointment_datetime})
            if req.create_portal_user and not patient.portal_user_id and (patient.email or patient.mobile):
                try:
                    with self.env.cr.savepoint():
                        patient.action_grant_portal()
                except Exception as error:  # e.g. login already used by another user
                    req.message_post(body=_('Portal login not created: %s', error))
            if template and (req.email or patient.email):
                template.send_mail(req.id, force_send=False)
            req.activity_ids.action_done()
        return True

    def action_reject(self):
        for req in self.filtered(lambda r: r.state == 'new'):
            req.state = 'rejected'
            req.activity_ids.action_done()
        return True

    def action_cancel(self):
        for req in self:
            if req.appointment_id and req.appointment_id.state == 'draft':
                req.appointment_id.action_cancel()
            if req.case_id and req.case_id.state == 'draft':
                req.case_id.action_cancel()
            req.state = 'cancelled'
            req.activity_ids.action_done()
        return True

    def action_reset(self):
        self.filtered(lambda r: r.state in ('rejected', 'cancelled') and not r.appointment_id).write({'state': 'new'})
        return True

    def action_open_case(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'hms.dental.case', 'view_mode': 'form',
                'res_id': self.case_id.id}

    def action_open_appointment(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'hms.appointment', 'view_mode': 'form',
                'res_id': self.appointment_id.id}
