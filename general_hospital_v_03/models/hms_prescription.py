from odoo import _, api, fields, models
from odoo.exceptions import UserError


class HmsDoseUnit(models.Model):
    _name = 'hms.dose.unit'
    _description = 'Dose Unit'
    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(default=True)


class HmsDrugRoute(models.Model):
    _name = 'hms.drug.route'
    _description = 'Drug Route'
    name = fields.Char(required=True, translate=True)
    code = fields.Char()
    active = fields.Boolean(default=True)


class HmsDoseFrequency(models.Model):
    _name = 'hms.dose.frequency'
    _description = 'Dose Frequency'
    _order = 'sequence, name'
    name = fields.Char(required=True, help='e.g. 1+0+1')
    description = fields.Char(help='e.g. Morning and night after meal')
    times_per_day = fields.Float(default=1)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)


class HmsPrescription(models.Model):
    _name = 'hms.prescription'
    _description = 'Prescription'
    _inherit = ['mail.thread']
    _order = 'date desc, id desc'

    name = fields.Char(readonly=True, copy=False, default='New')
    date = fields.Datetime(default=fields.Datetime.now, required=True)
    patient_id = fields.Many2one('hms.patient', required=True, index=True)
    patient_age = fields.Char(related='patient_id.age_display')
    patient_gender = fields.Selection(related='patient_id.gender')
    doctor_id = fields.Many2one('hms.doctor', required=True)
    appointment_id = fields.Many2one('hms.appointment', index=True)
    admission_id = fields.Many2one('hms.admission', index=True)
    chief_complaint = fields.Text(string='Chief Complaints')
    history = fields.Text(string='History / O/E')
    vitals = fields.Char()
    diagnosis = fields.Text()
    disease_ids = fields.Many2many('hms.disease', string='Diagnosis (ICD)')
    investigation_ids = fields.Many2many('product.product', 'hms_prescription_investigation_rel',
                                         string='Advised Investigations', domain=[('is_lab_test', '=', True)])
    line_ids = fields.One2many('hms.prescription.line', 'prescription_id', string='Medicines', copy=True)
    advice = fields.Text()
    follow_up_date = fields.Date()
    investigation_bill_id = fields.Many2one('hms.bill', readonly=True, copy=False)
    state = fields.Selection([('draft', 'Draft'), ('done', 'Finalized')], default='draft', tracking=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('hms.prescription') or 'New'
        return super().create(vals_list)

    def action_done(self):
        for presc in self:
            presc.state = 'done'
            if presc.appointment_id and presc.appointment_id.state in ('confirmed', 'checked_in', 'in_consultation'):
                presc.appointment_id.state = 'done'
        return True

    def action_create_investigation_bill(self):
        self.ensure_one()
        if not self.investigation_ids:
            raise UserError(_('No investigations advised.'))
        if self.admission_id and self.admission_id.state in ('admitted', 'billing'):
            return {'type': 'ir.actions.act_window', 'res_model': 'hms.investigation.order.wizard',
                    'view_mode': 'form', 'target': 'new',
                    'context': {'default_admission_id': self.admission_id.id,
                                'default_product_ids': self.investigation_ids.ids}}
        bill = self.env['hms.bill'].create({
            'bill_type': 'investigation', 'patient_id': self.patient_id.id, 'referred_by_id': self.doctor_id.id,
            'corporate_id': self.patient_id.corporate_id.id,
            'line_ids': [(0, 0, {'product_id': p.id}) for p in self.investigation_ids],
        })
        # reception bills the investigations a doctor advised, but only doctors may edit the prescription itself
        self.sudo().investigation_bill_id = bill
        return {'type': 'ir.actions.act_window', 'res_model': 'hms.bill', 'view_mode': 'form', 'res_id': bill.id}

    def action_print(self):
        return self.env.ref('general_hospital_v_03.action_report_prescription').report_action(self)


class HmsPrescriptionLine(models.Model):
    _name = 'hms.prescription.line'
    _description = 'Prescription Medicine'
    _order = 'sequence, id'

    prescription_id = fields.Many2one('hms.prescription', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    product_id = fields.Many2one('product.product', string='Medicine', required=True,
                                 domain=[('is_medicine', '=', True)])
    dose = fields.Char()
    dose_unit_id = fields.Many2one('hms.dose.unit')
    route_id = fields.Many2one('hms.drug.route')
    frequency_id = fields.Many2one('hms.dose.frequency')
    duration = fields.Integer(string='Days')
    meal = fields.Selection([('before', 'Before Meal'), ('after', 'After Meal'), ('with', 'With Meal')])
    quantity = fields.Float(compute='_compute_quantity', store=True, readonly=False)
    instruction = fields.Char()

    @api.depends('frequency_id', 'duration')
    def _compute_quantity(self):
        for line in self:
            line.quantity = (line.frequency_id.times_per_day or 0) * (line.duration or 0)
