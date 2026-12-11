import base64
from datetime import timedelta

from odoo import _, fields, http
from odoo.exceptions import UserError, ValidationError
from odoo.http import request

from odoo.addons.portal.controllers.portal import CustomerPortal

from ..models.meeting import to_local

MAX_UPLOAD = 10 * 1024 * 1024


class SchoolPortal(CustomerPortal):
    """Parent portal: a guardian sees only the students linked to their own contact."""

    def _school_guardians(self):
        partner = request.env.user.partner_id
        return request.env['ism.guardian'].sudo().search([('partner_id', '=', partner.id)])

    def _school_children(self):
        return self._school_guardians().student_ids.filtered(lambda s: s.active)

    def _school_child(self, student_id):
        child = self._school_children().filtered(lambda s: s.id == int(student_id))
        if not child:
            raise request.not_found()
        return child

    def _prepare_home_portal_values(self, counters):
        values = super()._prepare_home_portal_values(counters)
        if 'school_children_count' in counters:
            values['school_children_count'] = len(self._school_children())
        return values

    # ------------------------------------------------------------------
    # Children
    # ------------------------------------------------------------------
    @http.route('/my/children', type='http', auth='user', website=True)
    def portal_my_children(self, **kw):
        children = self._school_children()
        if len(children) == 1:
            return request.redirect('/my/children/%s' % children.id)
        values = self._prepare_portal_layout_values()
        values.update({'children': children, 'page_name': 'school_children'})
        return request.render('ideal_school_management.portal_my_children', values)

    @http.route('/my/children/<int:student_id>', type='http', auth='user', website=True)
    def portal_child(self, student_id, tab='overview', **kw):
        child = self._school_child(student_id)
        today = fields.Date.context_today(child)
        lines = request.env['ism.attendance.line'].sudo().search(
            [('student_id', '=', child.id), ('state', '=', 'done'), ('subject_id', '=', False),
             ('date', '>=', today - timedelta(days=60))], order='date desc')
        submissions = child.submission_ids.filtered(lambda s: s.homework_state in ('assigned', 'closed')).sorted(
            lambda s: s.due_date, reverse=True)[:30]
        results = child.result_ids.filtered(
            lambda r: r.state == 'published' and r.exam_type_id.publish_to_portal).sorted(
            lambda r: r.exam_id.date_start, reverse=True)
        invoices = child.invoice_ids.filtered(lambda m: m.state == 'posted').sorted('invoice_date', reverse=True)
        meetings = request.env['ism.meeting'].sudo().search([('student_id', '=', child.id)], order='start desc', limit=20)
        certificates = child.certificate_ids.filtered(lambda c: c.state in ('requested', 'issued'))
        cert_types = request.env['ism.certificate.type'].sudo().search([('portal_request', '=', True)]).filtered(
            lambda t: t._allowed_for(child))
        values = self._prepare_portal_layout_values()
        values.update({
            'child': child, 'tab': tab, 'page_name': 'school_child',
            'attendance_lines': lines,
            'present_count': len(lines.filtered(lambda l: l.status in ('present', 'late'))),
            'absent_count': len(lines.filtered(lambda l: l.status == 'absent')),
            'submissions': submissions, 'results': results, 'invoices': invoices,
            'fee_due': sum(invoices.mapped('amount_residual')),
            'meetings': meetings, 'certificates': certificates, 'cert_types': cert_types,
            'currency': child.company_id.currency_id,
            'message': kw.get('message'), 'error': kw.get('error'),
            'to_local': lambda dt: to_local(request.env, dt),
        })
        Routine = request.env['ism.routine.line'].sudo()
        routine_lines = child.section_id.sudo()._current_routine() if child.section_id else Routine
        values.update({
            'routine': Routine._grid(routine_lines), 'routine_lines': routine_lines,
            'today_key': Routine._today_key(today),
            'notices': request.env['ism.notice'].sudo()._for_student(child, today),
            'leaves': child.sudo().leave_request_ids.sorted(lambda l: l.date_from, reverse=True)[:20],
            'leave_reasons': request.env['ism.leave.request']._fields['reason'].selection,
            'today': today,
        })
        return request.render('ideal_school_management.portal_child', values)

    # ------------------------------------------------------------------
    # Leave application
    # ------------------------------------------------------------------
    @http.route('/my/children/<int:student_id>/leave', type='http', auth='user', website=True, methods=['POST'])
    def portal_apply_leave(self, student_id, date_from=None, date_to=None, reason='sick', note='', **kw):
        child = self._school_child(student_id)
        url = '/my/children/%s?tab=leave&' % child.id
        Leave = request.env['ism.leave.request'].sudo()
        try:
            start = fields.Date.to_date(date_from)
            end = fields.Date.to_date(date_to or date_from)
        except ValueError:
            start = end = None
        if not start or not end:
            return request.redirect(url + 'error=%s' % _('Choose the leave dates.'))
        if start < fields.Date.context_today(child) - timedelta(days=7):
            return request.redirect(url + 'error=%s' % _('Leave can be applied at most 7 days after the absence. '
                                                         'Please contact the school office.'))
        if reason not in dict(Leave._fields['reason'].selection):
            reason = 'other'
        guardian = self._school_guardians().filtered(lambda g: child in g.student_ids)[:1]
        vals = {'student_id': child.id, 'guardian_id': guardian.id, 'date_from': start, 'date_to': end,
                'reason': reason, 'note': (note or '')[:1000] or False, 'source': 'portal'}
        try:
            # the row is inserted before the constraints run: roll it back when they refuse it
            with request.env.cr.savepoint():
                leave = Leave.create(vals)
        except ValidationError as e:
            return request.redirect(url + 'error=%s' % e.args[0])
        upload = request.httprequest.files.get('document')
        data = upload.read() if upload else b''
        if data and len(data) <= MAX_UPLOAD:
            att = request.env['ir.attachment'].sudo().create({
                'name': upload.filename, 'datas': base64.b64encode(data),
                'res_model': leave._name, 'res_id': leave.id})
            leave.attachment_ids = [(4, att.id)]
        leave.message_post(body=_('Applied from the parent portal by %s.', request.env.user.name))
        return request.redirect(url + 'message=%s' % _('Leave application %s sent to the class teacher.', leave.name))

    @http.route('/my/school/leave/<int:leave_id>/cancel', type='http', auth='user', website=True, methods=['POST'])
    def portal_cancel_leave(self, leave_id, **kw):
        leave = request.env['ism.leave.request'].sudo().browse(leave_id).exists()
        if not leave or leave.student_id not in self._school_children():
            raise request.not_found()
        if leave.state == 'submitted':
            leave.action_cancel()
            leave.message_post(body=_('Cancelled by guardian from the portal.'))
        return request.redirect('/my/children/%s?tab=leave&message=%s' % (leave.student_id.id, _('Leave application cancelled.')))

    # ------------------------------------------------------------------
    # Results
    # ------------------------------------------------------------------
    def _school_result(self, result_id):
        result = request.env['ism.exam.result'].sudo().browse(int(result_id)).exists()
        if not result or result.student_id not in self._school_children() or result.state != 'published' \
                or not result.exam_type_id.publish_to_portal:
            raise request.not_found()
        return result

    @http.route('/my/school/result/<int:result_id>', type='http', auth='user', website=True)
    def portal_result(self, result_id, download=False, **kw):
        result = self._school_result(result_id)
        if download:
            pdf, _fmt = request.env['ir.actions.report'].sudo()._render_qweb_pdf(
                'ideal_school_management.action_report_marksheet', result.ids)
            name = 'Marksheet-%s.pdf' % result.student_code
            return request.make_response(pdf, headers=[
                ('Content-Type', 'application/pdf'), ('Content-Disposition', 'attachment; filename="%s"' % name)])
        values = self._prepare_portal_layout_values()
        values.update({'result': result, 'child': result.student_id, 'page_name': 'school_result',
                       'units': result._gpa_units()})
        return request.render('ideal_school_management.portal_result', values)

    # ------------------------------------------------------------------
    # Homework upload
    # ------------------------------------------------------------------
    @http.route('/my/school/homework/<int:submission_id>/submit', type='http', auth='user', website=True,
                methods=['POST'])
    def portal_homework_submit(self, submission_id, note='', **kw):
        submission = request.env['ism.homework.submission'].sudo().browse(submission_id).exists()
        if not submission or submission.student_id not in self._school_children():
            raise request.not_found()
        child = submission.student_id
        if submission.homework_state != 'assigned' or submission.status == 'checked':
            return request.redirect('/my/children/%s?tab=homework&error=%s' % (child.id, _('Homework is closed.')))
        attachments = request.env['ir.attachment']
        for upload in request.httprequest.files.getlist('files'):
            data = upload.read()
            if not data:
                continue
            if len(data) > MAX_UPLOAD:
                return request.redirect('/my/children/%s?tab=homework&error=%s' % (
                    child.id, _('Each file must be smaller than 10 MB.')))
            attachments |= attachments.sudo().create({
                'name': upload.filename, 'datas': base64.b64encode(data),
                'res_model': 'ism.homework.submission', 'res_id': submission.id,
            })
        if not attachments and not note:
            return request.redirect('/my/children/%s?tab=homework&error=%s' % (
                child.id, _('Attach a file or write a note.')))
        submission.write({'attachment_ids': [(4, a.id) for a in attachments], 'parent_note': note or False})
        submission.action_mark_submitted()
        return request.redirect('/my/children/%s?tab=homework&message=%s' % (child.id, _('Homework submitted.')))

    # ------------------------------------------------------------------
    # Meetings
    # ------------------------------------------------------------------
    def _child_teachers(self, child):
        teachers = child.section_id.teacher_id | child.class_id.class_teacher_id
        teachers |= request.env['ism.teacher'].sudo().search([
            ('state', '=', 'active'), '|', ('class_ids', 'in', child.class_id.id),
            ('subject_ids', 'in', child.class_id.subject_ids.ids)])
        return teachers

    @http.route('/my/children/<int:student_id>/meeting', type='http', auth='user', website=True,
                methods=['GET', 'POST'])
    def portal_book_meeting(self, student_id, slot_id=None, purpose='academic', agenda='', **kw):
        child = self._school_child(student_id)
        Slot = request.env['ism.meeting.slot'].sudo()
        teachers = self._child_teachers(child)
        if request.httprequest.method == 'POST':
            slot = Slot.browse(int(slot_id or 0)).exists()
            if not slot or slot.is_booked or slot.teacher_id not in teachers or slot.start <= fields.Datetime.now():
                return request.redirect('/my/children/%s/meeting?error=%s' % (child.id, _('That slot is no longer available.')))
            guardian = self._school_guardians().filtered(lambda g: child in g.student_ids)[:1]
            purposes = dict(request.env['ism.meeting']._fields['purpose'].selection)
            try:
                with request.env.cr.savepoint():  # a refused (double) booking must not stay saved
                    request.env['ism.meeting'].sudo().create({
                        'student_id': child.id, 'guardian_id': guardian.id, 'teacher_id': slot.teacher_id.id,
                        'slot_id': slot.id, 'requested_by': 'parent',
                        'purpose': purpose if purpose in purposes else 'other', 'agenda': (agenda or '')[:2000],
                    })
            except ValidationError:
                return request.redirect('/my/children/%s/meeting?error=%s' % (child.id, _('That slot is no longer available.')))
            return request.redirect('/my/children/%s?tab=meetings&message=%s' % (
                child.id, _('Meeting requested. The school will confirm it.')))
        slots = Slot.search([('teacher_id', 'in', teachers.ids), ('is_booked', '=', False),
                             ('start', '>', fields.Datetime.now()),
                             ('start', '<', fields.Datetime.now() + timedelta(days=30))], order='start', limit=200)
        values = self._prepare_portal_layout_values()
        values.update({
            'child': child, 'slots': slots, 'page_name': 'school_meeting', 'error': kw.get('error'),
            'purposes': request.env['ism.meeting']._fields['purpose'].selection,
            'to_local': lambda dt: to_local(request.env, dt),
        })
        return request.render('ideal_school_management.portal_book_meeting', values)

    @http.route('/my/school/meeting/<int:meeting_id>/cancel', type='http', auth='user', website=True,
                methods=['POST'])
    def portal_cancel_meeting(self, meeting_id, **kw):
        meeting = request.env['ism.meeting'].sudo().browse(meeting_id).exists()
        if not meeting or meeting.student_id not in self._school_children():
            raise request.not_found()
        if meeting.state in ('requested', 'confirmed') and meeting.start > fields.Datetime.now():
            meeting.write({'cancel_reason': _('Cancelled by guardian')})
            meeting.action_cancel()
        return request.redirect('/my/children/%s?tab=meetings&message=%s' % (meeting.student_id.id, _('Meeting cancelled.')))

    # ------------------------------------------------------------------
    # Certificates
    # ------------------------------------------------------------------
    @http.route('/my/children/<int:student_id>/certificate', type='http', auth='user', website=True,
                methods=['POST'])
    def portal_request_certificate(self, student_id, type_id=None, purpose='', **kw):
        child = self._school_child(student_id)
        cert_type = request.env['ism.certificate.type'].sudo().browse(int(type_id or 0)).exists()
        if not cert_type or not cert_type.portal_request or not cert_type._allowed_for(child):
            return request.redirect('/my/children/%s?tab=certificates&error=%s' % (child.id, _('This certificate cannot be requested.')))
        if request.env['ism.certificate'].sudo().search_count([
                ('student_id', '=', child.id), ('type_id', '=', cert_type.id), ('state', '=', 'requested')]):
            return request.redirect('/my/children/%s?tab=certificates&error=%s' % (child.id, _('You already requested this certificate.')))
        request.env['ism.certificate'].sudo().create({
            'student_id': child.id, 'type_id': cert_type.id, 'purpose': (purpose or '')[:200],
            'requested_by': 'parent', 'state': 'requested',
        })
        return request.redirect('/my/children/%s?tab=certificates&message=%s' % (child.id, _('Certificate requested.')))

    @http.route('/my/school/certificate/<int:certificate_id>/pdf', type='http', auth='user', website=True)
    def portal_certificate_pdf(self, certificate_id, **kw):
        cert = request.env['ism.certificate'].sudo().browse(certificate_id).exists()
        if not cert or cert.student_id not in self._school_children() or cert.state != 'issued':
            raise request.not_found()
        pdf, _fmt = request.env['ir.actions.report'].sudo()._render_qweb_pdf(
            'ideal_school_management.action_report_certificate', cert.ids)
        name = '%s.pdf' % (cert.name or 'certificate').replace('/', '-')
        return request.make_response(pdf, headers=[
            ('Content-Type', 'application/pdf'), ('Content-Disposition', 'attachment; filename="%s"' % name)])
