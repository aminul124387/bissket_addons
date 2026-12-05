from odoo.tests.common import TransactionCase


class DentalCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, hms_no_payment_wizard=True, tracking_disable=True))
        dept = cls.env['hms.department'].search([], limit=1)
        cls.dentist = cls.env['hms.doctor'].create({
            'name': 'Test Dentist', 'gender': 'male', 'department_id': dept.id, 'is_dentist': True,
            'consultation_fee': 500,
        })
        cls.dentist2 = cls.env['hms.doctor'].create({
            'name': 'Test Endodontist', 'gender': 'female', 'department_id': dept.id, 'is_dentist': True,
            'dental_specialty': 'endodontist',
        })
        cls.patient = cls.env['hms.patient'].create({
            'name': 'Test Dental Patient', 'gender': 'female', 'age_years': 30, 'mobile': '01799900001',
            'alert_diabetes': True,
        })
        cls.Tooth = cls.env['hms.dental.tooth']
        cls.t36 = cls.Tooth.search([('fdi_number', '=', '36')])
        cls.t46 = cls.Tooth.search([('fdi_number', '=', '46')])
        cls.caries = cls.env.ref('hms_dental.condition_caries')
        cls.composite = cls.env.ref('hms_dental.procedure_composite')
        cls.scaling = cls.env.ref('hms_dental.procedure_scaling')
        cls.extraction = cls.env.ref('hms_dental.procedure_extraction')

    def _case(self, **vals):
        return self.env['hms.dental.case'].create(dict({'patient_id': self.patient.id, 'dentist_id': self.dentist.id}, **vals))
