from odoo import http, _
from odoo.exceptions import AccessError, MissingError
from odoo.http import request

from odoo.addons.portal.controllers.portal import CustomerPortal


class HmsPatientPortal(CustomerPortal):
    """Patient login: own appointments, bills, prescriptions and verified lab reports."""

    def _hms_patient(self):
        return request.env['hms.patient'].sudo().search(
            [('partner_id', '=', request.env.user.partner_id.id)], limit=1)

    def _prepare_home_portal_values(self, counters):
        values = super()._prepare_home_portal_values(counters)
        if 'hms_count' in counters:
            patient = self._hms_patient()
            values['hms_count'] = len(patient.lab_test_ids) + len(patient.bill_ids) if patient else 0
        return values

    @http.route(['/my/hospital'], type='http', auth='user', website=True)
    def portal_my_hospital(self, **kw):
        patient = self._hms_patient()
        if not patient:
            return request.redirect('/my')
        values = self._prepare_portal_layout_values()
        values.update({
            'patient': patient,
            'appointments': patient.appointment_ids.sorted('appointment_datetime', reverse=True)[:30],
            'bills': patient.bill_ids.filtered(lambda b: b.state == 'confirmed').sorted('date', reverse=True),
            'lab_tests': patient.lab_test_ids.filtered(lambda t: t.state in ('verified', 'delivered')),
            'prescriptions': patient.prescription_ids.filtered(lambda p: p.state == 'done'),
            'page_name': 'hms_hospital',
        })
        return request.render('general_hospital_v_03.portal_my_hospital', values)

    def _hms_owned(self, model, record_id):
        patient = self._hms_patient()
        record = request.env[model].sudo().browse(int(record_id)).exists()
        if not record or not patient or record.patient_id != patient:
            raise MissingError(_('This document does not exist.'))
        return record

    @http.route(['/my/hospital/lab/<int:test_id>'], type='http', auth='user', website=True)
    def portal_lab_report(self, test_id, **kw):
        test = self._hms_owned('hms.lab.test', test_id)
        if test.state not in ('verified', 'delivered'):
            raise AccessError(_('Report is not ready yet.'))
        return self._hms_pdf('general_hospital_v_03.action_report_lab_result', test, f"{test.name}.pdf")

    @http.route(['/my/hospital/bill/<int:bill_id>'], type='http', auth='user', website=True)
    def portal_bill(self, bill_id, **kw):
        bill = self._hms_owned('hms.bill', bill_id)
        return self._hms_pdf('general_hospital_v_03.action_report_hms_bill', bill, f"{bill.name}.pdf")

    @http.route(['/my/hospital/prescription/<int:presc_id>'], type='http', auth='user', website=True)
    def portal_prescription(self, presc_id, **kw):
        presc = self._hms_owned('hms.prescription', presc_id)
        return self._hms_pdf('general_hospital_v_03.action_report_prescription', presc, f"{presc.name}.pdf")

    def _hms_pdf(self, report_ref, record, filename):
        pdf, _type = request.env['ir.actions.report'].sudo()._render_qweb_pdf(report_ref, record.ids)
        return request.make_response(pdf, headers=[
            ('Content-Type', 'application/pdf'), ('Content-Length', len(pdf)),
            ('Content-Disposition', f'inline; filename="{filename}"')])
