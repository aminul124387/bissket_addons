{
    'name': 'Ideal School Management (Bangladesh)',
    'version': '19.0.1.3.1',
    'summary': 'School management for the Bangladeshi education system: admission, students, guardians, '
               'teachers, attendance, monthly/quarterly exams with GPA 5.00 results, result publishing '
               'by e-mail and WhatsApp, admission/monthly/exam fees, homework, parent-teacher meetings, '
               'class-wise certificates, parent portal and a live dashboard',
    'description': """
Ideal School Management (Bangladesh)
====================================
Built for Bangladeshi schools and colleges (Play to Class 12, NCTB curriculum, SSC / HSC):

* Sessions, classes (Play, Nursery, KG, Class 1-12), sections with shift (Morning / Day) and version (Bangla / English), groups (Science, Business Studies, Humanities)
* Student profiles: student ID, roll, birth registration no., religion, 4th (optional) subject, guardians, address (division / district / upazila), documents, scholarship
* Parents / guardians: NID, mobile, WhatsApp, e-mail, children, one-click parent portal access
* Teacher profiles: designation, MPO index, subjects, qualifications, ID card
* Daily student attendance registers with absent alerts to guardians, teacher attendance
* Exams by type (Class Test, Monthly, Quarterly, Half-Yearly, Annual, Pre-Test, Test, Model Test), timetable, admit cards, marks entry by CQ / MCQ / Practical, Bangladesh GPA 5.00 grading (4th subject bonus, combined papers), merit position, tabulation sheet and mark sheet
* Result publishing and sending to guardians by e-mail (PDF mark sheet) and WhatsApp (click-to-chat links or the WhatsApp Cloud API)
* Admission process: online application -> admission test -> merit / waiting list -> admission fee -> enrolment; monthly and exam fees as real invoices with money receipts
* Homework with per-student submissions and checking
* Parent-teacher meeting slots and bookings (staff or parent portal)
* Class-wise certificates (Testimonial, Transfer, Character, Study, Promotion...) with serial number and QR verification
* Parent portal: children, attendance, homework, results, fees, meetings, certificates
* Dashboard filtered by period, class and section
""",
    'category': 'Industries/Education',
    'author': 'MD. Aminul Islam',
    'maintainer': 'MD. Aminul Islam',
    'website': '',
    'license': 'LGPL-3',
    'depends': ['base', 'mail', 'web', 'portal', 'product', 'account'],
    'external_dependencies': {'python': ['requests']},
    'data': [
        'security/school_security.xml',
        'security/ir.model.access.csv',
        'data/school_sequence.xml',
        'data/school_data.xml',
        'data/certificate_type_data.xml',
        'report/school_reports.xml',
        'report/report_id_card.xml',
        'report/report_result.xml',
        'report/report_admit_card.xml',
        'report/report_money_receipt.xml',
        'report/report_certificate.xml',
        'report/report_routine.xml',
        'data/routine_data.xml',
        'data/mail_template_data.xml',
        'wizard/fee_generate_views.xml',
        'wizard/marks_entry_views.xml',
        'wizard/result_send_views.xml',
        'wizard/certificate_generate_views.xml',
        'wizard/meeting_slot_generate_views.xml',
        'views/config_views.xml',
        'views/guardian_views.xml',
        'views/teacher_views.xml',
        'views/student_views.xml',
        'views/admission_views.xml',
        'views/attendance_views.xml',
        'views/exam_views.xml',
        'views/fee_views.xml',
        'views/homework_views.xml',
        'views/meeting_views.xml',
        'views/certificate_views.xml',
        'views/whatsapp_views.xml',
        'views/res_config_settings_views.xml',
        'views/routine_views.xml',
        'views/notice_views.xml',
        'views/leave_views.xml',
        'views/mobile_views.xml',
        'views/dashboard_views.xml',
        'views/menus.xml',
        'views/portal_templates.xml',
        'views/public_templates.xml',
    ],
    'demo': [
        'demo/school_demo.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'ideal_school_management/static/src/dashboard/*',
            'ideal_school_management/static/src/scss/school_backend.scss',
        ],
        'web.assets_frontend': [
            'ideal_school_management/static/src/scss/school_portal.scss',
        ],
    },
    'images': ['static/description/icon.png'],
    'application': True,
    'installable': True,
}
