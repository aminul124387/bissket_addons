"""Online lab report download: patient scans the QR on the investigation bill, logs in with the
investigation (bill) number and the registered mobile number, and downloads the verified reports.

Security measures (the page is public, so treat every input as hostile):
* same answer for "unknown bill" and "wrong mobile" (no way to find which bills exist), constant-time compare;
* brute-force limits: per investigation number, per IP address and for the whole site, counted from the
  attempt log, with a cool-down period;
* only confirmed bills, only verified / delivered reports, due-payment rule of the hospital applied;
* the login only lives in the visitor's server-side session for a short time (session id rotated at login),
  every download checks the report really belongs to that bill (no guessing of report ids);
* every attempt and download is logged (IP, browser, result); the mobile number is never stored in the log.
"""
import hmac
import re
from datetime import timedelta
from urllib.parse import quote

from odoo import api, fields, models

MAX_FAIL_PER_REF = 5        # wrong mobile numbers for one investigation number
REF_WINDOW_MIN = 30
MAX_FAIL_PER_IP = 10        # failed logins from one address
IP_WINDOW_MIN = 15
MAX_FAIL_GLOBAL = 300       # distributed guessing across the whole site
GLOBAL_WINDOW_MIN = 5
LOG_KEEP_DAYS = 180

REF_CLEAN_RE = re.compile(r'[^A-Z0-9/\-]')
REF_COMPACT_RE = re.compile(r'^([A-Z]+)(\d{2})(\d{3,})(-?R\d+)?$')


def normalize_ref(value):
    """Upper-case, keep only A-Z 0-9 / - ; also accept the number typed without slashes (INV2600021)."""
    ref = REF_CLEAN_RE.sub('', (value or '').upper())[:40]
    match = REF_COMPACT_RE.match(ref) if '/' not in ref else None
    if match:
        prefix, year, number, rev = match.groups()
        ref = f'{prefix}/{year}/{number}' + (f"-{rev.lstrip('-')}" if rev else '')
    return ref


def normalize_mobile(value):
    """Digits only, Bangladesh numbers in the local 01XXXXXXXXX form (+880 / 880 / 0088 prefixes removed)."""
    digits = re.sub(r'\D', '', value or '')[:20]
    if digits.startswith('00'):
        digits = digits[2:]
    if digits.startswith('880') and len(digits) == 13:
        digits = '0' + digits[3:]
    elif digits.startswith('1') and len(digits) == 10:
        digits = '0' + digits
    return digits


