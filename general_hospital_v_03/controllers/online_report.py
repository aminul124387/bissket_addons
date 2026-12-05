"""Public lab report download (QR code on the investigation bill).

Login: investigation (bill) number + the patient's registered mobile number. See models/hms_online_report.py
for the brute-force limits and the attempt log.
"""
import time

from odoo import http
from odoo.http import request

from odoo.addons.general_hospital_v_03.models.hms_online_report import normalize_ref

SESSION_KEY = 'hms_lab_report'
SECURITY_HEADERS = [
    ('Cache-Control', 'no-store, no-cache, must-revalidate, private'),
    ('Pragma', 'no-cache'),
    ('X-Frame-Options', 'DENY'),
    ('X-Content-Type-Options', 'nosniff'),
    ('Referrer-Policy', 'no-referrer'),
    ('X-Robots-Tag', 'noindex, nofollow'),
    ('Content-Security-Policy', "frame-ancestors 'none'; form-action 'self'"),
]
ERRORS = {
    'invalid': ('The investigation number or mobile number is not correct.'),
    'locked': ('Too many wrong tries for this investigation number. Please try again after 30 minutes '
                'or contact the hospital reception.'),
    'ip_blocked': ('Too many wrong tries from your network. Please try again after 15 minutes.'),
    'busy': ('The report service is busy. Please try again in a few minutes.'),
    'expired': ('Your session has ended. Please log in again.'),
    'disabled': ('Online report download is not available.'),
}


class HmsOnlineLabReport(http.Controller):

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _secure(response, status=None):
        for name, value in SECURITY_HEADERS:
            response.headers[name] = value
        if status:
            response.status_code = status
        return response

    @staticmethod
    def _client():
        req = request.httprequest
        return req.remote_addr or '', (req.headers.get('User-Agent') or '')[:200]

    def _render_login(self, ref='', error=None, status=None):
        response = request.render('general_hospital_v_03.online_report_login', {
            'ref': normalize_ref(ref), 'error': request.env._(ERRORS[error]) if error else None,
            'company': request.env.company.sudo(),
        })
        return self._secure(response, status)

    def _session_bill(self):
        """The bill this browser logged in for, if the login is still valid."""
        data = request.session.get(SESSION_KEY)
        if not isinstance(data, dict):
            return None
        Log = request.env['hms.report.access.log'].sudo()
        bill = request.env['hms.bill'].sudo().browse(int(data.get('bill_id') or 0)).exists()
        if not bill or float(data.get('exp') or 0) < time.time():
            request.session.pop(SESSION_KEY, None)
            return None
        # still a valid, confirmed bill (a later revision takes its place)
        current = Log._find_bill(bill.name)
        if not current or current.patient_id != bill.patient_id:
            request.session.pop(SESSION_KEY, None)
            return None
        return current

    # ------------------------------------------------------------------ pages
    @http.route('/lab/report', type='http', auth='public', website=True, sitemap=False, methods=['GET'])
    def report_login(self, ref='', **kw):
        bill = self._session_bill()
        if bill and (not ref or normalize_ref(ref) == bill.name):
            return request.redirect('/lab/report/view')
        return self._render_login(ref)

    @http.route('/lab/report/login', type='http', auth='public', website=True, sitemap=False, methods=['POST'])
    def report_do_login(self, ref='', mobile='', **post):
        ip, agent = self._client()
        if post.get('website_url'):  # honeypot, hidden from people: bots fill every field
            request.env['hms.report.access.log'].sudo()._log('failed', normalize_ref(ref), ip, agent, note='honeypot')
            return self._render_login(ref, 'invalid')
        bill, error = request.env['hms.report.access.log'].sudo()._authenticate(ref[:60], mobile[:30], ip, agent)
        if error:
            return self._render_login(ref, error, status=429 if error != 'invalid' else None)
        minutes = max(bill.company_id.hms_online_report_minutes or 15, 1)
        request.session[SESSION_KEY] = {'bill_id': bill.id, 'exp': time.time() + minutes * 60}
        request.session.should_rotate = True  # new session id after login (no session fixation)
        return request.redirect('/lab/report/view')

    @http.route('/lab/report/view', type='http', auth='public', website=True, sitemap=False, methods=['GET'])
    def report_view(self, **kw):
        bill = self._session_bill()
        if not bill:
            return self._render_login(error='expired')
        tests = bill.lab_test_ids.filtered(lambda t: t.state != 'cancelled').sorted('id')
        response = request.render('general_hospital_v_03.online_report_list', {
            'bill': bill, 'patient': bill.patient_id, 'tests': tests, 'ready': bill._online_ready_tests(),
            'blocked_by_due': bill._online_blocked_by_due(), 'company': bill.company_id,
        })
        return self._secure(response)

    @http.route(['/lab/report/download/<int:test_id>', '/lab/report/download/all'], type='http', auth='public',
                website=True, sitemap=False, methods=['GET'])
    def report_download(self, test_id=None, **kw):
        bill = self._session_bill()
        if not bill:
            return self._render_login(error='expired')
        ip, agent = self._client()
        Log = request.env['hms.report.access.log'].sudo()
        ready = bill._online_ready_tests()
        tests = ready if test_id is None else ready.filtered(lambda t: t.id == test_id)
        if not tests or bill._online_blocked_by_due():
            Log._log('denied', bill.name, ip, agent, bill=bill, note='not ready or due' if tests else 'not on bill')
            return request.redirect('/lab/report/view')
        pdf, _type = request.env['ir.actions.report'].sudo()._render_qweb_pdf(
            'general_hospital_v_03.action_report_lab_result', tests.ids)
        for test in tests:
            Log._log('download', bill.name, ip, agent, bill=bill, test=test)
        name = (tests.name if len(tests) == 1 else bill.name).replace('/', '-')
        response = request.make_response(pdf, headers=[
            ('Content-Type', 'application/pdf'), ('Content-Length', len(pdf)),
            ('Content-Disposition', f'attachment; filename="{name}-report.pdf"')])
        return self._secure(response)

    @http.route('/lab/report/logout', type='http', auth='public', website=True, sitemap=False, methods=['POST'])
    def report_logout(self, **kw):
        request.session.pop(SESSION_KEY, None)
        request.session.should_rotate = True
        return request.redirect('/lab/report')
