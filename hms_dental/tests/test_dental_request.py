from odoo.tests import tagged

from .common import DentalCommon


@tagged('post_install', '-at_install', 'hms_dental')
class TestDentalRequest(DentalCommon):

    def test_confirm_new_patient(self):
        req = self.env['hms.dental.request'].create({
            'patient_name': 'Online Patient', 'mobile': '01899988877', 'email': 'online.patient@example.com',
            'gender': 'male', 'age': 40, 'preferred_date': '2030-01-05', 'time_slot': 'evening',
            'dentist_id': self.dentist.id, 'complaint': 'Toothache',
        })
        self.assertTrue(req.is_new_patient)
        req.action_confirm()
        self.assertEqual(req.state, 'confirmed')
        self.assertEqual(req.patient_id.name, 'Online Patient')
        self.assertEqual(req.patient_id.mobile, '01899988877')
        self.assertEqual(req.appointment_id.doctor_id, self.dentist)
        self.assertEqual(req.case_id.patient_id, req.patient_id)
        self.assertEqual(req.case_id.chief_complaint, 'Toothache')
        self.assertTrue(req.patient_id.portal_user_id, 'portal user created')
        mail = self.env['mail.mail'].search([('email_to', 'ilike', 'online.patient@example.com')], limit=1) \
            or self.env['mail.message'].search([('model', '=', 'hms.dental.request'), ('res_id', '=', req.id),
                                                ('message_type', '=', 'email')], limit=1)
        self.assertTrue(mail, 'confirmation email sent')

    def test_confirm_existing_patient(self):
        req = self.env['hms.dental.request'].create({
            'patient_name': 'Somebody', 'mobile': self.patient.mobile, 'preferred_date': '2030-01-05',
            'dentist_id': self.dentist.id, 'create_portal_user': False,
        })
        self.assertFalse(req.is_new_patient)
        self.assertEqual(req.existing_patient_id, self.patient)
        req.action_confirm()
        self.assertEqual(req.patient_id, self.patient)

    def test_reject_and_reset(self):
        req = self.env['hms.dental.request'].create({
            'patient_name': 'X', 'mobile': '01700000009', 'preferred_date': '2030-01-05',
        })
        req.action_reject()
        self.assertEqual(req.state, 'rejected')
        req.action_reset()
        self.assertEqual(req.state, 'new')
