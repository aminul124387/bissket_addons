from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install', 'hms_dental')
class TestDentalHttp(HttpCase):

    def test_public_request_form(self):
        res = self.url_open('/dental/appointment')
        self.assertEqual(res.status_code, 200)
        self.assertIn('Book a Dental Appointment', res.text)

    def test_portal_case_pages(self):
        env = self.env(context=dict(self.env.context, hms_no_payment_wizard=True))
        dept = env['hms.department'].search([], limit=1)
        dentist = env['hms.doctor'].create({'name': 'Portal Dentist', 'gender': 'male', 'department_id': dept.id,
                                            'is_dentist': True})
        patient = env['hms.patient'].create({'name': 'Portal Dental Patient', 'gender': 'male', 'age_years': 35,
                                             'mobile': '01788800011', 'email': 'portal.dental@example.com'})
        patient.action_grant_portal()
        user = patient.portal_user_id
        user.password = 'portal-dental-pw'
        case = env['hms.dental.case'].create({'patient_id': patient.id, 'dentist_id': dentist.id})
        tooth = env['hms.dental.tooth'].search([('fdi_number', '=', '11')])
        case.chart_add_treatments(tooth.ids, env.ref('hms_dental.procedure_composite').id, {})
        other = env['hms.dental.case'].create({'patient_id': env['hms.patient'].create(
            {'name': 'Someone Else', 'gender': 'male'}).id, 'dentist_id': dentist.id})
        self.authenticate(user.login, 'portal-dental-pw')
        res = self.url_open('/my/dental')
        self.assertEqual(res.status_code, 200)
        self.assertIn(case.name, res.text)
        res = self.url_open(f'/my/dental/{case.id}')
        self.assertEqual(res.status_code, 200)
        self.assertIn('Composite', res.text)
        res = self.url_open(f'/my/dental/{other.id}')
        self.assertIn(res.status_code, (403, 404))
