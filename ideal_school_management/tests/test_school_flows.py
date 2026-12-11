from datetime import datetime, timedelta

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import SchoolCommon


@tagged('post_install', '-at_install')
class TestSchoolFlows(SchoolCommon):

    def _pay(self, move):
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=move.ids).create({})._create_payments()

    # ------------------------------------------------------------------
    # Students & guardians
    # ------------------------------------------------------------------
    def test_student_numbers_roll_and_partner(self):
        s0, s1, s2 = self.students
        self.assertEqual(len(set(self.students.mapped('student_code'))), 3)
        self.assertTrue(s0.student_code.startswith(str(self.today.year)))
        self.assertEqual(sorted(self.students.mapped('roll_no')), [1, 2, 3])
        self.assertEqual(s0.primary_guardian_id, self.guardians[0])
        self.assertEqual(s0.partner_id, self.guardians[0].partner_id)
        self.assertEqual(s0.shift, 'morning')

    def test_bd_mobile_and_birth_registration_validation(self):
        guardian = self.env['ism.guardian'].create({'name': 'Mobile Test', 'mobile': '+880 1812-345678'})
        self.assertEqual(guardian.mobile, '01812345678')
        self.assertEqual(guardian._whatsapp_number(), '8801812345678')
        with self.assertRaises(ValidationError):
            self.env['ism.guardian'].create({'name': 'Bad', 'mobile': '12345'})
        with self.assertRaises(ValidationError):
            self.students[0].birth_reg_no = '1234'
        self.students[0].birth_reg_no = '20141234567890123'

    def test_guardian_portal_access(self):
        guardian = self.guardians[0]
        guardian.action_grant_portal()
        self.assertTrue(guardian.portal_access)
        self.assertTrue(guardian.user_id._is_portal())
        guardian.action_revoke_portal()
        self.assertFalse(guardian.portal_access)

    # ------------------------------------------------------------------
    # Admission
    # ------------------------------------------------------------------
    def test_admission_process(self):
        adm = self.env['ism.admission'].create({
            'student_name': 'New Applicant', 'guardian_name': 'Applicant Father', 'guardian_mobile': '01900000001',
            'guardian_email': 'applicant@example.com', 'class_id': self.class_6.id, 'section_id': self.section_6a.id,
            'test_date': fields.Datetime.now() + timedelta(days=3), 'test_marks': 72, 'require_payment': True,
        })
        admission_fee = self.env.ref('ideal_school_management.fee_type_admission')
        self.assertEqual(adm.fee_type_id, admission_fee)
        self.assertEqual(adm.fee_amount, admission_fee.amount)
        adm.action_submit()
        adm.action_schedule_test()
        self.assertEqual(adm.state, 'test')
        adm.action_compute_merit()
        self.assertEqual(adm.merit_position, 1)
        adm.action_select()
        self.assertEqual(adm.invoice_id.state, 'posted')
        self.assertEqual(adm.invoice_id.ism_fee_category, 'admission')
        with self.assertRaises(UserError):
            adm.action_enroll()  # admission fee not paid
        self._pay(adm.invoice_id)
        adm.action_enroll()
        student = adm.student_id
        self.assertEqual(adm.state, 'enrolled')
        self.assertEqual(student.class_id, self.class_6)
        self.assertEqual(student.section_id, self.section_6a)
        self.assertEqual(student.primary_guardian_id.mobile, '01900000001')
        self.assertEqual(adm.invoice_id.ism_student_id, student)
        notices = self.env['ism.whatsapp.message'].search([('res_model', '=', 'ism.admission'), ('res_id', '=', adm.id)])
        self.assertEqual(len(notices), 3, 'test call, selection and welcome messages')

    def test_admission_reuses_guardian_by_mobile(self):
        adm = self.env['ism.admission'].create({
            'student_name': 'Sibling', 'guardian_name': 'Guardian 0', 'guardian_mobile': self.guardians[0].mobile,
            'class_id': self.class_6.id,
        })
        adm.action_submit()
        adm.action_select()
        adm.action_enroll()
        self.assertEqual(adm.guardian_id, self.guardians[0])
        self.assertEqual(len(self.guardians[0].student_ids), 2)

    # ------------------------------------------------------------------
    # Fees
    # ------------------------------------------------------------------
    def test_monthly_fee_generation(self):
        monthly = self.env.ref('ideal_school_management.fee_type_monthly')
        self.env['ism.fee.type.line'].create({'fee_type_id': monthly.id, 'class_id': self.class_6.id, 'amount': 1500})
        self.students[1].scholarship_percent = 50
        wizard = self.env['ism.fee.generate'].create({
            'category': 'monthly', 'class_ids': [(6, 0, self.class_6.ids)],
            'section_ids': [(6, 0, self.section_6a.ids)], 'fee_month': self.today,
        })
        self.assertEqual(wizard.fee_type_ids, monthly)
        wizard.action_generate()
        moves = self.env['account.move'].search([('ism_student_id', 'in', self.students.ids)])
        self.assertEqual(len(moves), 3)
        self.assertEqual(moves.mapped('state'), ['posted'] * 3)
        self.assertEqual(moves.filtered(lambda m: m.ism_student_id == self.students[0]).amount_total, 1500)
        self.assertEqual(moves.filtered(lambda m: m.ism_student_id == self.students[1]).amount_total, 750)
        self.assertEqual(moves[0].ism_fee_month, self.today.replace(day=1))
        self.assertEqual(self.students[0].fee_due, 1500)
        self.assertIn(self.students[0], self.env['ism.student'].search([('fee_due', '>', 0)]))
        # A second run for the same month bills nobody twice.
        with self.assertRaises(UserError):
            self.env['ism.fee.generate'].create({
                'category': 'monthly', 'class_ids': [(6, 0, self.class_6.ids)],
                'section_ids': [(6, 0, self.section_6a.ids)], 'fee_month': self.today,
            }).action_generate()
        move = moves.filtered(lambda m: m.ism_student_id == self.students[0])
        self._pay(move)
        self.assertEqual(self.students[0].fee_due, 0)
        self.assertNotIn(self.students[0], self.env['ism.student'].search([('fee_due', '>', 0)]))
        self.assertTrue(move.action_print_money_receipt())

    def test_exam_fee(self):
        exam = self.env['ism.exam'].create({
            'name': 'Fee Exam', 'exam_type_id': self.env.ref('ideal_school_management.exam_type_monthly').id,
            'month': '1', 'class_ids': [(6, 0, self.class_6.ids)], 'date_start': self.today, 'date_end': self.today,
        })
        self.assertEqual(exam.fee_type_id, self.env.ref('ideal_school_management.fee_type_exam'))
        exam.action_generate_exam_fees()
        moves = self.env['account.move'].search([('ism_exam_id', '=', exam.id)])
        self.assertEqual(len(moves), 3)
        self.assertEqual(set(moves.mapped('ism_fee_category')), {'exam'})

    # ------------------------------------------------------------------
    # Attendance
    # ------------------------------------------------------------------
    def test_attendance_register_and_absent_alert(self):
        self.env['ir.config_parameter'].sudo().set_param('ideal_school_management.absent_alert', 'True')
        sheet = self.env['ism.attendance.sheet'].create({'class_id': self.class_6.id, 'section_id': self.section_6a.id})
        self.assertEqual(len(sheet.line_ids), 3, 'students are loaded on create')
        sheet.line_ids.filtered(lambda l: l.student_id == self.students[2]).status = 'absent'
        sheet.line_ids.filtered(lambda l: l.student_id == self.students[1]).status = 'late'
        action = sheet.action_done()
        self.assertEqual(sheet.state, 'done')
        self.assertEqual(sheet.attendance_rate, 66.7)
        self.assertTrue(sheet.alert_sent)
        message = self.env['ism.whatsapp.message'].search([('purpose', '=', 'attendance')])
        self.assertEqual(message.student_id, self.students[2])
        self.assertEqual(message.number_international, '8801713000002')
        self.assertIn('wa.me/8801713000002', message.wa_link)
        self.assertEqual(action['res_model'], 'ism.whatsapp.message')
        self.assertTrue(self.env['mail.mail'].search([('email_to', 'ilike', 'guardian2@example.com')])
                        or self.env['mail.message'].search([('model', '=', 'ism.attendance.line')]))
        with self.assertRaises(ValidationError):
            self.env['ism.attendance.sheet'].create({'class_id': self.class_6.id, 'section_id': self.section_6a.id})
        self.assertEqual(self.students[2].absent_days, 1)

    def test_teacher_attendance(self):
        sheet = self.env['ism.teacher.attendance'].create({'date': self.today})
        self.assertIn(self.teacher, sheet.line_ids.teacher_id)
        sheet.line_ids.filtered(lambda l: l.teacher_id == self.teacher).write(
            {'check_in': 8.0, 'check_out': 14.5})
        sheet.action_done()
        self.assertEqual(sheet.line_ids.filtered(lambda l: l.teacher_id == self.teacher).worked_hours, 6.5)

    # ------------------------------------------------------------------
    # Exams & results
    # ------------------------------------------------------------------
    def _published_exam(self):
        exam = self.env['ism.exam'].create({
            'name': 'Monthly Test', 'exam_type_id': self.env.ref('ideal_school_management.exam_type_monthly').id,
            'month': '2', 'class_ids': [(6, 0, self.class_6.ids)], 'date_start': self.today, 'date_end': self.today,
        })
        exam.action_schedule()
        exam.action_start_marking()
        for i, result in enumerate(exam.result_ids.sorted('roll_no')):
            for line in result.line_ids:
                if line.has_parts:
                    line.write({'cq_marks': line.cq_full * (0.9 - i * 0.2), 'mcq_marks': line.mcq_full * (0.9 - i * 0.2),
                                'practical_marks': line.practical_full * 0.8})
                else:
                    line.marks = line.full_marks * (0.9 - i * 0.2)
        exam.action_publish()
        return exam

    def test_exam_lifecycle_positions_and_marks_entry(self):
        exam = self.env['ism.exam'].create({
            'name': 'Quarterly', 'exam_type_id': self.env.ref('ideal_school_management.exam_type_quarterly').id,
            'class_ids': [(6, 0, self.class_6.ids)], 'date_start': self.today, 'date_end': self.today,
        })
        self.assertEqual(exam.category, 'quarterly')
        exam.action_schedule()
        self.assertEqual(len(exam.result_ids), 3)
        self.assertTrue(exam.missing_marks_count > 0)
        subject = exam.subject_line_ids.subject_id[:1]
        wizard = self.env['ism.marks.entry'].create({'exam_id': exam.id, 'class_id': self.class_6.id,
                                                     'subject_id': subject.id})
        action = wizard.action_open()
        self.assertEqual(exam.state, 'marking')
        self.assertEqual(self.env['ism.exam.result.line'].search_count(action['domain']), 3)
        exam = self._published_exam()
        best = exam.result_ids.filtered(lambda r: r.position == 1)
        self.assertEqual(best.student_id, self.students.sorted('roll_no')[0])
        self.assertEqual(exam.pass_count + exam.fail_count, 3)
        self.assertGreater(best.gpa, 4.9)

    def test_send_results_by_email_and_whatsapp(self):
        exam = self._published_exam()
        wizard = self.env['ism.result.send'].create({'result_ids': [(6, 0, exam.result_ids.ids)]})
        self.assertEqual(wizard.whatsapp_mode, 'link')
        action = wizard.action_send()
        self.assertEqual(action['res_model'], 'ism.whatsapp.message')
        messages = self.env['ism.whatsapp.message'].search([('purpose', '=', 'result')])
        self.assertEqual(len(messages), 3)
        self.assertIn('GPA', messages[0].body)
        self.assertTrue(all(exam.result_ids.mapped('email_sent')))
        self.assertTrue(all(exam.result_ids.mapped('whatsapp_sent')))
        mail = self.env['mail.mail'].search([('model', '=', 'ism.exam.result')], limit=1)
        self.assertTrue(mail, 'result e-mail queued')
        self.assertTrue(mail.attachment_ids.filtered(lambda a: a.name.startswith('Marksheet')), 'mark sheet attached')
        # Already-sent results are skipped.
        with self.assertRaises(UserError):
            self.env['ism.result.send'].create({'result_ids': [(6, 0, exam.result_ids.ids)]}).action_send()

    def test_unpublished_results_cannot_be_sent(self):
        exam = self.env['ism.exam'].create({
            'name': 'Draft', 'exam_type_id': self.env.ref('ideal_school_management.exam_type_monthly').id,
            'month': '3', 'class_ids': [(6, 0, self.class_6.ids)], 'date_start': self.today, 'date_end': self.today,
        })
        exam.action_schedule()
        with self.assertRaises(UserError):
            exam.result_ids._send()

    # ------------------------------------------------------------------
    # Homework
    # ------------------------------------------------------------------
    def test_homework_process(self):
        hw = self.env['ism.homework'].create({
            'name': 'Essay', 'class_id': self.class_6.id, 'section_id': self.section_6a.id,
            'subject_id': self.env.ref('ideal_school_management.subject_bangla_1').id, 'teacher_id': self.teacher.id,
            'due_date': self.today + timedelta(days=2), 'submission_mode': 'portal',
        })
        hw.action_assign()
        self.assertEqual(hw.state, 'assigned')
        self.assertEqual(hw.total_count, 3)
        self.assertEqual(len(self.env['ism.whatsapp.message'].search([('purpose', '=', 'homework')])), 3)
        sub = hw.submission_ids[0]
        sub.action_mark_submitted()
        self.assertEqual(sub.status, 'submitted')
        sub.write({'marks': 8, 'teacher_remark': 'Good'})
        sub.action_mark_checked()
        self.assertEqual(hw.submitted_count, 1)
        self.assertEqual(hw.submission_rate, 33.3)
        hw.action_close()
        self.assertEqual(hw.state, 'closed')
        self.assertEqual(hw.submission_ids.filtered(lambda s: s.status == 'missing'), hw.submission_ids[1:])

    # ------------------------------------------------------------------
    # Meetings
    # ------------------------------------------------------------------
    def test_meeting_slots_booking_and_confirmation(self):
        start = fields.Date.today() + timedelta(days=1)
        wizard = self.env['ism.meeting.slot.generate'].create({
            'teacher_ids': [(6, 0, self.teacher.ids)], 'date_from': start, 'date_to': start,
            'sat': True, 'sun': True, 'mon': True, 'tue': True, 'wed': True, 'thu': True, 'fri': True,
            'hour_from': 12.0, 'hour_to': 13.0, 'duration': 20,
        })
        wizard.action_generate()
        slots = self.env['ism.meeting.slot'].search([('teacher_id', '=', self.teacher.id)], order='start')
        self.assertEqual(len(slots), 3)
        # 12:00 Dhaka time is 06:00 UTC
        self.assertEqual(slots[0].start, datetime.combine(start, datetime.min.time()) + timedelta(hours=6))
        meeting = self.env['ism.meeting'].create({
            'student_id': self.students[0].id, 'guardian_id': self.guardians[0].id, 'teacher_id': self.teacher.id,
            'slot_id': slots[0].id, 'requested_by': 'parent',
        })
        self.assertEqual(meeting.start, slots[0].start)
        self.assertTrue(slots[0].is_booked)
        with self.assertRaises(ValidationError):
            self.env['ism.meeting'].create({
                'student_id': self.students[1].id, 'guardian_id': self.guardians[1].id, 'teacher_id': self.teacher.id,
                'slot_id': slots[0].id,
            })
        meeting.action_confirm()
        self.assertEqual(meeting.state, 'confirmed')
        message = self.env['ism.whatsapp.message'].search([('purpose', '=', 'meeting')])
        self.assertIn('12:00 PM', message.body)
        meeting.action_cancel()
        self.assertFalse(slots[0].is_booked)
        with self.assertRaises(ValidationError):
            self.env['ism.meeting.slot'].create({'teacher_id': self.teacher.id, 'start': slots[1].start,
                                                 'stop': slots[1].stop})

    # ------------------------------------------------------------------
    # Certificates
    # ------------------------------------------------------------------
    def test_certificate_issue_and_rules(self):
        character = self.env.ref('ideal_school_management.cert_type_character')
        cert = self.env['ism.certificate'].create({'type_id': character.id, 'student_id': self.students[1].id})
        cert.action_issue()
        self.assertEqual(cert.state, 'issued')
        self.assertTrue(cert.name.startswith('CHAR/'))
        self.assertEqual(len(cert.verification_code), 12)
        self.assertIn('Student 1', cert.body)
        self.assertIn('she', cert.body, 'pronouns follow the gender')
        self.assertIn('/school/certificate/verify/%s' % cert.verification_code, cert.verification_url)
        self.assertTrue(cert._qr_data_uri().startswith('data:image/png;base64,'))
        # Testimonial is only for classes 10 and 12.
        testimonial = self.env.ref('ideal_school_management.cert_type_testimonial')
        with self.assertRaises(UserError):
            self.env['ism.certificate'].create({'type_id': testimonial.id, 'student_id': self.students[0].id}).action_issue()

    def test_transfer_certificate_needs_cleared_dues(self):
        monthly = self.env.ref('ideal_school_management.fee_type_monthly')
        student = self.students[0]
        move = student._create_fee_invoice([(monthly, 1200)], 'monthly', fee_month=self.today.replace(day=1))
        tc = self.env['ism.certificate'].create({'type_id': self.env.ref('ideal_school_management.cert_type_transfer').id,
                                                 'student_id': student.id})
        with self.assertRaises(UserError):
            tc.action_issue()
        self._pay(move)
        tc.action_issue()
        self.assertEqual(student.state, 'transferred')
        self.assertEqual(tc.invoice_id.ism_fee_category, 'certificate')

    def test_class_certificate_wizard(self):
        exam = self._published_exam()
        wizard = self.env['ism.certificate.generate'].create({
            'class_id': self.class_6.id, 'type_id': self.env.ref('ideal_school_management.cert_type_promotion').id,
            'exam_id': exam.id, 'passed_only': True,
        })
        wizard.action_generate()
        certs = self.env['ism.certificate'].search([('type_id.code', '=', 'PROM')])
        passed = exam.result_ids.filtered(lambda r: r.result == 'pass')
        self.assertEqual(len(certs), len(passed))
        self.assertTrue(all(c.state == 'issued' for c in certs))
        self.assertIn('GPA', certs[0].body)

    # ------------------------------------------------------------------
    # Promotion & reports
    # ------------------------------------------------------------------
    def test_promotion(self):
        student = self.students[0]
        student.action_promote()
        self.assertEqual(student.class_id, self.env.ref('ideal_school_management.class_7'))
        self.assertFalse(student.section_id)

    def test_reports_render(self):
        exam = self._published_exam()
        Report = self.env['ir.actions.report']
        for xmlid, ids, text in [('action_report_student_id_card', self.students.ids, 'Student 0'),
                                 ('action_report_teacher_id_card', self.teacher.ids, 'Test Teacher'),
                                 ('action_report_marksheet', exam.result_ids.ids, 'ACADEMIC TRANSCRIPT'),
                                 ('action_report_tabulation', exam.result_ids.ids, 'TABULATION SHEET'),
                                 ('action_report_admit_card', exam.result_ids.ids, 'ADMIT CARD')]:
            html, _fmt = Report._render_qweb_html('ideal_school_management.%s' % xmlid, ids)
            self.assertIn(text.encode(), html, xmlid)
            self.assertIn(b'Student 0' if xmlid != 'action_report_teacher_id_card' else b'Test Teacher', html, xmlid)
