import random
from datetime import datetime, time, timedelta

from odoo import api, fields, models

from .meeting import SCHOOL_TZ

BOYS = ['Arif Hossain', 'Tanvir Ahmed', 'Rakib Hasan', 'Sabbir Rahman', 'Nayeem Islam', 'Mahin Chowdhury',
        'Fahim Kabir', 'Imran Hossain', 'Shakil Ahmed', 'Rifat Karim', 'Ayaan Rahman', 'Siam Hasan']
GIRLS = ['Nusrat Jahan', 'Farzana Akter', 'Sadia Islam', 'Tasnim Rahman', 'Mim Akter', 'Jannatul Ferdous',
         'Raisa Haque', 'Sumaiya Khatun', 'Lamia Chowdhury', 'Anika Tabassum', 'Maliha Sultana', 'Riya Das']
FATHERS = ['Abdul Karim', 'Mizanur Rahman', 'Shahidul Islam', 'Kamal Hossain', 'Jahangir Alam', 'Rafiqul Islam',
           'Mostafizur Rahman', 'Anwar Hossain', 'Nazrul Islam', 'Habibur Rahman', 'Delwar Hossain', 'Ratan Das']
MOTHERS = ['Rokeya Begum', 'Shahana Akter', 'Nasima Khatun', 'Jesmin Ara', 'Shirin Sultana', 'Parveen Akter']
DISTRICTS = [('Nangalkot', 'Cumilla'), ('Nangalkot', 'Cumilla'), ('Nangalkot', 'Cumilla'), ('Nangalkot', 'Cumilla'),
             ('Chauddagram', 'Cumilla'), ('Laksam', 'Cumilla')]
VILLAGES = ['Bangodda', 'Bangodda Bazar', 'Raykot', 'Dhalua', 'Satbaria', 'Moukara']


