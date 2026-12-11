from lxml import etree

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import HmsCommon


@tagged('post_install', '-at_install')
class TestHmsRoles(HmsCommon):
    """Daily hospital work done by the role that really does it (not by the administrator)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        def mk(login, group):
            return cls.env['res.users'].create({
                'name': login, 'login': login, 'email': f'{login}@example.com',
                'group_ids': [(6, 0, [cls.env.ref('base.group_user').id, cls.env.ref(group).id])]})
        cls.reception = mk('qa_reception', 'general_hospital_v_03.group_hms_user')
        cls.doctor_user = mk('qa_doctor', 'general_hospital_v_03.group_hms_doctor')
        cls.lab_user = mk('qa_lab', 'general_hospital_v_03.group_hms_lab')
        cls.pathologist = mk('qa_patho', 'general_hospital_v_03.group_hms_pathologist')
        cls.pharmacist = mk('qa_pharma', 'general_hospital_v_03.group_hms_pharmacist')
        cls.doctor.user_id = cls.doctor_user

    def as_(self, user, records):
        return records.with_user(user).with_context(hms_no_payment_wizard=True)

    # ------------------------------------------------------------------ OPD
    def test_reception_opd_visit(self):
        patient = self.env['hms.patient'].with_user(self.reception).create(
            {'name': 'Karim Mia', 'gender': 'male', 'mobile': '01711000222', 'age_years': 30})
        appt = self.as_(self.reception, self.env['hms.appointment']).create(
            {'patient_id': patient.id, 'doctor_id': self.doctor.id})
        appt.action_confirm()
        self.assertEqual(appt.bill_id.state, 'confirmed')
        pay = appt.bill_id._register_payment(appt.bill_id.amount_due, 'cash')
        self.assertEqual(appt.bill_id.payment_status, 'paid')
        self.as_(self.reception, pay).action_print_money_receipt()
        appt.action_check_in()
        with self.assertRaises(UserError):     # only the doctor writes the prescription
            appt.action_prescription()
        self.assertEqual(appt.state, 'checked_in', 'reception must not start the consultation by opening it')

    def test_doctor_prescription_and_reception_bills_tests(self):
        appt = self.env['hms.appointment'].create({'patient_id': self.patient.id, 'doctor_id': self.doctor.id})
        appt.action_confirm()
        action = self.as_(self.doctor_user, appt).action_prescription()
        self.assertEqual(appt.state, 'in_consultation')
        presc = self.env['hms.prescription'].with_user(self.doctor_user).with_context(**action['context']).create({
            'line_ids': [(0, 0, {'product_id': self.medicine.id, 'quantity': 10})],
            'investigation_ids': [(6, 0, (self.cbc | self.xray).ids)],
        })
        presc.action_done()
        self.assertEqual(appt.state, 'done')
        # the reception desk bills the advised investigations
        action = self.as_(self.reception, presc).action_create_investigation_bill()
        bill = self.env['hms.bill'].browse(action['res_id'])
        self.assertEqual(presc.investigation_bill_id, bill)
        self.assertEqual(bill.amount_gross, 1300)
        # reception can open the prescription but cannot finalize it
        self.assertEqual(self.as_(self.reception, appt).action_prescription()['res_id'], presc.id)
        with self.assertRaises(AccessError):
            self.as_(self.reception, presc).action_done()

    # ------------------------------------------------------------------ lab
    def test_investigation_to_lab_report(self):
        bill = self.as_(self.reception, self.env['hms.bill']).create({
            'bill_type': 'investigation', 'patient_id': self.patient.id,
            'line_ids': [(0, 0, {'product_id': self.cbc.id})]})
        bill.action_confirm()
        bill._register_payment(bill.amount_due, 'cash')
        test = bill.lab_test_ids
        self.env['hms.sample.collect.wizard'].with_user(self.reception).create(
            {'test_ids': [(6, 0, test.ids)], 'print_labels': False}).action_collect()
        lab_test = self.as_(self.lab_user, test)
        lab_test.action_receive()
        lab_test.result_ids[:1].value = '13.1'
        lab_test.action_submit_result()
        with self.assertRaises(UserError):   # only a pathologist verifies
            lab_test.action_verify()
        self.as_(self.pathologist, test).action_verify()
        self.assertEqual(test.state, 'verified')
        self.as_(self.reception, test).action_deliver()
        self.assertEqual(test.state, 'delivered')
        self.as_(self.reception, test).action_print_report()

    # ------------------------------------------------------------------ IPD
    def test_reception_admission_to_discharge(self):
        adm = self.as_(self.reception, self.env['hms.admission']).create({
            'patient_id': self.patient.id, 'doctor_id': self.doctor.id, 'bed_id': self.general_beds[0].id,
            'admission_datetime': self.ago(days=2)})
        adm.action_admit()
        self.env['hms.bed.transfer.wizard'].with_user(self.reception).create({
            'admission_id': adm.id, 'new_bed_id': self.cabins[0].id, 'transfer_datetime': self.ago(days=1),
            'reason': 'Patient request'}).action_transfer()
        self.assertEqual(adm.current_bed_id, self.cabins[0])
        self.env['hms.investigation.order.wizard'].with_user(self.reception).create({
            'admission_id': adm.id, 'product_ids': [(6, 0, self.cbc.ids)], 'billing_mode': 'admission'}).action_order()
        self.assertEqual(len(adm.lab_test_ids), 1)
        adm.action_prepare_bill()
        bill = adm.bill_id
        self.assertTrue(bill)
        if bill.state == 'draft':
            self.as_(self.reception, bill).action_confirm()
        bill._register_payment(bill.amount_due, 'cash')
        adm.action_discharge()
        self.assertEqual(adm.state, 'discharged')
        self.assertEqual(self.cabins[0].state, 'available')

    def test_nurse_medicine_on_admission(self):
        adm = self.env['hms.admission'].create({'patient_id': self.patient.id, 'doctor_id': self.doctor.id,
                                                'bed_id': self.general_beds[1].id})
        adm.action_admit()
        loc = self.company.hms_pharmacy_location_id
        charge = self.env['hms.admission.charge'].with_user(self.reception).create({
            'admission_id': adm.id, 'product_id': self.medicine.id, 'quantity': 4, 'source': 'medicine'})
        self.assertEqual(self.medicine.with_context(location=loc.id).qty_available, 996)
        charge.with_user(self.reception).return_quantity(1, 'unused')
        self.assertEqual(self.medicine.with_context(location=loc.id).qty_available, 997)

    # ------------------------------------------------------------- pharmacy
    def test_pharmacist_counter_sale_and_return(self):
        Pos = self.env['hms.pharmacy.pos'].with_user(self.pharmacist)
        self.assertEqual(Pos.search_products('Napa')[0]['id'], self.medicine.id)
        res = Pos.checkout({'patient_id': self.patient.id, 'mode': 'sale', 'discount_percent': 0,
                            'lines': [{'product_id': self.medicine.id, 'qty': 10, 'price': 2}],
                            'payments': [{'method': 'cash', 'amount': 20}]})
        bill = self.env['hms.bill'].browse(res['bill_id'])
        self.assertEqual(bill.amount_due, 0)
        Pos.return_sale_lines(bill.id, bill.line_ids.ids, 'cash')
        self.assertAlmostEqual(bill.amount_refunded, 20)
        self.assertTrue(Pos.get_session_summary()['count'] >= 1)

    def test_pharmacist_store_requisition(self):
        self.dept_med.location_id = self.env['stock.location'].create(
            {'name': 'Medicine Ward Store', 'usage': 'internal',
             'location_id': self.company.hms_pharmacy_location_id.location_id.id})
        req = self.env['hms.requisition'].with_user(self.pharmacist).create({
            'department_id': self.dept_med.id,
            'line_ids': [(0, 0, {'product_id': self.medicine.id, 'quantity': 5})]})
        req.action_submit()
        req.with_user(self.env.user).action_approve()      # manager approves
        req.action_issue()
        self.assertEqual(req.state, 'issued')

    # ----------------------------------------------------------- blood bank
    def test_reception_blood_bank(self):
        donor = self.env['hms.blood.donor'].with_user(self.reception).create({'name': 'Donor B', 'blood_group': 'a+'})
        donation = self.env['hms.blood.donation'].with_user(self.lab_user).create({
            'donor_id': donor.id, 'weight': 62, 'hemoglobin': 14, 'screening_ok': True, 'bag_no': 'BB-QA-1',
            'test_hiv': 'neg', 'test_hbsag': 'neg', 'test_hcv': 'neg', 'test_vdrl': 'neg', 'test_malaria': 'neg'})
        donation.action_screen()
        donation.action_collect()
        donation.action_record_tests()
        donation.action_stock()
        bag = self.env['hms.blood.bag'].search([('donation_id', '=', donation.id)], limit=1)
        req = self.as_(self.reception, self.env['hms.blood.request']).create({
            'patient_id': self.patient.id, 'blood_group': 'a+', 'units': 1, 'component': bag.component,
            'crossmatch_ok': True})
        with self.assertRaises(AccessError):    # reception requests blood, the blood bank (lab) reserves it
            req.action_reserve()
        req = self.as_(self.lab_user, req)
        req.action_reserve()
        req.action_issue()
        self.assertEqual(req.state, 'issued')

    # ------------------------------------------------------------- features
    def test_duplicate_patient_warning(self):
        Patient = self.env['hms.patient'].with_user(self.reception)
        self.patient.mobile = '01711-555666'
        twin = Patient.new({'name': 'Rahim U.', 'mobile': '+8801711555666'})
        self.assertEqual(twin.duplicate_patient_ids._origin, self.patient, 'same number in another format is found')
        other = Patient.new({'name': 'Someone', 'mobile': '01999888777'})
        self.assertFalse(other.duplicate_patient_ids)
        self.assertFalse(self.patient.duplicate_patient_ids, 'a patient is not its own duplicate')

    def test_tests_to_bill_queue(self):
        presc = self.env['hms.prescription'].with_user(self.doctor_user).create({
            'patient_id': self.patient.id, 'doctor_id': self.doctor.id,
            'investigation_ids': [(6, 0, self.cbc.ids)]})
        action = self.env.ref('general_hospital_v_03.action_hms_prescription_tests_to_bill')
        search = self.env.ref('general_hospital_v_03.view_hms_prescription_search')
        domain = eval(etree.fromstring(search.arch).xpath('//filter[@name="tests_to_bill"]')[0].get('domain'))
        Presc = self.env['hms.prescription'].with_user(self.reception)
        self.assertNotIn(presc, Presc.search(domain), 'draft prescriptions are not billed yet')
        presc.action_done()
        self.assertIn(presc, Presc.search(domain))
        self.as_(self.reception, Presc.browse(presc.id)).action_create_investigation_bill()
        self.assertNotIn(presc, Presc.search(domain))
        self.assertIn('search_default_tests_to_bill', action.context)