class HmsReportAccessLog(models.Model):
    _name = 'hms.report.access.log'
    _description = 'Online Report Access Log'
    _order = 'id desc'
    _rec_name = 'ref'

    date = fields.Datetime(default=fields.Datetime.now, required=True, readonly=True, index=True)
    ref = fields.Char(string='Investigation No (typed)', readonly=True, index=True)
    ip_address = fields.Char(string='IP Address', readonly=True, index=True)
    user_agent = fields.Char(string='Browser', readonly=True)
    bill_id = fields.Many2one('hms.bill', readonly=True, ondelete='set null', index=True)
    patient_id = fields.Many2one(related='bill_id.patient_id')
    lab_test_id = fields.Many2one('hms.lab.test', string='Report', readonly=True, ondelete='set null')
    event = fields.Selection([
        ('login', 'Login'),
        ('failed', 'Wrong Number / Mobile'),
        ('locked', 'Blocked: Too Many Tries (Number)'),
        ('ip_blocked', 'Blocked: Too Many Tries (IP)'),
        ('busy', 'Blocked: Site-wide Limit'),
        ('download', 'Report Downloaded'),
        ('denied', 'Download Refused'),
    ], required=True, readonly=True, index=True)
    note = fields.Char(readonly=True)
    is_failure = fields.Boolean(compute='_compute_is_failure', store=True, index=True)

    @api.depends('event')
    def _compute_is_failure(self):
        for log in self:
            log.is_failure = log.event == 'failed'

    @api.autovacuum
    def _gc_old_logs(self):
        self.search([('date', '<', fields.Datetime.now() - timedelta(days=LOG_KEEP_DAYS))]).unlink()

    # ------------------------------------------------------------------
    @api.model
    def _log(self, event, ref=False, ip=False, user_agent=False, bill=False, test=False, note=False):
        return self.sudo().create({
            'event': event, 'ref': (ref or '')[:40] or False, 'ip_address': (ip or '')[:64] or False,
            'user_agent': (user_agent or '')[:200] or False, 'bill_id': bill.id if bill else False,
            'lab_test_id': test.id if test else False, 'note': note,
        })

    @api.model
    def _failures(self, minutes, domain):
        since = fields.Datetime.now() - timedelta(minutes=minutes)
        return self.sudo().search_count([('is_failure', '=', True), ('date', '>=', since)] + domain)

    @api.model
    def _find_bill(self, ref):
        """The bill for a typed number; a revised bill leads to its latest revision."""
        if not ref:
            return self.env['hms.bill']
        bill = self.env['hms.bill'].sudo().search([('name', '=', ref)], limit=1)
        while bill and bill.state == 'cancelled' and bill.revision_ids:
            bill = bill.revision_ids.filtered(lambda b: b.state != 'cancelled')[:1] or bill.revision_ids[:1]
        if not bill or bill.state != 'confirmed' or not bill.lab_test_ids:
            return self.env['hms.bill']
        if not bill.company_id.hms_online_report:
            return self.env['hms.bill']
        return bill

    @api.model
    def _authenticate(self, ref_typed, mobile_typed, ip=False, user_agent=False):
        """Check investigation number + mobile. Returns (bill, error_code); error_code is False on success.

        error codes: 'invalid' (wrong number or mobile, never says which), 'locked', 'ip_blocked', 'busy'.
        """
        ref = normalize_ref(ref_typed)
        mobile = normalize_mobile(mobile_typed)
        Bill = self.env['hms.bill']
        if self._failures(GLOBAL_WINDOW_MIN, []) >= MAX_FAIL_GLOBAL:
            self._log('busy', ref, ip, user_agent)
            return Bill, 'busy'
        if ip and self._failures(IP_WINDOW_MIN, [('ip_address', '=', ip[:64])]) >= MAX_FAIL_PER_IP:
            self._log('ip_blocked', ref, ip, user_agent)
            return Bill, 'ip_blocked'
        if ref and self._failures(REF_WINDOW_MIN, [('ref', '=', ref)]) >= MAX_FAIL_PER_REF:
            self._log('locked', ref, ip, user_agent)
            return Bill, 'locked'
        bill = self._find_bill(ref)
        expected = normalize_mobile(bill.patient_id.mobile) if bill else ''
        # compare even when there is no bill, so the answer time does not tell whether the number exists
        ok = hmac.compare_digest((expected or 'x' * 11).encode(), (mobile or '-').encode())
        if not (bill and expected and len(expected) >= 6 and ok):
            self._log('failed', ref, ip, user_agent, bill=bill or False)
            return Bill, 'invalid'
        self._log('login', ref, ip, user_agent, bill=bill)
        return bill, False


class HmsBillOnlineReport(models.Model):
    _inherit = 'hms.bill'

    online_report_url = fields.Char(compute='_compute_online_report_url', string='Online Report Link')

    @api.depends('name', 'company_id.hms_online_report', 'company_id.hms_online_report_url')
    def _compute_online_report_url(self):
        icp = self.env['ir.config_parameter'].sudo()
        for bill in self:
            base = (bill.company_id.hms_online_report_url or icp.get_param('web.base.url') or '').rstrip('/')
            bill.online_report_url = f'{base}/lab/report?ref={quote(bill.name or "")}' \
                if bill.company_id.hms_online_report and bill.name and bill.name != 'New' else False

    def _online_ready_tests(self):
        self.ensure_one()
        return self.lab_test_ids.filtered(lambda t: t.state in ('verified', 'delivered'))

    def _online_blocked_by_due(self):
        self.ensure_one()
        return bool(self.company_id.hms_block_report_on_due and self.amount_due > 0)


class ResCompanyOnlineReport(models.Model):
    _inherit = 'res.company'

    hms_online_report = fields.Boolean(string='Online Lab Report Download', default=True,
                                       help='Print a QR code on investigation bills; patients log in with the '
                                            'investigation number and their mobile number to download verified reports.')
    hms_online_report_url = fields.Char(string='Public Website Address',
                                        help='Address patients reach from the internet, e.g. https://reports.hospital.com '
                                             '(empty = the server address). Use https.')
    hms_online_report_minutes = fields.Integer(string='Online Login Valid (minutes)', default=15)


class ResConfigSettingsOnlineReport(models.TransientModel):
    _inherit = 'res.config.settings'

    hms_online_report = fields.Boolean(related='company_id.hms_online_report', readonly=False)
    hms_online_report_url = fields.Char(related='company_id.hms_online_report_url', readonly=False)
    hms_online_report_minutes = fields.Integer(related='company_id.hms_online_report_minutes', readonly=False)


class IrActionsReportQr(models.Model):
    _inherit = 'ir.actions.report'

    @api.model
    def _hms_qr_src(self, value, size=300):
        import base64
        if not value:
            return ''
        try:
            png = self.barcode('QR', value, width=size, height=size, quiet=False)
        except (ValueError, AttributeError):
            return ''
        return 'data:image/png;base64,' + base64.b64encode(png).decode()
