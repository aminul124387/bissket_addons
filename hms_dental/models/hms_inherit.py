"""Hooks into the hospital module: dental category, patient medical alerts, dentist flag, links."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

DENTAL_CATEGORY = [('dental', 'Dental')]
SET_NULL = {'dental': 'set null'}


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    hms_category = fields.Selection(selection_add=DENTAL_CATEGORY, ondelete=SET_NULL)


class HmsBill(models.Model):
    _inherit = 'hms.bill'

    bill_type = fields.Selection(selection_add=[('dental', 'Dental')], ondelete={'dental': 'set default'})
    dental_case_id = fields.Many2one('hms.dental.case', string='Dental Case', index=True, ondelete='set null',
                                     readonly=True)


class HmsBillLine(models.Model):
    _inherit = 'hms.bill.line'

    category = fields.Selection(selection_add=DENTAL_CATEGORY,
                                ondelete={'dental': lambda recs: recs.write({'category': 'procedure'})})
    dental_treatment_ids = fields.One2many('hms.dental.treatment', 'bill_line_id')


class HmsCommissionRule(models.Model):
    _inherit = 'hms.commission.rule'

    category = fields.Selection(selection_add=DENTAL_CATEGORY, ondelete=SET_NULL)


class HmsCommission(models.Model):
    _inherit = 'hms.commission'

    category = fields.Selection(selection_add=DENTAL_CATEGORY, ondelete=SET_NULL)


class HmsCorporateDiscount(models.Model):
    _inherit = 'hms.corporate.discount'

    category = fields.Selection(selection_add=DENTAL_CATEGORY, ondelete=SET_NULL)


class HmsInsuranceCoverage(models.Model):
    _inherit = 'hms.insurance.coverage'

    category = fields.Selection(selection_add=DENTAL_CATEGORY, ondelete=SET_NULL)


class HmsAdmissionCharge(models.Model):
    _inherit = 'hms.admission.charge'

    category = fields.Selection(selection_add=DENTAL_CATEGORY,
                                ondelete={'dental': lambda recs: recs.write({'category': 'procedure'})})


class HmsPackage(models.Model):
    _inherit = 'hms.package'

    category = fields.Selection(selection_add=DENTAL_CATEGORY, ondelete=SET_NULL)


class HmsDoctor(models.Model):
    _inherit = 'hms.doctor'

    is_dentist = fields.Boolean(string='Dentist', tracking=True,
                                help='Shows the doctor in the dental clinic (cases, online appointment requests).')
    dental_specialty = fields.Selection([
        ('general', 'General Dentist'),
        ('endodontist', 'Endodontist (Root Canal)'),
        ('orthodontist', 'Orthodontist'),
        ('periodontist', 'Periodontist'),
        ('prosthodontist', 'Prosthodontist'),
        ('oral_surgeon', 'Oral & Maxillofacial Surgeon'),
        ('pedodontist', 'Pediatric Dentist'),
        ('implantologist', 'Implantologist'),
    ], string='Dental Specialty')


class HmsPatient(models.Model):
    _inherit = 'hms.patient'

    dental_case_ids = fields.One2many('hms.dental.case', 'patient_id', string='Dental Cases')
    dental_case_count = fields.Integer(compute='_compute_dental_case_count')
    allergy_ids = fields.Many2many('hms.allergy', string='Known Allergies')
    alert_diabetes = fields.Boolean(string='Diabetes')
    alert_hypertension = fields.Boolean(string='Hypertension')
    alert_heart = fields.Boolean(string='Heart Disease / Pacemaker')
    alert_bleeding = fields.Boolean(string='Bleeding Disorder')
    alert_anticoagulant = fields.Boolean(string='On Blood Thinners')
    alert_pregnant = fields.Boolean(string='Pregnant')
    alert_asthma = fields.Boolean(string='Asthma')
    alert_hepatitis = fields.Boolean(string='Hepatitis / HIV')
    alert_smoker = fields.Boolean(string='Smoker / Betel Nut')
    alert_other = fields.Text(string='Other Medical Notes')
    medical_alert_summary = fields.Char(compute='_compute_medical_alert_summary',
                                        help='Short list of allergies and medical alerts.')

    def _compute_dental_case_count(self):
        data = self.env['hms.dental.case']._read_group([('patient_id', 'in', self.ids)], ['patient_id'], ['__count'])
        counts = {patient.id: count for patient, count in data}
        for rec in self:
            rec.dental_case_count = counts.get(rec.id, 0)

    def _alert_labels(self):
        self.ensure_one()
        labels = [self._fields[f].string for f in (
            'alert_diabetes', 'alert_hypertension', 'alert_heart', 'alert_bleeding', 'alert_anticoagulant',
            'alert_pregnant', 'alert_asthma', 'alert_hepatitis', 'alert_smoker') if self[f]]
        if self.allergy_ids:
            labels.insert(0, _('Allergy: %s', ', '.join(self.allergy_ids.mapped('name'))))
        return labels

    @api.depends('allergy_ids', 'alert_diabetes', 'alert_hypertension', 'alert_heart', 'alert_bleeding',
                 'alert_anticoagulant', 'alert_pregnant', 'alert_asthma', 'alert_hepatitis', 'alert_smoker')
    def _compute_medical_alert_summary(self):
        for rec in self:
            rec.medical_alert_summary = ' · '.join(rec._alert_labels())

    def action_view_dental_cases(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Dental Cases'), 'res_model': 'hms.dental.case',
            'view_mode': 'list,form', 'domain': [('patient_id', '=', self.id)],
            'context': {'default_patient_id': self.id},
        }


class HmsAppointment(models.Model):
    _inherit = 'hms.appointment'

    is_dental = fields.Boolean(related='doctor_id.is_dentist')
    dental_case_ids = fields.One2many('hms.dental.case', 'appointment_id', string='Dental Cases')

    def action_dental_case(self):
        """Open the dental case of this visit (create it on first click)."""
        self.ensure_one()
        if not self.doctor_id.is_dentist:
            raise UserError(_('%s is not marked as a dentist.', self.doctor_id.name))
        case = self.dental_case_ids[:1]
        if not case:
            # continue the patient's running case with this dentist, else open a new one
            case = self.env['hms.dental.case'].search([
                ('patient_id', '=', self.patient_id.id), ('state', 'in', ('draft', 'diagnosis', 'treatment'))],
                order='id desc', limit=1)
            if case and not case.appointment_id:
                case.appointment_id = self
            if not case:
                case = self.env['hms.dental.case'].create({
                    'patient_id': self.patient_id.id, 'dentist_id': self.doctor_id.id,
                    'appointment_id': self.id, 'chief_complaint': self.chief_complaint,
                })
        if self.state in ('confirmed', 'checked_in'):
            self.state = 'in_consultation'
        return {'type': 'ir.actions.act_window', 'res_model': 'hms.dental.case', 'view_mode': 'form',
                'res_id': case.id}


class HmsPrescription(models.Model):
    _inherit = 'hms.prescription'

    dental_case_id = fields.Many2one('hms.dental.case', string='Dental Case', index=True, ondelete='set null')
