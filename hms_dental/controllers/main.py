import re

from odoo import _, fields, http
from odoo.exceptions import MissingError
from odoo.http import request

from odoo.addons.general_hospital_v_03.controllers.portal import HmsPatientPortal

MOBILE_RE = re.compile(r'^\+?[0-9][0-9\s\-]{6,18}$')
EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']


class DentalAppointmentRequest(http.Controller):
    """Public page where anyone can ask for a dental appointment (no login needed)."""

    def _dentists(self):
        return request.env['hms.doctor'].sudo().search([('is_dentist', '=', True), ('state', '=', 'active')])

    @staticmethod
    def _schedule_text(dentist):
        days = sorted({int(s.weekday) for s in dentist.schedule_ids})
        return ', '.join(WEEKDAYS[d] for d in days)

    def _render_form(self, values=None, error=None):
        Request = request.env['hms.dental.request']
        return request.render('hms_dental.dental_appointment_page', {
            'dentists': self._dentists(),
            'schedule_text': self._schedule_text,
            'time_slots': Request._fields['time_slot'].selection,
            'values': values or {},
            'error': error,
            'today': fields.Date.to_string(fields.Date.context_today(Request)),
            'company': request.env.company.sudo(),
        })

    @http.route('/dental/appointment', type='http', auth='public', website=True, sitemap=True)
    def appointment_form(self, **kw):
        return self._render_form(values=kw)

    @http.route('/dental/appointment/submit', type='http', auth='public', website=True, methods=['POST'], sitemap=False)
    def appointment_submit(self, **post):
        if post.get('website_url'):  # honeypot field, hidden from people
            return request.redirect('/dental/appointment/thanks')
        name = (post.get('patient_name') or '').strip()[:128]
        mobile = (post.get('mobile') or '').strip()[:32]
        email = (post.get('email') or '').strip()[:128]
        complaint = (post.get('complaint') or '').strip()[:2000]
        errors = []
        if not name:
            errors.append(_('Please enter the patient name.'))
        if not MOBILE_RE.match(mobile):
            errors.append(_('Please enter a valid mobile number.'))
        if email and not EMAIL_RE.match(email):
            errors.append(_('Please enter a valid email address.'))
        try:
            preferred = fields.Date.to_date(post.get('preferred_date'))
        except (TypeError, ValueError):
            preferred = False
        if not preferred or preferred < fields.Date.context_today(request.env['hms.dental.request']):
            errors.append(_('Please choose today or a later date.'))
        slots = dict(request.env['hms.dental.request']._fields['time_slot'].selection)
        slot = post.get('time_slot') if post.get('time_slot') in slots else 'evening'
        dentist = False
        if post.get('dentist_id'):
            try:
                dentist = self._dentists().filtered(lambda d: d.id == int(post['dentist_id']))[:1]
            except ValueError:
                dentist = False
        try:
            age = max(0, min(int(post.get('age') or 0), 120))
        except ValueError:
            age = 0
        gender = post.get('gender') if post.get('gender') in ('male', 'female', 'other') else 'male'
        if errors:
            return self._render_form(values=post, error='\n'.join(errors))
        req = request.env['hms.dental.request'].sudo().create({
            'patient_name': name, 'mobile': mobile, 'email': email or False, 'age': age, 'gender': gender,
            'preferred_date': preferred, 'time_slot': slot, 'dentist_id': dentist.id if dentist else False,
            'complaint': complaint or False,
        })
        request.session['hms_dental_last_request'] = req.id
        return request.redirect('/dental/appointment/thanks')

    @http.route('/dental/appointment/thanks', type='http', auth='public', website=True, sitemap=False)
    def appointment_thanks(self, **kw):
        req = request.env['hms.dental.request'].sudo().browse(request.session.get('hms_dental_last_request') or 0).exists()
        return request.render('hms_dental.dental_appointment_thanks', {'req': req, 'company': request.env.company.sudo()})


class DentalPatientPortal(HmsPatientPortal):
    """Patient login: own dental cases, treatment plans and prescriptions."""

    def _prepare_home_portal_values(self, counters):
        values = super()._prepare_home_portal_values(counters)
        if 'hms_dental_count' in counters:
            patient = self._hms_patient()
            values['hms_dental_count'] = len(patient.dental_case_ids.filtered(lambda c: c.state != 'cancelled')) \
                if patient else 0
        return values

    @http.route(['/my/dental'], type='http', auth='user', website=True)
    def portal_my_dental(self, **kw):
        patient = self._hms_patient()
        if not patient:
            return request.redirect('/my')
        values = self._prepare_portal_layout_values()
        values.update({
            'patient': patient,
            'cases': patient.dental_case_ids.filtered(lambda c: c.state != 'cancelled'),
            'page_name': 'hms_dental',
        })
        return request.render('hms_dental.portal_my_dental', values)

    @http.route(['/my/dental/<int:case_id>'], type='http', auth='user', website=True)
    def portal_dental_case(self, case_id, **kw):
        case = self._hms_owned('hms.dental.case', case_id)
        if case.state == 'cancelled':
            raise MissingError(_('This document does not exist.'))
        values = self._prepare_portal_layout_values()
        values.update({'case': case, 'patient': case.patient_id, 'page_name': 'hms_dental'})
        return request.render('hms_dental.portal_dental_case', values)

    @http.route(['/my/dental/<int:case_id>/pdf/<string:kind>'], type='http', auth='user', website=True)
    def portal_dental_pdf(self, case_id, kind, **kw):
        case = self._hms_owned('hms.dental.case', case_id)
        report = 'hms_dental.action_report_dental_plan' if kind == 'plan' else 'hms_dental.action_report_dental_case'
        return self._hms_pdf(report, case, f"{case.name.replace('/', '-')}-{kind}.pdf")
