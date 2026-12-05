import random
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models

BOY_NAMES = [
    'Abdullah Al Mamun', 'Muhammad Ibrahim', 'Abdur Rahman', 'Yusuf Hossain', 'Hamza Ahmed', 'Umar Faruk',
    'Ismail Hossain', 'Ahmad Ullah', 'Zakaria Mahmud', 'Bilal Hossain', 'Talha Zubair', 'Saad Bin Kamal',
    'Hasan Mahmud', 'Husain Ahmed', 'Ayaan Rahman', 'Mahdi Hasan', 'Tamim Iqbal', 'Rafiul Islam',
    'Imran Kabir', 'Sajid Hasan', 'Mujahid Islam', 'Nafis Ahmed', 'Arif Billah', 'Habibullah',
    'Mizanur Rahman', 'Junaid Ahmed', 'Abu Bakar Siddique', 'Usman Gani', 'Salman Farsi', 'Anas Bin Malik',
    'Khalid Saifullah', 'Muadh Hasan', 'Ammar Yasir', 'Shoaib Akhtar', 'Rakibul Hasan', 'Naeem Uddin',
    'Faisal Ahmed', 'Mehedi Hasan', 'Abrar Fahad', 'Zubair Ahmed',
]
GIRL_NAMES = [
    'Fatima Akter', 'Aysha Siddika', 'Maryam Begum', 'Khadija Khatun', 'Sumaiya Islam', 'Ruqaiya Jahan',
    'Hafsa Akter', 'Zainab Parvin', 'Tasnim Ara', 'Nusaiba Rahman', 'Asma Khatun', 'Humaira Akter',
]
FATHERS = ['Abdul Karim', 'Nurul Islam', 'Abdul Halim', 'Rafiqul Islam', 'Shahidul Haque', 'Mofizur Rahman',
           'Abdul Jalil', 'Golam Mostafa', 'Aminul Haque', 'Delwar Hossain', 'Kamal Uddin', 'Jahangir Alam']
MOTHERS = ['Rokeya Begum', 'Shahana Akter', 'Nasima Khatun', 'Salma Begum', 'Rahima Khatun', 'Jesmin Akter']
AREAS = ['Mirpur 10, Dhaka', 'Jatrabari, Dhaka', 'Uttara Sector 4, Dhaka', 'Mohammadpur, Dhaka',
         'Keraniganj, Dhaka', 'Tongi, Gazipur', 'Narayanganj Sadar', 'Savar, Dhaka']
SURAHS = ['Al-Baqarah', 'Aal-e-Imran', 'An-Nisa', 'Al-Maidah', 'Al-Anam', 'Al-Araf', 'Yusuf', 'Al-Kahf',
          'Maryam', 'Ta-Ha', 'Ya-Sin', 'Ar-Rahman', 'Al-Mulk']


