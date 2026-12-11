from datetime import timedelta

from lxml import etree

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import tagged

from .common import SchoolCommon


@tagged('post_install', '-at_install')
class TestTeacherAccess(SchoolCommon):
    """Day-to-day work done by a user who only has the Teacher group."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.teacher_user = cls.env['res.users'].create({
            'name': 'Teacher User', 'login': 'teacher_user_qa', 'email': 'teacher.qa@example.com',
            'group_ids': [(6, 0, [cls.env.ref('base.group_user').id,
                                  cls.env.ref('ideal_school_management.group_school_teacher').id])],
        })
        cls.teacher.user_id = cls.teacher_user
        cls.exam = cls.env['ism.exam'].create({
            'name': 'Half-Yearly QA', 'exam_type_id': cls.env.ref('ideal_school_management.exam_type_quarterly').id,
            'class_ids': [(6, 0, cls.class_6.ids)], 'date_start': cls.today, 'date_end': cls.today,
        })

    def _as_teacher(self, records):
        return records.with_user(self.teacher_user)

    def _open_marks_entry(self, exam):
        subject = exam.subject_line_ids.subject_id[:1]
        wizard = self.env['ism.marks.entry'].with_user(self.teacher_user).create({
            'exam_id': exam.id, 'class_id': self.class_6.id, 'subject_id': subject.id})
        return wizard.action_open()

    def test_teacher_is_first_to_open_marks_entry(self):
        self.exam.action_schedule()
        self.assertEqual(self.exam.state, 'scheduled')
        action = self._open_marks_entry(self.exam)
        self.assertEqual(self.exam.state, 'marking', 'opening marks entry starts marking, even for a teacher')
        lines = self.env['ism.exam.result.line'].with_user(self.teacher_user).search(action['domain'])
        self.assertEqual(len(lines), 3)
        lines.write({'cq_marks': 45})
        self.assertEqual(set(lines.mapped('cq_marks')), {45})

    def test_marks_entry_creates_sheet_for_late_admission(self):
        self.exam.action_schedule()
        self.exam.action_start_marking()
        late = self.env['ism.student'].create({
            'name': 'Late Admission', 'class_id': self.class_6.id, 'section_id': self.section_6a.id,
            'gender': 'male', 'religion': 'islam', 'guardian_ids': [(6, 0, self.guardians[0].ids)],
            'date_of_birth': self.today.replace(year=self.today.year - 11, month=5, day=1),
        })
        action = self._open_marks_entry(self.exam)
        self.assertEqual(self.env['ism.exam.result.line'].search_count(action['domain']), 4)
        self.assertIn(late, self.exam.result_ids.student_id)

    def test_teacher_prints_admit_cards_before_result_sheets_exist(self):
        self.exam.action_schedule()
        self.exam.result_ids.unlink()
        action = self._as_teacher(self.exam).action_print_admit_cards()
        self.assertEqual(action['type'], 'ir.actions.report')
        self.assertEqual(len(self.exam.result_ids), 3)

    def test_teacher_cannot_manage_exams(self):
        exam = self._as_teacher(self.exam)
        for method in ('action_schedule', 'action_cancel'):
            with self.assertRaises(AccessError):
                getattr(exam, method)()
        with self.assertRaises(AccessError):
            self._as_teacher(self.students[0]).write({'name': 'Changed'})

    def test_exam_form_hides_office_buttons_from_teacher(self):
        arch = self.env['ism.exam'].with_user(self.teacher_user).get_views([(False, 'form')])['views']['form']['arch']
        buttons = set(etree.fromstring(arch).xpath('//header/button/@name'))
        self.assertIn('action_marks_entry', buttons)
        self.assertIn('action_print_admit_cards', buttons)
        for hidden in ('action_load_subjects', 'action_schedule', 'action_cancel', 'action_draft',
                       'action_publish', 'action_unpublish'):
            self.assertNotIn(hidden, buttons)

    def test_teacher_takes_attendance(self):
        self.env['ir.config_parameter'].sudo().set_param('ideal_school_management.absent_alert', 'True')
        sheet = self.env['ism.attendance.sheet'].with_user(self.teacher_user).create(
            {'class_id': self.class_6.id, 'section_id': self.section_6a.id})
        self.assertEqual(len(sheet.line_ids), 3)
        sheet.action_mark_all_present()
        sheet.line_ids[0].status = 'absent'
        sheet.action_done()
        self.assertEqual(sheet.state, 'done')
        self.assertTrue(sheet.alert_sent)

    def test_teacher_homework_and_meetings(self):
        hw = self.env['ism.homework'].with_user(self.teacher_user).create({
            'name': 'Essay', 'class_id': self.class_6.id, 'section_id': self.section_6a.id,
            'subject_id': self.env.ref('ideal_school_management.subject_bangla_1').id, 'teacher_id': self.teacher.id,
            'due_date': self.today + timedelta(days=2),
        })
        hw.action_assign()
        hw.submission_ids[0].action_mark_submitted()
        hw.submission_ids[0].action_mark_checked()
        hw.action_close()
        self.assertEqual(hw.state, 'closed')

        start = fields.Date.today() + timedelta(days=1)
        self.env['ism.meeting.slot.generate'].with_user(self.teacher_user).create({
            'teacher_ids': [(6, 0, self.teacher.ids)], 'date_from': start, 'date_to': start,
            'sat': True, 'sun': True, 'mon': True, 'tue': True, 'wed': True, 'thu': True, 'fri': True,
            'hour_from': 12.0, 'hour_to': 13.0, 'duration': 20,
        }).action_generate()
        slot = self.env['ism.meeting.slot'].search([('teacher_id', '=', self.teacher.id)], order='start', limit=1)
        meeting = self.env['ism.meeting'].with_user(self.teacher_user).create({
            'student_id': self.students[0].id, 'guardian_id': self.guardians[0].id,
            'teacher_id': self.teacher.id, 'slot_id': slot.id,
        })
        meeting.action_confirm()
        meeting.action_done()
        self.assertEqual(meeting.state, 'done')
