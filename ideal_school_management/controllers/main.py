import base64

from odoo import _, fields, http
from odoo.exceptions import ValidationError
from odoo.http import request

from ..models.school_config import GENDERS, GROUPS, RELIGIONS, SHIFTS, VERSIONS, normalize_bd_mobile

MAX_PHOTO = 2 * 1024 * 1024


class SchoolPublic(http.Controller):

    def _online_admission_enabled(self):
        return bool(request.env['ir.config_parameter'].sudo().get_param('ideal_school_management.online_admission'))

    # ------------------------------------------------------------------
    # Online admission
    # ------------------------------------------------------------------
    def _admission_values(self, form=None, errors=None):
        env = request.env
        return {
            'classes': env['ism.class'].sudo().search([]),
            'genders': GENDERS, 'religions': RELIGIONS, 'groups': GROUPS, 'shifts': SHIFTS, 'versions': VERSIONS,
            'relations': env['ism.guardian']._fields['relation'].selection,
            'year': env['ism.academic.year'].sudo()._get_current(),
            'company': env.company.sudo(),
            'form': form or {}, 'errors': errors or {},
        }

    @http.route('/school/admission', type='http', auth='public', website=True, methods=['GET', 'POST'],
                sitemap=True)
    def admission(self, **post):
        if not self._online_admission_enabled():
            return request.render('ideal_school_management.public_message', {
                'title': _('Online admission is closed'),
                'message': _('Please contact the school office for admission.'), 'company': request.env.company.sudo()})
        if request.httprequest.method == 'GET':
            return request.render('ideal_school_management.public_admission_form', self._admission_values())

        errors = {}
        required = {'student_name': _('Student name'), 'class_id': _('Class'), 'guardian_name': _('Guardian name'),
                    'guardian_mobile': _('Guardian mobile'), 'date_of_birth': _('Date of birth')}
        for key, label in required.items():
            if not (post.get(key) or '').strip():
                errors[key] = _('%s is required.', label)
        if post.get('guardian_mobile') and not normalize_bd_mobile(post['guardian_mobile']):
            errors['guardian_mobile'] = _('Enter a valid Bangladeshi mobile number, e.g. 01712345678.')
        klass = request.env['ism.class'].sudo().browse(int(post.get('class_id') or 0)).exists()
        if post.get('class_id') and not klass:
            errors['class_id'] = _('Choose a class.')
        birth = (post.get('birth_reg_no') or '').strip()
        if birth and (not birth.isdigit() or len(birth) != 17):
            errors['birth_reg_no'] = _('Birth registration number has 17 digits.')
        photo = request.httprequest.files.get('photo')
        photo_data = photo.read() if photo else b''
        if len(photo_data) > MAX_PHOTO:
            errors['photo'] = _('The photo must be smaller than 2 MB.')
        if errors:
            return request.render('ideal_school_management.public_admission_form', self._admission_values(post, errors))

        def pick(value, options, default=False):
            return value if value in dict(options) else default

        vals = {
            'source': 'online',
            'student_name': post['student_name'].strip()[:128],
            'name_bn': (post.get('name_bn') or '').strip()[:128] or False,
            'gender': pick(post.get('gender'), GENDERS, 'male'),
            'religion': pick(post.get('religion'), RELIGIONS, 'islam'),
            'date_of_birth': fields.Date.to_date(post['date_of_birth']),
            'birth_reg_no': birth or False,
            'previous_school': (post.get('previous_school') or '')[:128] or False,
            'previous_class': (post.get('previous_class') or '')[:64] or False,
            'previous_result': (post.get('previous_result') or '')[:64] or False,
            'father_name': (post.get('father_name') or '')[:128] or False,
            'mother_name': (post.get('mother_name') or '')[:128] or False,
            'guardian_name': post['guardian_name'].strip()[:128],
            'guardian_relation': pick(post.get('guardian_relation'),
                                      request.env['ism.guardian']._fields['relation'].selection, 'father'),
            'guardian_mobile': post['guardian_mobile'].strip(),
            'guardian_email': (post.get('guardian_email') or '').strip()[:128] or False,
            'guardian_occupation': (post.get('guardian_occupation') or '')[:64] or False,
            'present_address': (post.get('present_address') or '')[:200] or False,
            'upazila': (post.get('upazila') or '')[:64] or False,
            'district': (post.get('district') or '')[:64] or False,
            'class_id': klass.id,
            'group': pick(post.get('group'), GROUPS) if klass.has_groups else False,
            'shift': pick(post.get('shift'), SHIFTS, 'morning'),
            'version': pick(post.get('version'), VERSIONS, 'bangla'),
        }
        if photo_data:
            vals['image_1920'] = base64.b64encode(photo_data)
        try:
            with request.env.cr.savepoint():  # a refused application must not stay saved
                application = request.env['ism.admission'].sudo().create(vals)
        except ValidationError as e:
            return request.render('ideal_school_management.public_admission_form',
                                  self._admission_values(post, {'form': str(e)}))
        application.action_submit()
        application.message_post(body=_('Application received from the online admission form.'))
        return request.render('ideal_school_management.public_admission_done',
                              {'application': application, 'company': request.env.company.sudo()})

    # ------------------------------------------------------------------
    # Public result search (student ID + date of birth)
    # ------------------------------------------------------------------
    @http.route('/school/result', type='http', auth='public', website=True, methods=['GET', 'POST'])
    def result_search(self, student_code='', date_of_birth='', **kw):
        values = {'company': request.env.company.sudo(), 'student_code': student_code,
                  'date_of_birth': date_of_birth, 'results': None, 'error': False}
        if request.httprequest.method == 'POST':
            student = request.env['ism.student'].sudo().search([('student_code', '=', (student_code or '').strip())],
                                                                limit=1)
            try:
                dob = fields.Date.to_date(date_of_birth) if date_of_birth else False
            except ValueError:
                dob = False
            if not student or not dob or student.date_of_birth != dob:
                values['error'] = _('No student matches this ID and date of birth.')
            else:
                values['student'] = student
                values['results'] = student.result_ids.filtered(
                    lambda r: r.state == 'published' and r.exam_type_id.publish_to_portal).sorted(
                    lambda r: r.exam_id.date_start, reverse=True)
        return request.render('ideal_school_management.public_result_search', values)

    # ------------------------------------------------------------------
    # Certificate verification (QR code)
    # ------------------------------------------------------------------
    @http.route('/school/certificate/verify/<string:code>', type='http', auth='public', website=True)
    def verify_certificate(self, code, **kw):
        cert = request.env['ism.certificate'].sudo().search(
            [('verification_code', '=', (code or '').upper()[:32]), ('state', 'in', ('issued', 'cancel'))], limit=1)
        return request.render('ideal_school_management.public_certificate_verify',
                              {'cert': cert, 'code': code, 'company': request.env.company.sudo()})
