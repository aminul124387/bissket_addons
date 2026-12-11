from datetime import timedelta

from odoo import http
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import HttpCase, tagged

from .common import SchoolCommon


def _user(env, login, group):
    return env['res.users'].create({
        'name': login, 'login': login, 'email': '%s@example.com' % login,
        'group_ids': [(6, 0, [env.ref('base.group_user').id, env.ref(group).id])],
    })


@tagged('post_install', '-at_install')
class TestClassRoutine(SchoolCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.year = cls.env['ism.academic.year']._get_current()
        cls.other_teacher = cls.env['ism.teacher'].create({'name': 'Second Teacher', 'mobile': '01711999055'})
        cls.p1 = cls.env.ref('ideal_school_management.period_1')
        cls.p2 = cls.env.ref('ideal_school_management.period_2')
        cls.math = cls.env.ref('ideal_school_management.subject_math')

    def _line(self, section, day, period, teacher, **kw):
        return self.env['ism.routine.line'].create(dict({
            'academic_year_id': self.year.id, 'section_id': section.id, 'day': day, 'period_id': period.id,
            'subject_id': self.math.id, 'teacher_id': teacher.id}, **kw))

    def test_teacher_and_room_clash(self):
        self.assertTrue(self.year, 'the module data provides a current session')
        self._line(self.section_6a, 'sat', self.p1, self.teacher, room='101')
        with self.assertRaises(ValidationError):  # same teacher, other section, same time
            self._line(self.section_9, 'sat', self.p1, self.teacher)
        with self.assertRaises(ValidationError):  # same room
            self._line(self.section_9, 'sat', self.p1, self.other_teacher, room=' 101')
        # a different day or period is fine
        self._line(self.section_9, 'sun', self.p1, self.teacher)
        self._line(self.section_9, 'sat', self.p2, self.teacher)
        self.assertEqual(self.teacher.weekly_class_count, 3)
        self.assertEqual(self.section_6a.routine_count, 1)

    def test_grid_and_print(self):
        self._line(self.section_6a, 'sat', self.p1, self.teacher)
        self._line(self.section_6a, 'mon', self.p2, self.other_teacher)
        grid = self.env['ism.routine.line']._grid(self.section_6a._current_routine())
        self.assertNotIn('fri', [d[0] for d in grid['days']], 'Friday is the weekly holiday')
        self.assertIn(self.env.ref('ideal_school_management.period_tiffin'), grid['periods'])
        self.assertEqual(grid['cells'][('sat', self.p1.id)][0].teacher_id, self.teacher)
        for report, rec in (('action_report_section_routine', self.section_6a),
                            ('action_report_teacher_routine', self.teacher)):
            html, _fmt = self.env['ir.actions.report']._render_qweb_html(
                'ideal_school_management.%s' % report, rec.ids)
            self.assertIn(b'1st Period', html)
            self.assertIn(self.math.name.encode(), html)

    def test_teacher_reads_but_cannot_change_routine(self):
        line = self._line(self.section_6a, 'sat', self.p1, self.teacher)
        teacher_user = _user(self.env, 'routine_teacher', 'ideal_school_management.group_school_teacher')
        self.assertEqual(line.with_user(teacher_user).subject_id, self.math)
        with self.assertRaises(AccessError):
            line.with_user(teacher_user).write({'room': 'X'})


@tagged('post_install', '-at_install')
class TestNoticeBoard(SchoolCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.office = _user(cls.env, 'notice_office', 'ideal_school_management.group_school_office')
        # Guardian 0 has a second child in class 9
        cls.sibling = cls.env['ism.student'].create({
            'name': 'Sibling', 'class_id': cls.class_9.id, 'section_id': cls.section_9.id,
            'guardian_ids': [(6, 0, cls.guardians[0].ids)]})

    def _notice(self, **kw):
        return self.env['ism.notice'].with_user(self.office).create(dict({
            'name': 'Sports Day', 'body': '<p>Sports day on Thursday.</p>'}, **kw))

    def _messages(self, notice):
        return self.env['ism.whatsapp.message'].search([('res_model', '=', 'ism.notice'), ('res_id', '=', notice.id)])

    def test_publish_to_section_sends_whatsapp(self):
        notice = self._notice(audience='classes', section_ids=[(6, 0, self.section_6a.ids)])
        self.assertEqual(notice.student_count, 3)
        notice.action_publish()
        self.assertEqual(notice.state, 'published')
        messages = self._messages(notice)
        self.assertEqual(messages.guardian_id, self.guardians)
        self.assertEqual(set(messages.mapped('purpose')), {'notice'})
        self.assertIn('Sports day on Thursday', messages[0].body)
        self.assertEqual(notice.whatsapp_count, 3)
        # visible to class 6 guardians only
        self.assertIn(notice, self.env['ism.notice']._for_student(self.students[1]))
        self.assertNotIn(notice, self.env['ism.notice']._for_student(self.sibling))

    def test_one_message_per_guardian(self):
        notice = self._notice(audience='guardians')
        notice.action_publish()
        messages = self._messages(notice)
        self.assertEqual(len(messages.filtered(lambda m: m.guardian_id == self.guardians[0])), 1)

    def test_visibility_dates_and_teacher_notices(self):
        future = self._notice(date=self.today + timedelta(days=3), notify_whatsapp=False)
        expired = self._notice(date=self.today - timedelta(days=5), expiry_date=self.today - timedelta(days=1),
                               notify_whatsapp=False)
        staff = self._notice(audience='teachers')
        (future | expired | staff).action_publish()
        self.assertFalse(self._messages(staff), 'teacher notices are not sent to guardians')
        visible = self.env['ism.notice'].search([('is_visible', '=', True), ('id', 'in', (future | expired | staff).ids)])
        self.assertEqual(visible, staff)
        hidden = self.env['ism.notice'].search([('is_visible', '=', False), ('id', 'in', (future | expired | staff).ids)])
        self.assertEqual(hidden, future | expired)
        self.assertFalse(self.env['ism.notice']._for_student(self.students[0]) & (future | expired | staff))
        with self.assertRaises(ValidationError):
            self._notice(audience='classes')
        with self.assertRaises(ValidationError):
            self._notice(date=self.today, expiry_date=self.today - timedelta(days=1))

    def test_teacher_cannot_publish(self):
        teacher_user = _user(self.env, 'notice_teacher', 'ideal_school_management.group_school_teacher')
        with self.assertRaises(AccessError):
            self.env['ism.notice'].with_user(teacher_user).create({'name': 'X', 'body': 'x'})
        draft = self._notice(name='Draft only')
        published = self._notice(name='Out now', notify_whatsapp=False)
        published.action_publish()
        seen = self.env['ism.notice'].with_user(teacher_user).search([('id', 'in', (draft | published).ids)])
        self.assertEqual(seen, published, 'teachers do not see drafts')
        self.assertEqual(self.env['ism.notice'].with_user(self.office).search_count(
            [('id', 'in', (draft | published).ids)]), 2)


@tagged('post_install', '-at_install')
class TestLeaveApplication(SchoolCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.class_teacher_user = _user(cls.env, 'leave_class_teacher', 'ideal_school_management.group_school_teacher')
        cls.teacher.user_id = cls.class_teacher_user
        cls.other_teacher_user = _user(cls.env, 'leave_other_teacher', 'ideal_school_management.group_school_teacher')
        cls.env['ism.teacher'].create({'name': 'Other', 'mobile': '01711999066', 'user_id': cls.other_teacher_user.id})
        cls.student = cls.students[0]

    def _leave(self, start, end=None, **kw):
        return self.env['ism.leave.request'].create(dict({
            'student_id': self.student.id, 'date_from': start, 'date_to': end or start}, **kw))

    def _sheet(self, date):
        return self.env['ism.attendance.sheet'].create({
            'class_id': self.class_6.id, 'section_id': self.section_6a.id, 'date': date})

    def _status(self, sheet, student=None):
        return sheet.line_ids.filtered(lambda l: l.student_id == (student or self.student)).status

    def test_approved_leave_marks_register(self):
        day = self.today - timedelta(days=1)
        sheet = self._sheet(day)
        sheet.line_ids.filtered(lambda l: l.student_id == self.student).status = 'absent'
        leave = self._leave(day, self.today + timedelta(days=1), reason='sick')
        self.assertEqual(leave.days, 3)
        self.assertEqual(leave.class_teacher_id, self.teacher)
        self.assertTrue(leave.name.startswith('LV/'))
        self.assertTrue(leave.activity_ids, 'the class teacher gets a to-do')
        leave.with_user(self.class_teacher_user).action_approve()
        self.assertEqual(leave.state, 'approved')
        self.assertEqual(self._status(sheet), 'leave', 'the absent mark became Leave')
        # a register taken later during the leave starts with Leave
        later = self._sheet(self.today)
        self.assertEqual(self._status(later), 'leave')
        self.assertEqual(self._status(later, self.students[1]), 'present')
        self.assertEqual(self.student.leave_days, 3)
        msgs = self.env['ism.whatsapp.message'].search([('res_model', '=', leave._name), ('res_id', '=', leave.id)])
        self.assertEqual(msgs.purpose, 'leave')
        self.assertIn('approved', msgs.body)
        # cancelling an approved leave puts the absences back
        leave.action_cancel()
        self.assertEqual(self._status(sheet), 'absent')

    def test_only_class_teacher_or_office_decides(self):
        leave = self._leave(self.today)
        with self.assertRaises(UserError):
            leave.with_user(self.other_teacher_user).action_approve()
        with self.assertRaises(UserError):  # a remark is needed to reject
            leave.with_user(self.class_teacher_user).action_reject()
        leave.decision_note = 'Exam day, please attend'
        leave.with_user(self.class_teacher_user).action_reject()
        self.assertEqual(leave.state, 'rejected')
        leave.action_reset()
        office = _user(self.env, 'leave_office', 'ideal_school_management.group_school_office')
        leave.with_user(office).action_approve()
        self.assertEqual(leave.state, 'approved')

    def test_overlap_and_limits(self):
        self._leave(self.today, self.today + timedelta(days=2))
        with self.assertRaises(ValidationError):
            self._leave(self.today + timedelta(days=1))
        with self.assertRaises(ValidationError):
            self._leave(self.today + timedelta(days=5), self.today + timedelta(days=4))
        # a teacher can record a written application
        leave = self.env['ism.leave.request'].with_user(self.class_teacher_user).create({
            'student_id': self.students[1].id, 'date_from': self.today, 'date_to': self.today})
        self.assertEqual(leave.state, 'submitted')


@tagged('post_install', '-at_install')
class TestNewFeaturesPortal(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.class_6 = env.ref('ideal_school_management.class_6')
        cls.section = env['ism.section'].create({'name': 'NP', 'class_id': cls.class_6.id})
        cls.guardian = env['ism.guardian'].create({'name': 'Leave Parent', 'mobile': '01722000091',
                                                   'email': 'leave.parent@example.com'})
        cls.child = env['ism.student'].create({'name': 'Leave Child', 'class_id': cls.class_6.id,
                                               'section_id': cls.section.id, 'guardian_ids': [(6, 0, cls.guardian.ids)]})
        cls.other = env['ism.student'].create({'name': 'Not Mine', 'class_id': cls.class_6.id})
        cls.guardian.action_grant_portal()
        cls.guardian.user_id.password = 'parent-pass-456'
        env['ism.routine.line'].create({
            'section_id': cls.section.id, 'day': 'sun', 'period_id': env.ref('ideal_school_management.period_3').id,
            'subject_id': env.ref('ideal_school_management.subject_math').id})
        cls.notice = env['ism.notice'].create({'name': 'Winter Vacation', 'body': '<p>School closed 25-31 Dec.</p>',
                                               'audience': 'classes', 'class_ids': [(6, 0, cls.class_6.ids)],
                                               'notify_whatsapp': False})
        cls.notice.action_publish()

    def test_portal_routine_notice_leave(self):
        self.authenticate(self.guardian.user_id.login, 'parent-pass-456')
        res = self.url_open('/my/children/%s?tab=routine' % self.child.id)
        self.assertEqual(res.status_code, 200)
        self.assertIn('3rd Period', res.text)
        res = self.url_open('/my/children/%s?tab=notices' % self.child.id)
        self.assertIn('Winter Vacation', res.text)
        self.assertIn('School closed', res.text)
        today = self.env['ism.leave.request']._fields['date_from'].default(self.env['ism.leave.request'])
        res = self.url_open('/my/children/%s/leave' % self.child.id, data={
            'date_from': str(today), 'date_to': str(today + timedelta(days=1)), 'reason': 'sick',
            'note': 'Fever', 'csrf_token': http.Request.csrf_token(self)})
        self.assertEqual(res.status_code, 200)
        leave = self.env['ism.leave.request'].search([('student_id', '=', self.child.id)])
        self.assertEqual((leave.source, leave.days, leave.guardian_id, leave.note), ('portal', 2, self.guardian, 'Fever'))
        self.assertIn(leave.name, res.text)
        # the same days again are refused with a message, not an error page
        res = self.url_open('/my/children/%s/leave' % self.child.id, data={
            'date_from': str(today), 'date_to': str(today), 'csrf_token': http.Request.csrf_token(self)})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.env['ism.leave.request'].search_count([('student_id', '=', self.child.id)]), 1)
        self.url_open('/my/school/leave/%s/cancel' % leave.id, data={'csrf_token': http.Request.csrf_token(self)})
        self.assertEqual(leave.state, 'cancelled')
        # another family's child
        res = self.url_open('/my/children/%s/leave' % self.other.id, data={
            'date_from': str(today), 'csrf_token': http.Request.csrf_token(self)})
        self.assertEqual(res.status_code, 404)


@tagged('post_install', '-at_install')
class TestMobileViews(SchoolCommon):
    """Phones open the first kanban view of an action (mobile_view_mode): every daily screen must have one."""

    ACTIONS = ['action_ism_attendance_sheet', 'action_ism_teacher_attendance', 'action_ism_leave_request',
               'action_ism_routine_line', 'action_ism_homework', 'action_ism_homework_submission',
               'action_ism_meeting', 'action_ism_meeting_slot', 'action_ism_exam', 'action_ism_exam_result',
               'action_ism_guardian', 'action_ism_certificate', 'action_ism_whatsapp_message', 'action_ism_notice',
               'action_ism_fee_invoice', 'action_ism_fee_due']

    def test_every_daily_screen_has_a_card_view(self):
        teacher_user = _user(self.env, 'mobile_teacher', 'ideal_school_management.group_school_office')
        for xmlid in self.ACTIONS:
            action = self.env.ref('ideal_school_management.%s' % xmlid)
            self.assertIn('kanban', action.view_mode.split(','), xmlid)
            self.assertEqual(action.mobile_view_mode, 'kanban', xmlid)
            self.assertNotEqual(action.view_mode.split(',')[0], 'kanban', '%s: desktop keeps its list' % xmlid)
            kanban_id = action.view_ids.filtered(lambda v: v.view_mode == 'kanban').view_id.id
            views = self.env[action.res_model].with_user(teacher_user).get_views([(kanban_id or False, 'kanban')])
            self.assertIn('<kanban', views['views']['kanban']['arch'], xmlid)

    def test_sheets_carry_phone_layout_classes(self):
        sheet = self.env.ref('ideal_school_management.view_ism_attendance_sheet_form')
        self.assertIn('o_ism_rollcall', sheet.arch)
        for ref in ('view_ism_marks_entry_list', 'view_ism_marks_entry_parts_list'):
            self.assertIn('o_ism_marks_sheet', self.env.ref('ideal_school_management.%s' % ref).arch)
