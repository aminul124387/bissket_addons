import re
from unittest.mock import patch

from odoo.tests import HttpCase, tagged

from odoo.addons.general_hospital_v_03.models import hms_online_report as online
from .common import HmsCommon


@tagged('post_install', '-at_install', 'hms')
class TestHmsOnlineReport(HmsCommon, HttpCase):
    """QR report download: investigation number + mobile, with brute-force limits and no access to other reports."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.patient.mobile = '+880 1711-223344'
        cls.bill = cls._make_bill(cls.patient)
        cls.other_patient = cls.env['hms.patient'].create({'name': 'Other Person', 'gender': 'female',
                                                           'mobile': '01800000000', 'age_years': 30})
        cls.other_bill = cls._make_bill(cls.other_patient)
        cls.Log = cls.env['hms.report.access.log']

    @classmethod
    def _make_bill(cls, patient):
        bill = cls.env['hms.bill'].create({'bill_type': 'investigation', 'patient_id': patient.id,
                                           'line_ids': [(0, 0, {'product_id': cls.cbc.id})]})
        bill.with_context(hms_no_payment_wizard=True).action_confirm()
        bill._register_payment(bill.amount_due, 'cash')
        test = bill.lab_test_ids
        test.write({'state': 'verified'})
        return bill

    def _csrf(self, url):
        html = self.url_open(url).text
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def _login(self, ref, mobile):
        token = self._csrf('/lab/report')
        return self.url_open('/lab/report/login', data={'csrf_token': token, 'ref': ref, 'mobile': mobile})

    # ------------------------------------------------------------------ model
    def test_01_normalize(self):
        self.assertEqual(online.normalize_mobile('+880 1711-223344'), '01711223344')
        self.assertEqual(online.normalize_mobile('008801711223344'), '01711223344')
        self.assertEqual(online.normalize_mobile('1711223344'), '01711223344')
        self.assertEqual(online.normalize_ref(' inv/26/00021 '), 'INV/26/00021')
        self.assertEqual(online.normalize_ref('INV2600021-R1'), 'INV/26/00021-R1')
        self.assertEqual(online.normalize_ref("INV/26/1' OR 1=1--<script>"), 'INV/26/1OR11--SCRIPT')

    def test_02_authenticate(self):
        bill, error = self.Log._authenticate(self.bill.name.lower(), '01711223344', '10.0.0.1')
        self.assertEqual((bill, error), (self.bill, False))
        bill, error = self.Log._authenticate(self.bill.name.replace('/', ''), '880 1711 223344', '10.0.0.1')
        self.assertEqual(bill, self.bill)
        # wrong mobile and unknown number give the same answer
        self.assertEqual(self.Log._authenticate(self.bill.name, '01711223345', '10.0.0.2')[1], 'invalid')
        self.assertEqual(self.Log._authenticate('INV/99/99999', '01711223344', '10.0.0.2')[1], 'invalid')
        # another patient's mobile does not open this bill
        self.assertEqual(self.Log._authenticate(self.bill.name, '01800000000', '10.0.0.2')[1], 'invalid')
        self.assertFalse(self.Log.search([('event', '=', 'failed')]).filtered(lambda l: '1711' in (l.note or '')))

    def test_03_lockout_per_number_and_ip(self):
        for i in range(online.MAX_FAIL_PER_REF):
            self.Log._authenticate(self.bill.name, f'0170000000{i}', f'10.1.0.{i}')
        # even the right mobile is refused while locked
        self.assertEqual(self.Log._authenticate(self.bill.name, '01711223344', '10.1.0.99')[1], 'locked')
        for i in range(online.MAX_FAIL_PER_IP):
            self.Log._authenticate(f'INV/99/{i:05d}', '01700000000', '10.2.0.1')
        self.assertEqual(self.Log._authenticate(self.other_bill.name, '01800000000', '10.2.0.1')[1], 'ip_blocked')
        # a different address can still log in to a bill that is not locked
        self.assertFalse(self.Log._authenticate(self.other_bill.name, '01800000000', '10.3.0.1')[1])

    def test_04_global_limit(self):
        with patch.object(online, 'MAX_FAIL_GLOBAL', 3):
            for i in range(3):
                self.Log._authenticate(f'INV/26/{i:05d}', '01700000000', f'10.4.0.{i}')
            self.assertEqual(self.Log._authenticate(self.bill.name, '01711223344', '10.4.0.50')[1], 'busy')

    def test_05_not_ready_cancelled_or_disabled(self):
        bill = self._make_bill(self.patient)
        bill.lab_test_ids.write({'state': 'in_lab'})
        self.assertFalse(bill._online_ready_tests())
        bill.company_id.hms_online_report = False
        self.assertEqual(self.Log._authenticate(bill.name, '01711223344')[1], 'invalid')
        self.assertFalse(bill.online_report_url)
        bill.company_id.hms_online_report = True
        self.assertIn('/lab/report?ref=', bill.online_report_url)

    def test_06_bill_print_has_qr(self):
        html, _t = self.env['ir.actions.report']._render_qweb_html('general_hospital_v_03.action_report_hms_bill',
                                                                     self.bill.ids)
        self.assertIn(b'Download your lab reports online', html)
        self.assertIn(b'report QR code', html)
        self.assertNotIn(b'1711-223344', html, 'the password (mobile) must not be printed next to the QR code')
        self.assertNotIn(b'01711223344', html)

    # ------------------------------------------------------------------ http
    def test_10_http_flow(self):
        page = self.url_open(f'/lab/report?ref={self.bill.name}')
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.headers.get('Cache-Control'), 'no-store, no-cache, must-revalidate, private')
        self.assertEqual(page.headers.get('X-Frame-Options'), 'DENY')
        res = self._login(self.bill.name, '01711 223344')
        self.assertTrue(res.url.endswith('/lab/report/view'), res.url)
        self.assertIn(self.patient.name, res.text)
        test = self.bill.lab_test_ids
        pdf = self.url_open(f'/lab/report/download/{test.id}')
        self.assertEqual(pdf.headers.get('Content-Type'), 'application/pdf')
        self.assertIn('attachment;', pdf.headers.get('Content-Disposition'))  # tests render HTML, not real PDF
        self.assertTrue(self.Log.search([('event', '=', 'download'), ('lab_test_id', '=', test.id)]))
        # another patient's report id is refused (no guessing ids)
        other = self.url_open(f'/lab/report/download/{self.other_bill.lab_test_ids.id}')
        self.assertNotEqual(other.headers.get('Content-Type'), 'application/pdf')
        self.assertTrue(self.Log.search([('event', '=', 'denied')]))
        # log out ends access
        token = re.search(r'name="csrf_token" value="([^"]+)"', res.text).group(1)
        self.url_open('/lab/report/logout', data={'csrf_token': token})
        after = self.url_open(f'/lab/report/download/{test.id}')
        self.assertNotEqual(after.headers.get('Content-Type'), 'application/pdf')

    def test_11_http_rejects_bad_requests(self):
        # no CSRF token -> refused
        res = self.url_open('/lab/report/login', data={'ref': self.bill.name, 'mobile': '01711223344'})
        self.assertEqual(res.status_code, 400)
        # wrong mobile -> generic message, no session
        res = self._login(self.bill.name, '01711223300')
        self.assertIn('not correct', res.text)
        self.assertNotIn(self.patient.name, res.text)
        self.assertNotEqual(self.url_open(f'/lab/report/download/{self.bill.lab_test_ids.id}').headers.get(
            'Content-Type'), 'application/pdf')
        # the typed value is shown back escaped (no script injection)
        res = self.url_open('/lab/report?ref=%3Cscript%3Ealert(1)%3C/script%3E')
        self.assertNotIn('<script>alert(1)', res.text)

    def test_12_due_blocks_download(self):
        bill = self.env['hms.bill'].create({'bill_type': 'investigation', 'patient_id': self.patient.id,
                                            'line_ids': [(0, 0, {'product_id': self.cbc.id})]})
        bill.with_context(hms_no_payment_wizard=True).action_confirm()
        bill.lab_test_ids.write({'state': 'verified'})
        self.company.hms_block_report_on_due = True
        res = self._login(bill.name, '01711223344')
        self.assertIn('due amount', res.text)
        pdf = self.url_open(f'/lab/report/download/{bill.lab_test_ids.id}')
        self.assertNotEqual(pdf.headers.get('Content-Type'), 'application/pdf')