class IsmDemoData(models.AbstractModel):
    _name = 'ism.demo.data'
    _description = 'School Demo Data'

    @api.model
    def create_demo_data(self):
        """Students, guardians, attendance, a published monthly exam, homework and meetings for the demo."""
        ICP = self.env['ir.config_parameter'].sudo()
        if ICP.get_param('ideal_school_management.demo_done'):
            return
        rnd = random.Random(7)
        ref = self.env.ref
        today = fields.Date.context_today(self)
        sections = [ref('ideal_school_management.demo_section_6a'), ref('ideal_school_management.demo_section_6b'),
                    ref('ideal_school_management.demo_section_9sci'), ref('ideal_school_management.demo_section_10sci')]
        Guardian = self.env['ism.guardian']
        Student = self.env['ism.student']
        n = 0
        for section in sections:
            for i in range(6):
                n += 1
                girl = i % 2 == 1
                name = (GIRLS if girl else BOYS)[(n * 5) % 12]
                father = FATHERS[(n * 7) % 12]
                upazila, district = DISTRICTS[n % len(DISTRICTS)]
                mobile = '017%08d' % (11000000 + n * 137)
                guardian = Guardian.create({
                    'name': father, 'relation': 'father', 'mobile': mobile,
                    'email': 'guardian%s@example.com' % n, 'occupation': rnd.choice(
                        ['Businessman', 'Service Holder', 'Teacher', 'Farmer', 'Doctor', 'Engineer']),
                    'address': '%s, %s, %s' % (VILLAGES[n % len(VILLAGES)], upazila, district),
                })
                vals = {
                    'name': name, 'gender': 'female' if girl else 'male',
                    'religion': 'hinduism' if name == 'Riya Das' else 'islam',
                    'class_id': section.class_id.id, 'section_id': section.id,
                    'date_of_birth': today.replace(year=today.year - 5 - max(section.class_id.sequence - 10, 0) // 10,
                                                   month=1 + n % 12, day=1 + n % 27),
                    'birth_reg_no': '2014%013d' % (n * 7919),
                    'father_name': father, 'mother_name': MOTHERS[n % 6],
                    'present_address': 'Vill: %s' % VILLAGES[n % len(VILLAGES)], 'post_office': 'Bangodda Bazar',
                    'upazila': upazila,
                    'district': district, 'guardian_ids': [(6, 0, guardian.ids)],
                    'blood_group': rnd.choice(['a+', 'b+', 'o+', 'ab+']),
                }
                if section.class_id.has_groups:
                    vals.update(group='science', optional_subject_id=ref('ideal_school_management.subject_higher_math').id)
                Student.create(vals)

        # Attendance for the last 10 school days (Friday is the weekend)
        Sheet = self.env['ism.attendance.sheet']
        day, made = today, 0
        while made < 10:
            if day.weekday() != 4:
                for section in sections:
                    sheet = Sheet.create({'date': day, 'class_id': section.class_id.id, 'section_id': section.id})
                    for line in sheet.line_ids:
                        roll = rnd.random()
                        line.status = 'absent' if roll < 0.07 else 'late' if roll < 0.12 else 'present'
                    sheet.action_done()
                made += 1
            day -= timedelta(days=1)
        TSheet = self.env['ism.teacher.attendance']
        for offset in range(5):
            d = today - timedelta(days=offset)
            if d.weekday() != 4 and not TSheet.search_count([('date', '=', d)]):
                TSheet.create({'date': d}).action_done()

        # Monthly exam with marks, published
        exam = self.env['ism.exam'].create({
            'name': 'Monthly Exam - %s' % (today - timedelta(days=20)).strftime('%B %Y'),
            'exam_type_id': ref('ideal_school_management.exam_type_monthly').id,
            'month': str((today - timedelta(days=20)).month),
            'class_ids': [(6, 0, list({s.class_id.id for s in sections}))],
            'date_start': today - timedelta(days=24), 'date_end': today - timedelta(days=18),
        })
        exam.action_schedule()
        exam.action_start_marking()
        for line in exam.result_ids.line_ids:
            skill = 0.45 + rnd.random() * 0.55
            if line.has_parts:
                line.write({
                    'cq_marks': round(line.cq_full * min(skill + rnd.random() * 0.1, 1.0)),
                    'mcq_marks': round(line.mcq_full * min(skill + rnd.random() * 0.1, 1.0)),
                    'practical_marks': round(line.practical_full * min(skill + 0.2, 1.0)),
                })
            else:
                line.marks = round(line.full_marks * skill)
        exam.action_publish()
        self.env['ism.exam'].create({
            'name': 'Half-Yearly Exam %s' % today.year,
            'exam_type_id': ref('ideal_school_management.exam_type_half_yearly').id,
            'class_ids': [(6, 0, list({s.class_id.id for s in sections}))],
            'date_start': today + timedelta(days=20), 'date_end': today + timedelta(days=30),
        }).action_load_subjects()

        # Homework
        teacher_math = ref('ideal_school_management.demo_teacher_math')
        hw = self.env['ism.homework'].create({
            'name': 'Exercise 3.2 (1-10)', 'class_id': sections[0].class_id.id, 'section_id': sections[0].id,
            'subject_id': ref('ideal_school_management.subject_math').id, 'teacher_id': teacher_math.id,
            'assign_date': today - timedelta(days=2), 'due_date': today + timedelta(days=1),
            'description': '<p>Solve exercise 3.2, questions 1 to 10, in the homework copy.</p>',
            'notify_guardians': False,
        })
        hw.action_assign()
        hw.submission_ids[:3].action_mark_submitted()

        # Meeting slots and two meetings
        Slot = self.env['ism.meeting.slot']
        tz_offset = timedelta(hours=6)  # Asia/Dhaka, no DST
        for d in range(1, 4):
            date = today + timedelta(days=d)
            for hour in (12, 12.5, 13):
                start = datetime.combine(date, time(int(hour), int((hour % 1) * 60))) - tz_offset
                Slot.create({'teacher_id': teacher_math.id, 'start': start, 'stop': start + timedelta(minutes=30)})
        slots = Slot.search([('teacher_id', '=', teacher_math.id)], limit=2)
        students = Student.search([('section_id', '=', sections[0].id)], limit=2)
        for slot, student, who in zip(slots, students, ('school', 'parent')):
            meeting = self.env['ism.meeting'].create({
                'student_id': student.id, 'guardian_id': student.primary_guardian_id.id,
                'teacher_id': teacher_math.id, 'slot_id': slot.id, 'requested_by': who,
                'purpose': 'result' if who == 'school' else 'academic',
                'agenda': 'Discuss monthly exam result' if who == 'school' else 'Progress in Mathematics',
            })
            if who == 'school':
                meeting.with_context(tz=SCHOOL_TZ).action_confirm()

        # Admissions
        Admission = self.env['ism.admission']
        for i, (name, klass) in enumerate([('Mahir Faisal', 'class_6'), ('Tahsin Ahmed', 'class_6'),
                                           ('Ishrat Jahan', 'class_9'), ('Rafsan Hoque', 'class_6')]):
            adm = Admission.create({
                'student_name': name, 'gender': 'female' if name == 'Ishrat Jahan' else 'male',
                'guardian_name': FATHERS[i + 3], 'guardian_mobile': '018%08d' % (22000000 + i * 71),
                'class_id': ref('ideal_school_management.%s' % klass).id, 'source': 'online' if i % 2 else 'office',
                'test_date': fields.Datetime.now() + timedelta(days=5), 'test_marks': 60 + i * 9,
                'group': 'science' if klass == 'class_9' else False,
            })
            adm.action_submit()
            if i < 3:
                adm.action_schedule_test()
        # Fees: last two months' tuition, most of the older month paid (needs a chart of accounts)
        if self.env['account.journal'].search_count([('type', '=', 'sale'), ('company_id', '=', self.env.company.id)]):
            monthly = ref('ideal_school_management.fee_type_monthly')
            first = today.replace(day=1)
            for months_back in (1, 0):
                month = (first - timedelta(days=1)).replace(day=1) if months_back else first
                for student in Student.search([('state', '=', 'active')]):
                    move = student._create_fee_invoice([(monthly, monthly._get_amount(student=student))], 'monthly',
                                                       fee_month=month, invoice_date=month)
                    if months_back and rnd.random() < 0.8 and move.state == 'posted':
                        self.env['account.payment.register'].with_context(
                            active_model='account.move', active_ids=move.ids).create(
                            {'payment_date': month + timedelta(days=rnd.randint(2, 12))})._create_payments()

        # Certificates: two issued, one requested from the parent portal
        character = ref('ideal_school_management.cert_type_character')
        study = ref('ideal_school_management.cert_type_study')
        some = Student.search([('section_id', '=', sections[2].id)], limit=3)
        certs = self.env['ism.certificate'].create([
            {'type_id': character.id, 'student_id': s.id, 'purpose': 'Coaching admission'} for s in some[:2]])
        certs.action_issue()
        if len(some) > 2:
            self.env['ism.certificate'].create({'type_id': study.id, 'student_id': some[2].id, 'state': 'requested',
                                                'requested_by': 'parent', 'purpose': 'Passport application'})
        ICP.set_param('ideal_school_management.demo_done', '1')
