from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import HmsCommon


@tagged('post_install', '-at_install', 'hms')
class TestHmsStickers(HmsCommon):
    """Barcodes exist from billing: on the invoice, on container stickers, and they survive collection."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        SampleType = cls.env['hms.sample.type']
        cls.blood = cls.cbc.sample_type_id
        cls.urine_type = SampleType.create({'name': 'Urine (test)', 'container': 'Sterile pot', 'label_copies': 2})
        Product = cls.env['product.product']
        common = {'type': 'service', 'is_hms_service': True, 'hms_category': 'investigation', 'is_lab_test': True}
        cls.lipid = Product.create(dict(common, name='Lipid Profile', list_price=1200, lab_report_type='parameters',
                                        sample_required=True, sample_type_id=cls.blood.id,
                                        lab_parameter_ids=[(0, 0, {'name': 'Cholesterol'})]))
        cls.urine = Product.create(dict(common, name='Urine R/E', list_price=300, lab_report_type='parameters',
                                        sample_required=True, sample_type_id=cls.urine_type.id,
                                        lab_parameter_ids=[(0, 0, {'name': 'Colour'})]))
        cls.ecg = Product.create(dict(common, name='ECG', list_price=400, lab_report_type='text', sample_required=False))

    def _bill(self):
        bill = self.env['hms.bill'].create({
            'bill_type': 'investigation', 'patient_id': self.patient.id,
            'line_ids': [(0, 0, {'product_id': p.id}) for p in (self.cbc, self.lipid, self.urine, self.ecg)],
        })
        bill.with_context(hms_no_payment_wizard=True).action_confirm()
        return bill

    @staticmethod
    def _report_of(action):
        # without a document layout chosen, Odoo first opens the layout setup and carries the report in its context
        return action.get('report_name') or action.get('context', {}).get('report_action', {}).get('report_name')

    def _tests(self, bill, product):
        return bill.lab_test_ids.filtered(lambda t: t.product_id == product)

    def test_01_barcodes_from_billing(self):
        bill = self._bill()
        cbc, lipid, urine, ecg = (self._tests(bill, p) for p in (self.cbc, self.lipid, self.urine, self.ecg))
        # one container per sample type, ready before collection
        self.assertEqual(cbc.sample_id, lipid.sample_id, 'same tube for tests of the same sample type')
        self.assertNotEqual(cbc.sample_id, urine.sample_id)
        self.assertEqual(cbc.sample_id.state, 'pending')
        self.assertEqual(cbc.sample_id.bill_id, bill)
        self.assertFalse(cbc.sample_id.collected_datetime)
        # items without a sample are tracked with their own barcode
        self.assertFalse(ecg.sample_id)
        self.assertTrue(ecg.barcode)
        self.assertEqual(ecg.tracking_barcode, ecg.barcode)
        self.assertEqual(cbc.tracking_barcode, cbc.sample_id.barcode)
        items = bill._tracking_items()
        self.assertEqual(len(items), 3)
        self.assertEqual({i['barcode'] for i in items}, {cbc.sample_id.barcode, urine.sample_id.barcode, ecg.barcode})
        # invoice shows the bill barcode and every tracking barcode
        html = self.env['ir.actions.report']._render_qweb_html('general_hospital_v_03.action_report_hms_bill', bill.ids)[0].decode()
        self.assertIn('Item Tracking', html)
        for code in (bill.name, cbc.sample_id.barcode, urine.sample_id.barcode, ecg.barcode):
            self.assertIn(code, html)
        # stickers: blood x1, urine x2 (label_copies), ECG x1
        html = self.env['ir.actions.report']._render_qweb_html('general_hospital_v_03.action_report_bill_stickers', bill.ids)[0].decode()
        self.assertEqual(html.count('o_hms_sticker'), 4)
        self.assertEqual(self._report_of(bill.action_print_stickers()), 'general_hospital_v_03.report_bill_stickers')
        # find the bill by a sticker barcode
        Bill = self.env['hms.bill']
        self.assertEqual(Bill.search([('barcode_search', 'ilike', urine.sample_id.barcode)]), bill)
        self.assertEqual(Bill.search([('barcode_search', 'ilike', ecg.barcode)]), bill)
        # a sample still to collect cannot be received by scanning
        with self.assertRaises(UserError):
            self.env['hms.lab.sample'].receive_by_barcode(urine.sample_id.barcode)

    def test_02_collection_keeps_the_billed_barcode(self):
        bill = self._bill()
        cbc, lipid = self._tests(bill, self.cbc), self._tests(bill, self.lipid)
        tube = cbc.sample_id
        code = tube.barcode
        # collect only the CBC: the billed barcode is reused, the lipid waits on a new tube
        self.env['hms.sample.collect.wizard'].create({'test_ids': [(6, 0, cbc.ids)], 'print_labels': False}).action_collect()
        self.assertEqual(cbc.sample_id, tube)
        self.assertEqual(tube.barcode, code)
        self.assertEqual(tube.state, 'collected')
        self.assertTrue(tube.collected_datetime)
        self.assertEqual(lipid.state, 'requested')
        self.assertTrue(lipid.sample_id and lipid.sample_id != tube)
        self.assertEqual(lipid.sample_id.state, 'pending')
        # collecting the rest together reuses the pending tube as well
        wiz = self.env['hms.sample.collect.wizard'].create({
            'test_ids': [(6, 0, bill.lab_test_ids.filtered(lambda t: t.state == 'requested').ids)], 'print_labels': True})
        action = wiz.action_collect()
        self.assertEqual(self._report_of(action), 'general_hospital_v_03.report_sample_label')
        self.assertFalse(bill.lab_sample_ids.filtered(lambda s: s.state == 'pending'))
        # scanning in the lab
        self.env['hms.lab.sample'].receive_by_barcode(code)
        self.assertEqual(tube.state, 'received')
        self.assertEqual(cbc.state, 'in_lab')
        # a rejected tube gets a fresh barcode for recollection
        tube.rejection_reason = 'Haemolysed'
        tube.action_reject()
        self.assertEqual(cbc.state, 'requested')
        self.assertEqual(cbc.sample_id.state, 'pending')
        self.assertNotEqual(cbc.sample_id.barcode, code)

    def test_03_cancel_releases_pending_tube(self):
        bill = self._bill()
        urine = self._tests(bill, self.urine)
        tube = urine.sample_id
        urine.action_cancel()
        self.assertEqual(tube.state, 'cancelled')
        self.assertEqual(len(bill._tracking_items()), 2)
        html = self.env['ir.actions.report']._render_qweb_html(
            'general_hospital_v_03.action_report_lab_test_sticker', bill.lab_test_ids.ids)[0].decode()
        self.assertEqual(html.count('o_hms_sticker'), 4)