class MadrashaDemo(models.AbstractModel):
    _name = 'madrasha.demo'
    _description = 'Madrasha Demo Data Generator'

    @api.model
    def _ensure_accounting(self):
        company = self.env.company
        if company.chart_template:
            return
        bdt = self.env.ref('base.BDT', raise_if_not_found=False)
        if bdt and not self.env['account.move.line'].search_count([('company_id', '=', company.id)], limit=1):
            bdt.active = True
            company.currency_id = bdt
        self.env['account.chart.template'].try_loading('generic_coa', company, install_demo=False)

    @api.model
    def _pay(self, moves, date):
        for move in moves.filtered(lambda m: m.state == 'posted' and m.payment_state == 'not_paid'):
            self.env['account.payment.register'].with_context(
                active_model='account.move', active_ids=move.ids,
            ).create({'payment_date': date}).action_create_payments()

    @api.model
    def _populate(self):
        """Create students, admissions, attendance, Hifz logs, exams and fee invoices for the demo."""
        rng = random.Random(1448)
        self._ensure_accounting()
        today = fields.Date.context_today(self)
        ref = self.env.ref
        Student = self.env['madrasha.student']

        # ---------------- Students ----------------
        plan = [
            ('demo_class_noorani', 5, 'male', 6), ('demo_class_nazera', 5, 'male', 8),
            ('demo_class_hifz_a', 6, 'male', 10), ('demo_class_hifz_b', 4, 'male', 12),
            ('demo_class_ibtedayi', 5, 'male', 11), ('demo_class_mutawassita', 5, 'male', 14),
            ('demo_class_banat', 6, 'female', 12), ('demo_class_general5', 4, 'male', 10),
        ]
        boys, girls = list(BOY_NAMES), list(GIRL_NAMES)
        rng.shuffle(boys)
        rng.shuffle(girls)
        students = Student
        for xmlid, count, gender, age in plan:
            klass = ref('al_ishra_madrasha.%s' % xmlid)
            for i in range(count):
                name = (girls if gender == 'female' else boys).pop()
                father = rng.choice(FATHERS)
                phone = '017%08d' % rng.randint(10000000, 99999999)
                students |= Student.create({
                    'name': name,
                    'class_id': klass.id,
                    'section_id': klass.section_ids[i % len(klass.section_ids)].id if klass.section_ids else False,
                    'gender': gender,
                    'date_of_birth': today - relativedelta(years=age, days=rng.randint(0, 360)),
                    'blood_group': rng.choice(['a+', 'b+', 'o+', 'ab+', 'o-']),
                    'father_name': father,
                    'father_phone': phone,
                    'father_occupation': rng.choice(['Business', 'Imam', 'Teacher', 'Farmer', 'Service']),
                    'mother_name': rng.choice(MOTHERS),
                    'guardian_name': father,
                    'guardian_relation': 'Father',
                    'guardian_phone': phone,
                    'guardian_email': '%s@example.com' % name.lower().replace(' ', '.'),
                    'present_address': rng.choice(AREAS),
                    'permanent_address': rng.choice(AREAS),
                    'residential_status': rng.choice(['residential', 'residential', 'non_residential', 'day']),
                    'admission_date': today - relativedelta(months=rng.randint(2, 20)),
                    'scholarship_percent': rng.choice([0, 0, 0, 0, 25, 50]),
                    'completed_paras': rng.randint(3, 25) if klass.student_type_id.is_hifz else 0,
                })
        # Two new students admitted this month
        students[:2].write({'admission_date': today - timedelta(days=2)})

        # ---------------- Admissions ----------------
        Admission = self.env['madrasha.admission']
        applications = [
            ('Abdul Wahid', 'demo_class_hifz_a', 'draft', 1),
            ('Fahim Shahriar', 'demo_class_nazera', 'submitted', 3),
            ('Sidratul Muntaha', 'demo_class_banat', 'submitted', 0),
            ('Ashraful Alam', 'demo_class_ibtedayi', 'approved', 5),
            ('Raihan Kabir', 'demo_class_noorani', 'rejected', 9),
            ('Mahmudul Hasan', 'demo_class_hifz_b', 'enrolled', 6),
            ('Lubna Yasmin', 'demo_class_banat', 'enrolled', 4),
        ]
        for name, xmlid, state, days in applications:
            klass = ref('al_ishra_madrasha.%s' % xmlid)
            adm = Admission.create({
                'student_name': name,
                'gender': 'female' if klass == ref('al_ishra_madrasha.demo_class_banat') else 'male',
                'date_of_birth': today - relativedelta(years=10),
                'father_name': rng.choice(FATHERS),
                'guardian_name': rng.choice(FATHERS),
                'guardian_phone': '018%08d' % rng.randint(10000000, 99999999),
                'guardian_email': '%s.guardian@example.com' % name.split()[0].lower(),
                'present_address': rng.choice(AREAS),
                'student_type_id': klass.student_type_id.id,
                'class_id': klass.id,
                'application_date': today - timedelta(days=days),
                'previous_institute': 'Local Maktab',
                'admission_test_marks': rng.randint(55, 95),
            })
            if state == 'submitted':
                adm.action_submit()
            elif state == 'approved':
                adm.action_approve()
            elif state == 'rejected':
                adm.write({'state': 'rejected', 'reject_reason': 'Class full for this session.'})
            elif state == 'enrolled':
                adm.action_approve()
                adm.action_enroll()
                adm.student_id.admission_date = today - timedelta(days=days)
                if name.startswith('Mahmud'):
                    self._pay(adm.invoice_id, today)
                students |= adm.student_id

        # ---------------- Attendance ----------------
        classes = students.class_id
        teachers = self.env['madrasha.teacher'].search([])
        Sheet = self.env['madrasha.attendance.sheet']
        TSheet = self.env['madrasha.teacher.attendance']
        holidays = self.env['madrasha.holiday']
        for offset in range(45, -1, -1):
            day = today - timedelta(days=offset)
            if offset and (day.weekday() == 4 or holidays._is_closed(day)):
                continue  # Friday / holiday (today is always kept so the dashboard has data)
            for klass in classes:
                regs = [(False, 'morning')]
                if offset <= 20 and klass.subject_ids:
                    regs.append((klass.subject_ids[offset % len(klass.subject_ids)], 'noon'))
                for subject, session in regs:
                    sheet = Sheet.create({
                        'date': day, 'class_id': klass.id, 'session': session,
                        'subject_id': subject.id if subject else False,
                        'teacher_id': (subject.teacher_ids[:1] if subject else klass.class_teacher_id).id
                        or klass.class_teacher_id.id,
                        'topic': subject.name if subject else 'Daily attendance',
                    })
                    for line in sheet.line_ids:
                        roll = rng.random()
                        line.status = 'present' if roll < 0.82 else 'late' if roll < 0.88 else \
                            'absent' if roll < 0.96 else 'leave'
                        if line.status == 'absent' and rng.random() < 0.4:
                            line.remark = rng.choice(['Sick', 'Family program', 'No information'])
                    if offset:
                        sheet.action_done()
            tsheet = TSheet.create({'date': day})
            for line in tsheet.line_ids:
                roll = rng.random()
                status = 'present' if roll < 0.85 else 'late' if roll < 0.92 else 'absent' if roll < 0.97 else 'leave'
                line.write({
                    'status': status,
                    'check_in': 0.0 if status in ('absent', 'leave') else (7.0 if status == 'present' else 7.75),
                    'check_out': 0.0 if status in ('absent', 'leave') or not offset else 14.0,
                })
            if offset:
                tsheet.action_done()

        # ---------------- Hifz log ----------------
        Hifz = self.env['madrasha.hifz.log']
        for student in students.filtered('is_hifz'):
            para = max(student.completed_paras, 1)
            for offset in range(12, -1, -1):
                day = today - timedelta(days=offset)
                if offset and day.weekday() == 4:
                    continue
                if rng.random() < 0.15:
                    para = min(para + 1, 30)
                Hifz.create({
                    'student_id': student.id, 'date': day,
                    'teacher_id': student.class_id.class_teacher_id.id,
                    'sabaq_para': para, 'sabaq_surah': rng.choice(SURAHS),
                    'sabaq_from_ayah': rng.randint(1, 50), 'sabaq_to_ayah': rng.randint(51, 80),
                    'sabaq_lines': rng.randint(5, 15),
                    'sabqi_para': 'Para %s' % max(para - 1, 1),
                    'manzil_para': 'Para 1-%s' % max(para - 2, 1),
                    'quality': rng.choice(['excellent', 'good', 'good', 'average', 'weak']),
                    'mistakes': rng.randint(0, 6),
                })

        # ---------------- Exams ----------------
        exam = ref('al_ishra_madrasha.demo_exam_half_yearly')
        exam.action_load_subjects()
        exam.action_schedule()
        exam.action_generate_results()
        for line in exam.result_ids.line_ids:
            line.obtained_marks = min(line.full_marks, max(0, round(rng.gauss(0.68, 0.16) * line.full_marks)))
        exam.result_ids[:1].line_ids[:1].is_absent = True
        exam.action_publish()
        annual = ref('al_ishra_madrasha.demo_exam_annual')
        annual.action_load_subjects()
        annual.action_schedule()

        # ---------------- Fees ----------------
        monthly = self.env['madrasha.fee.type'].search([('category', '=', 'monthly')])
        hostel = self.env['madrasha.fee.type'].search([('category', '=', 'hostel')])
        for months_back in (2, 1, 0):
            month = (today - relativedelta(months=months_back)).replace(day=1)
            inv_date = month + timedelta(days=2) if months_back else today.replace(day=1)
            for student in students.filtered(lambda s: s.admission_date <= month + relativedelta(months=1)):
                fee_types = monthly | (hostel if student.residential_status == 'residential' else hostel.browse())
                lines = [(f, f._get_amount(student=student)) for f in fee_types]
                move = student._create_fee_invoice(lines, 'monthly', fee_month=month, invoice_date=inv_date)
                paid_ratio = 0.92 if months_back == 2 else 0.8 if months_back == 1 else 0.45
                if move and rng.random() < paid_ratio:
                    self._pay(move, min(inv_date + timedelta(days=rng.randint(0, 9)), today))
        exam.write({'fee_type_id': ref('al_ishra_madrasha.fee_type_exam').id,
                    'fee_amount': ref('al_ishra_madrasha.fee_type_exam').amount})
        exam.action_generate_exam_fees()
        exam_moves = self.env['account.move'].search([('madrasha_exam_id', '=', exam.id)])
        self._pay(exam_moves.filtered(lambda m: rng.random() < 0.85), today - timedelta(days=1))
        return True
