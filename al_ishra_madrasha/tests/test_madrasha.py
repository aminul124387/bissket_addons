import io
import zipfile
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged('post_install', '-at_install')
class TestMadrasha(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids |= cls.env.ref('al_ishra_madrasha.group_madrasha_manager')
        cls.today = fields.Date.context_today(cls.env.user)
        cls.stype = cls.env.ref('al_ishra_madrasha.student_type_hifz')
        cls.teacher = cls.env['madrasha.teacher'].create({'name': 'Test Ustad'})
        cls.subject_a = cls.env['madrasha.subject'].create({'name': 'Test Tajweed', 'pass_marks': 33})
        cls.subject_b = cls.env['madrasha.subject'].create({'name': 'Test Hifz', 'pass_marks': 40})
        cls.klass = cls.env['madrasha.class'].create({
            'name': 'Test Hifz Class', 'student_type_id': cls.stype.id, 'class_teacher_id': cls.teacher.id,
            'subject_ids': [(6, 0, [cls.subject_a.id, cls.subject_b.id])],
        })
        cls.students = cls.env['madrasha.student'].create([{
            'name': 'Student %s' % i, 'class_id': cls.klass.id, 'guardian_phone': '0170000000%s' % i,
            'guardian_email': 'g%s@example.com' % i,
        } for i in range(3)])
        cls.monthly = cls.env.ref('al_ishra_madrasha.fee_type_monthly')

    def test_student_numbers_and_partner(self):
        s0, s1, s2 = self.students
        self.assertNotEqual(s0.registration_no, 'New')
        self.assertEqual(len(set(self.students.mapped('registration_no'))), 3)
        self.assertEqual(self.students.mapped('roll_no'), [1, 2, 3])
        self.assertTrue(s0.partner_id)
        self.assertEqual(s0.student_type_id, self.stype)
        self.assertTrue(s0.is_hifz)

    def test_admission_flow(self):
        adm = self.env['madrasha.admission'].create({
            'student_name': 'New Applicant', 'guardian_phone': '01800000000',
            'student_type_id': self.stype.id, 'class_id': self.klass.id,
        })
        self.assertEqual(adm.fee_amount, self.env.ref('al_ishra_madrasha.fee_type_admission').amount)
        adm.action_submit()
        adm.action_approve()
        adm.action_enroll()
        self.assertEqual(adm.state, 'enrolled')
        self.assertEqual(adm.student_id.class_id, self.klass)
        self.assertEqual(adm.invoice_id.state, 'posted')
        self.assertEqual(adm.invoice_id.madrasha_fee_category, 'admission')
        self.assertEqual(adm.invoice_id.student_id, adm.student_id)
        self.assertEqual(adm.student_id.fee_due, adm.fee_amount)

    def test_attendance_register(self):
        sheet = self.env['madrasha.attendance.sheet'].create({'class_id': self.klass.id, 'subject_id': self.subject_a.id})
        self.assertEqual(len(sheet.line_ids), 3)
        sheet.line_ids[0].status = 'absent'
        sheet.line_ids[1].status = 'late'
        self.assertEqual(sheet.present_count, 1)
        self.assertEqual(sheet.absent_count, 1)
        self.assertAlmostEqual(sheet.attendance_rate, 66.7)
        sheet.action_done()
        self.assertEqual(sheet.line_ids[0].state, 'done')
        with self.assertRaises(ValidationError):
            self.env['madrasha.attendance.sheet'].create({'class_id': self.klass.id, 'subject_id': self.subject_a.id})
        # A daily register on the same day is allowed
        daily = self.env['madrasha.attendance.sheet'].create({'class_id': self.klass.id})
        self.assertEqual(len(daily.line_ids), 3)

    def test_teacher_attendance(self):
        sheet = self.env['madrasha.teacher.attendance'].create({'date': self.today})
        self.assertIn(self.teacher, sheet.line_ids.teacher_id)
        line = sheet.line_ids.filtered(lambda l: l.teacher_id == self.teacher)
        line.write({'check_in': 7.5, 'check_out': 14.0})
        self.assertEqual(line.worked_hours, 6.5)
        self.assertEqual(self.teacher.attendance_rate, 100.0)

    def test_exam_results(self):
        exam = self.env['madrasha.exam'].create({
            'name': 'Test Exam', 'class_ids': [(6, 0, self.klass.ids)],
            'date_start': self.today, 'date_end': self.today,
        })
        exam.action_schedule()
        self.assertEqual(len(exam.subject_line_ids), 2)
        exam.action_generate_results()
        self.assertEqual(len(exam.result_ids), 3)
        marks = {self.students[0]: (90, 85), self.students[1]: (70, 75), self.students[2]: (80, 20)}
        for result in exam.result_ids:
            a, b = marks[result.student_id]
            result.line_ids.filtered(lambda l: l.subject_id == self.subject_a).obtained_marks = a
            result.line_ids.filtered(lambda l: l.subject_id == self.subject_b).obtained_marks = b
        top = exam.result_ids.filtered(lambda r: r.student_id == self.students[0])
        failed = exam.result_ids.filtered(lambda r: r.student_id == self.students[2])
        self.assertEqual(top.result, 'pass')
        self.assertEqual(top.gpa, 5.0)
        self.assertEqual(top.grade_id.name, 'A+')
        self.assertEqual(failed.result, 'fail')
        self.assertEqual(failed.gpa, 0.0)
        exam.action_publish()
        self.assertEqual(exam.state, 'published')
        self.assertEqual(top.position, 1)
        self.assertEqual(failed.position, 3)
        self.assertEqual(exam.pass_count, 2)
        with self.assertRaises(ValidationError):
            top.line_ids[0].obtained_marks = 150

    def test_monthly_fee_wizard_and_receipt(self):
        self.students[1].scholarship_percent = 50
        month = self.today.replace(day=1)
        wizard = self.env['madrasha.fee.generate'].create({
            'category': 'monthly', 'fee_type_ids': [(6, 0, self.monthly.ids)], 'fee_month': month,
            'class_ids': [(6, 0, self.klass.ids)],
        })
        wizard.action_generate()
        moves = self.env['account.move'].search([('student_id', 'in', self.students.ids), ('fee_month', '=', month)])
        self.assertEqual(len(moves), 3)
        discounted = moves.filtered(lambda m: m.student_id == self.students[1])
        self.assertEqual(discounted.amount_total, self.monthly.amount / 2)
        # Billing the same month again creates nothing
        with self.assertRaises(UserError):
            self.env['madrasha.fee.generate'].create({
                'category': 'monthly', 'fee_type_ids': [(6, 0, self.monthly.ids)], 'fee_month': month,
                'class_ids': [(6, 0, self.klass.ids)],
            }).action_generate()
        move = moves[0]
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=move.ids).create({}).action_create_payments()
        self.assertIn(move.payment_state, ('paid', 'in_payment'))
        self.assertTrue(move._madrasha_payments())
        html, _fmt = self.env['ir.actions.report']._render_qweb_html(
            'al_ishra_madrasha.report_money_receipt', move.ids)
        self.assertIn(b'MONEY RECEIPT', html)

    def test_id_cards_render(self):
        html, _fmt = self.env['ir.actions.report']._render_qweb_html(
            'al_ishra_madrasha.report_student_id_card', self.students.ids)
        self.assertIn(self.students[0].registration_no.encode(), html)
        html, _fmt = self.env['ir.actions.report']._render_qweb_html(
            'al_ishra_madrasha.report_teacher_id_card', self.teacher.ids)
        self.assertIn(self.teacher.code.encode(), html)

    def test_dashboard_and_excel(self):
        sheet = self.env['madrasha.attendance.sheet'].create({'class_id': self.klass.id})
        sheet.line_ids[0].status = 'absent'
        old = self.env['madrasha.attendance.sheet'].create({
            'class_id': self.klass.id, 'date': self.today - timedelta(days=40)})
        old.line_ids.write({'status': 'absent'})
        Dashboard = self.env['madrasha.dashboard']
        today = Dashboard.get_dashboard_data({'period': 'today', 'class_id': self.klass.id})
        self.assertEqual(today['kpis']['students'], 3)
        self.assertEqual(today['kpis']['absent'], 1)
        self.assertEqual(today['kpis']['present'], 2)
        row = [r for r in today['classes'] if r['id'] == self.klass.id][0]
        self.assertAlmostEqual(row['rate'], 66.7)
        week = Dashboard.get_dashboard_data({'period': 'week', 'student_type_id': self.stype.id})
        self.assertLessEqual(week['date_from'], fields.Date.to_string(self.today))
        month = Dashboard.get_dashboard_data({'period': 'month', 'class_id': self.klass.id})
        self.assertEqual(month['kpis']['absent'], 1)  # the 40-day-old register is outside the month
        custom = Dashboard.get_dashboard_data({
            'period': 'custom', 'class_id': self.klass.id,
            'date_from': fields.Date.to_string(self.today - timedelta(days=45)),
            'date_to': fields.Date.to_string(self.today)})
        self.assertEqual(custom['kpis']['absent'], 4)
        subject = Dashboard.get_dashboard_data({'period': 'today', 'subject_id': self.subject_a.id})
        self.assertEqual(subject['kpis']['absent'], 0)  # only daily registers exist
        content = Dashboard.get_xlsx({'period': 'month', 'class_id': self.klass.id})
        with zipfile.ZipFile(io.BytesIO(content)) as xlsx:
            self.assertIn('xl/workbook.xml', xlsx.namelist())
            workbook = xlsx.read('xl/workbook.xml').decode()
        for sheet_name in ('Summary', 'Classes', 'Student Attendance', 'Teacher Attendance', 'Fees'):
            self.assertIn(sheet_name, workbook)

    def test_promote(self):
        nxt = self.env['madrasha.class'].create({
            'name': 'Test Hifz Class 2', 'student_type_id': self.stype.id, 'sequence': self.klass.sequence + 1})
        self.students[0].action_promote()
        self.assertEqual(self.students[0].class_id, nxt)
        self.assertEqual(self.students[0].roll_no, 1)
