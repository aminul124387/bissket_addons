from odoo.exceptions import UserError
from odoo.tests import Form, tagged  # noqa: F401

from .common import HmsCommon


@tagged('post_install', '-at_install', 'hms')
class TestHmsRevision(HmsCommon):
    """Revise and cancel admissions, investigation bills and lab orders with reasons and remarks."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Product = cls.env['product.product']
        common = {'type': 'service', 'is_hms_service': True, 'hms_category': 'investigation', 'is_lab_test': True}
        cls.lipid = Product.create(dict(common, name='Lipid', list_price=1200, lab_report_type='parameters',
                                        sample_required=True, sample_type_id=cls.cbc.sample_type_id.id,
                                        lab_parameter_ids=[(0, 0, {'name': 'Cholesterol'})]))
        cls.ecg = Product.create(dict(common, name='ECG', list_price=400, lab_report_type='text', sample_required=False))
        cls.reason = cls.env.ref('general_hospital_v_03.cancel_reason_doctor_advice')
        cls.cardio = cls.env['hms.doctor'].create({'name': 'Dr. Heart', 'department_id': cls.dept_med.id})

    def _paid_bill(self, products):
        bill = self.env['hms.bill'].create({
            'bill_type': 'investigation', 'patient_id': self.patient.id,
            'line_ids': [(0, 0, {'product_id': p.id}) for p in products],
        })
        bill.with_context(hms_no_payment_wizard=True).action_confirm()
        bill._register_payment(bill.amount_due, 'cash')
        return bill

    def _admission(self):
        adm = self.env['hms.admission'].create({'patient_id': self.patient.id, 'doctor_id': self.doctor.id,
                                                'bed_id': self.general_beds[0].id, 'admission_datetime': self.ago(days=2)})
        adm.action_admit()
        return adm

    # ------------------------------------------------------------------ investigation bill
    def test_01_revise_bill_keeps_barcodes_and_money(self):
        bill = self._paid_bill([self.cbc, self.lipid, self.ecg])
        cbc_test = bill.lab_test_ids.filtered(lambda t: t.product_id == self.cbc)
        tube = cbc_test.sample_id
        self.env['hms.sample.collect.wizard'].create({'test_ids': [(6, 0, cbc_test.ids)],
                                                      'print_labels': False}).action_collect()
        ecg_line = bill.line_ids.filtered(lambda l: l.product_id == self.ecg)
        xray = self.env['product.product'].create({'name': 'X-Ray Lab', 'type': 'service', 'list_price': 800,
                                                   'is_hms_service': True, 'is_lab_test': True,
                                                   'lab_report_type': 'text'})
        action = self.env['hms.bill.revise.wizard'].create({
            'bill_id': bill.id, 'remove_line_ids': [(6, 0, ecg_line.ids)], 'add_product_ids': [(6, 0, xray.ids)],
            'reason_id': self.reason.id, 'remarks': 'Doctor changed the advice'}).action_confirm()
        new = self.env['hms.bill'].browse(action['res_id'])
        self.assertEqual(bill.state, 'cancelled')
        self.assertEqual(new.revised_from_id, bill)
        self.assertEqual(new.name, f'{bill.name}-R1')
        self.assertEqual(new.state, 'confirmed')
        # kept orders moved with their sample and barcode; the removed one is cancelled with a credit note
        self.assertEqual(cbc_test.bill_id, new)
        self.assertEqual(cbc_test.state, 'collected')
        self.assertEqual(cbc_test.sample_id, tube)
        self.assertEqual(tube.bill_id, new)
        self.assertEqual(bill.lab_test_ids.filtered(lambda t: t.product_id == self.ecg).state, 'cancelled')
        self.assertTrue(bill.refund_move_ids)
        # 2100 paid before; new bill 500 + 1200 + 800 = 2500 -> 400 due
        self.assertAlmostEqual(new.amount_patient, 2500)
        self.assertAlmostEqual(new.amount_due, 400)
        logs = self.env['hms.revision.log'].search([('bill_id', 'in', (bill | new).ids)])
        self.assertEqual(set(logs.mapped('action')), {'revise'})
        self.assertIn('ECG', logs[0].changes)
        with self.assertRaises(UserError):
            bill._revise(bill.line_ids, self.env['product.product'], 'again')

    def test_02_revise_smaller_bill_refunds_excess(self):
        bill = self._paid_bill([self.cbc, self.lipid])
        lipid_line = bill.line_ids.filtered(lambda l: l.product_id == self.lipid)
        new, payments = bill._revise(lipid_line, self.env['product.product'], 'Lipid not needed',
                                     refund_method='cash')
        self.assertAlmostEqual(new.amount_due, 0)
        self.assertAlmostEqual(payments.amount, 1200)
        self.assertAlmostEqual(new._open_credit(), 0)

    def test_03_revise_needs_remarks_and_changes(self):
        bill = self._paid_bill([self.cbc])
        with self.assertRaises(UserError):
            bill._revise(bill.line_ids[:0], self.env['product.product'], 'nothing changed')
        with self.assertRaises(UserError):
            bill._revise(bill.line_ids, self.env['product.product'], 'empty bill')
        with self.assertRaises(UserError):
            bill._revise(bill.line_ids[:0], self.lipid, '   ')

    def test_04_bill_cancel_wizard_records_reason(self):
        bill = self._paid_bill([self.cbc, self.ecg])
        ecg_line = bill.line_ids.filtered(lambda l: l.product_id == self.ecg)
        self.env['hms.bill.cancel.wizard'].create({
            'bill_id': bill.id, 'mode': 'lines', 'line_ids': [(6, 0, ecg_line.ids)], 'refund_method': 'cash',
            'reason_id': self.env.ref('general_hospital_v_03.cancel_reason_test_unavailable').id,
            'reason': 'Machine down'}).action_confirm()
        self.assertEqual(bill.state, 'confirmed')
        self.assertEqual(ecg_line.state, 'cancelled')
        ecg_test = ecg_line.lab_test_ids
        self.assertEqual(ecg_test.cancel_remarks, 'Machine down')
        log = bill.revision_log_ids
        self.assertEqual(log.action, 'partial_cancel')
        self.assertIn('Test / machine not available', bill.cancel_reason)

    # ------------------------------------------------------------------ lab orders
    def test_05_cancel_lab_order_reverses_bill_item(self):
        bill = self._paid_bill([self.cbc, self.ecg])
        ecg_test = bill.lab_test_ids.filtered(lambda t: t.product_id == self.ecg)
        action = ecg_test.action_open_cancel_wizard()
        wiz = self.env['hms.remark.wizard'].with_context(action['context']).create({
            'remarks': 'Patient refused', 'refund_method': 'cash'})
        self.assertTrue(wiz.billed)
        wiz.action_confirm()
        self.assertEqual(ecg_test.state, 'cancelled')
        self.assertEqual(ecg_test.bill_line_id.state, 'cancelled')
        self.assertAlmostEqual(bill.amount_refunded, 400)
        self.assertEqual(ecg_test.revision_log_ids.remarks, 'Patient refused')
        with self.assertRaises(UserError):
            bill.lab_test_ids.filtered(lambda t: t.product_id == self.cbc)._cancel_with_remarks('')

    def test_06_cancel_ward_test_cancels_admission_charge(self):
        adm = self._admission()
        charge = self.env['hms.admission.charge'].create({'admission_id': adm.id, 'product_id': self.cbc.id,
                                                          'source': 'investigation'})
        charge.lab_test_ids._cancel_with_remarks('Not fasting')
        self.assertEqual(charge.state, 'cancelled')
        self.assertEqual(charge.lab_test_ids.cancel_remarks, 'Not fasting')

    # ------------------------------------------------------------------ admissions
    def test_07_revise_admission(self):
        adm = self._admission()
        wiz = Form(self.env['hms.admission.revise.wizard'].with_context(default_admission_id=adm.id))
        self.assertEqual(wiz.doctor_id, self.doctor)
        wiz.doctor_id = self.cardio
        wiz.admission_type = 'emergency'
        wiz.admission_datetime = self.ago(days=3)
        wiz.remarks = 'Wrong consultant at night'
        wiz.save().action_confirm()
        self.assertEqual(adm.doctor_id, self.cardio)
        self.assertEqual(adm.revision_no, 1)
        self.assertEqual(adm.allocation_ids.start_datetime, adm.admission_datetime)
        self.assertEqual(adm.stay_days, 3)
        log = adm.revision_log_ids
        self.assertRegex(log.changes, r'Attending Consultant: Dr\. Test.* -> Dr\. Heart')
        self.assertIn('Admission Type', log.changes)
        with self.assertRaises(UserError):  # nothing changed
            adm._revise({'doctor_id': self.cardio.id}, 'same again')
        with self.assertRaises(UserError):
            adm._revise({'admission_datetime': self.ago(days=-1)}, 'future')

    def test_08_revise_admission_in_billing_rebuilds_draft_bill(self):
        adm = self._admission()
        adm.action_prepare_bill()
        before = adm.bill_id.amount_patient
        adm._revise({'admission_datetime': self.ago(days=4)}, 'Admission time was entered late')
        self.assertEqual(adm.state, 'billing')
        self.assertGreater(adm.bill_id.amount_patient, before)
        adm.bill_id.with_context(hms_no_payment_wizard=True).action_confirm()
        with self.assertRaises(UserError):
            adm.action_open_revise_wizard()

    def test_09_cancel_admission_with_remarks(self):
        adm = self._admission()
        bed = adm.current_bed_id
        action = adm.action_open_cancel_wizard()
        self.env['hms.remark.wizard'].with_context(action['context']).create({
            'reason_id': self.env.ref('general_hospital_v_03.cancel_reason_referred').id,
            'remarks': 'Taken to another hospital'}).action_confirm()
        self.assertEqual(adm.state, 'cancelled')
        self.assertEqual(bed.state, 'available')
        self.assertEqual(adm.cancel_remarks, 'Taken to another hospital')
        self.assertEqual(adm.cancel_reason_id.name, 'Referred to another hospital')
        self.assertEqual(adm.revision_log_ids.action, 'cancel')

    def test_10_cancel_admission_blocked_with_advance(self):
        adm = self._admission()
        adm._register_advance(1000, 'cash')
        with self.assertRaises(UserError):
            adm.action_open_cancel_wizard()
