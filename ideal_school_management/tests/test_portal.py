from datetime import timedelta

from odoo import fields, http
from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install')
class TestSchoolPortal(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.class_6 = env.ref('ideal_school_management.class_6')
        cls.teacher = env['ism.teacher'].create({'name': 'Portal Teacher', 'mobile': '01711999002'})
        cls.section = env['ism.section'].create({'name': 'PA', 'class_id': cls.class_6.id, 'teacher_id': cls.teacher.id})
        cls.guardian = env['ism.guardian'].create({'name': 'Portal Parent', 'mobile': '01722000001',
                                                   'email': 'portal.parent@example.com'})
        cls.other_guardian = env['ism.guardian'].create({'name': 'Other Parent', 'mobile': '01722000002'})
        cls.child = env['ism.student'].create({
            'name': 'Portal Child', 'class_id': cls.class_6.id, 'section_id': cls.section.id, 'religion': 'islam',
            'date_of_birth': '2015-05-10', 'guardian_ids': [(6, 0, cls.guardian.ids)]})
        cls.other_child = env['ism.student'].create({
            'name': 'Other Child', 'class_id': cls.class_6.id, 'section_id': cls.section.id,
            'guardian_ids': [(6, 0, cls.other_guardian.ids)]})
        cls.guardian.action_grant_portal()
        cls.guardian.user_id.password = 'parent-pass-123'
        cls.slot = env['ism.meeting.slot'].create({
            'teacher_id': cls.teacher.id, 'start': fields.Datetime.now() + timedelta(days=2),
            'stop': fields.Datetime.now() + timedelta(days=2, minutes=20)})
        cls.hw = env['ism.homework'].create({
            'name': 'Portal Homework', 'class_id': cls.class_6.id, 'section_id': cls.section.id,
            'subject_id': env.ref('ideal_school_management.subject_math').id, 'teacher_id': cls.teacher.id,
            'due_date': fields.Date.today() + timedelta(days=3), 'submission_mode': 'portal', 'notify_guardians': False})
        cls.hw.action_assign()

    def test_parent_sees_only_own_child(self):
        self.authenticate(self.guardian.user_id.login, 'parent-pass-123')
        res = self.url_open('/my/children')  # one child: redirected to the profile
        self.assertEqual(res.status_code, 200)
        self.assertIn('Portal Child', res.text)
        for tab in ('overview', 'results', 'attendance', 'homework', 'fees', 'meetings', 'certificates'):
            res = self.url_open('/my/children/%s?tab=%s' % (self.child.id, tab))
            self.assertEqual(res.status_code, 200, tab)
        self.assertEqual(self.url_open('/my/children/%s' % self.other_child.id).status_code, 404)
        self.assertIn('My Children', self.url_open('/my/home').text)

    def test_parent_books_meeting_submits_homework_and_requests_certificate(self):
        self.authenticate(self.guardian.user_id.login, 'parent-pass-123')
        page = self.url_open('/my/children/%s/meeting' % self.child.id)
        self.assertIn('Portal Teacher', page.text)
        res = self.url_open('/my/children/%s/meeting' % self.child.id, data={
            'slot_id': self.slot.id, 'purpose': 'academic', 'agenda': 'Maths progress',
            'csrf_token': http.Request.csrf_token(self)})
        self.assertEqual(res.status_code, 200)
        meeting = self.env['ism.meeting'].search([('student_id', '=', self.child.id)])
        self.assertEqual(meeting.requested_by, 'parent')
        self.assertEqual(meeting.guardian_id, self.guardian)
        self.assertTrue(self.slot.is_booked)

        sub = self.hw.submission_ids.filtered(lambda s: s.student_id == self.child)
        res = self.opener.post(self.base_url() + '/my/school/homework/%s/submit' % sub.id,
                               data={'note': 'Done', 'csrf_token': http.Request.csrf_token(self)},
                               files={'files': ('work.txt', b'my homework', 'text/plain')})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(sub.status, 'submitted')
        self.assertEqual(sub.attachment_ids.name, 'work.txt')

        study = self.env.ref('ideal_school_management.cert_type_study')
        self.url_open('/my/children/%s/certificate' % self.child.id,
                      data={'type_id': study.id, 'purpose': 'Visa', 'csrf_token': http.Request.csrf_token(self)})
        cert = self.env['ism.certificate'].search([('student_id', '=', self.child.id)])
        self.assertEqual(cert.state, 'requested')

        other_sub = self.hw.submission_ids.filtered(lambda s: s.student_id == self.other_child)
        res = self.url_open('/my/school/homework/%s/submit' % other_sub.id,
                            data={'note': 'x', 'csrf_token': http.Request.csrf_token(self)})
        self.assertEqual(res.status_code, 404)

    def test_public_admission_and_certificate_verification(self):
        self.authenticate(None, None)
        self.env['ir.config_parameter'].sudo().set_param('ideal_school_management.online_admission', 'True')
        self.assertIn('Online Admission Application', self.url_open('/school/admission').text)
        res = self.url_open('/school/admission', data={
            'student_name': 'Web Applicant', 'class_id': self.class_6.id, 'guardian_name': 'Web Father',
            'guardian_mobile': '01733000003', 'date_of_birth': '2015-01-01', 'gender': 'male', 'religion': 'islam',
            'shift': 'morning', 'version': 'bangla', 'guardian_relation': 'father', 'csrf_token': http.Request.csrf_token(self)})
        self.assertIn('Application received', res.text)
        adm = self.env['ism.admission'].search([('student_name', '=', 'Web Applicant')])
        self.assertEqual((adm.source, adm.state), ('online', 'submitted'))
        bad = self.url_open('/school/admission', data={
            'student_name': 'Bad', 'class_id': self.class_6.id, 'guardian_name': 'X', 'guardian_mobile': '123',
            'date_of_birth': '2015-01-01', 'csrf_token': http.Request.csrf_token(self)})
        self.assertIn('valid Bangladeshi mobile', bad.text)

        cert = self.env['ism.certificate'].create({
            'type_id': self.env.ref('ideal_school_management.cert_type_character').id, 'student_id': self.child.id})
        cert.action_issue()
        self.assertIn('Genuine certificate', self.url_open('/school/certificate/verify/%s' % cert.verification_code).text)
        self.assertIn('Not found', self.url_open('/school/certificate/verify/NOPE').text)

    def test_public_result_search(self):
        self.authenticate(None, None)
        res = self.url_open('/school/result', data={'student_code': self.child.student_code, 'date_of_birth': '2015-05-10',
                                                    'csrf_token': http.Request.csrf_token(self)})
        self.assertIn('Portal Child', res.text)
        res = self.url_open('/school/result', data={'student_code': self.child.student_code, 'date_of_birth': '2015-05-11',
                                                    'csrf_token': http.Request.csrf_token(self)})
        self.assertIn('No student matches', res.text)
