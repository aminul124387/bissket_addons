{
    'name': 'Al-Ishra International Madrasha',
    'version': '19.0.1.1.1',
    'summary': 'Madrasha management: admission, students, teachers, class & teacher attendance, '
               'Hifz progress, exams & results, admission/monthly/exam fees with receipts, '
               'ID cards, notice board and a live dashboard with Excel export',
    'description': """
Al-Ishra International Madrasha
===============================
Complete management for a Qawmi / Alia / Hifz madrasha:

* Admission applications -> approval -> enrolment (with admission fee invoice)
* Student and teacher profiles with photo, guardian details and printable ID cards
* Multiple student types (Hifzul Quran, Nazera, Noorani, Kitab, General) and classes / sections
* Class attendance registers (subject and session wise) and teacher attendance
* Hifz progress log (Sabaq, Sabqi, Manzil)
* Exams with timetable, marks entry, grade/GPA, merit position and result card
* Admission, monthly, exam and other fees posted as real invoices, money receipt, due reminders
* Notice board and Islamic / madrasha holiday calendar
* Dashboard filtered by Today / This Week / This Month, student type, class and subject,
  with one-click Excel download
""",
    'category': 'Industries/Education',
    'author': 'MD. Aminul Islam',
    'maintainer': 'MD. Aminul Islam',
    'website': '',
    'license': 'LGPL-3',
    'depends': ['base', 'mail', 'web', 'product', 'account'],
    'external_dependencies': {'python': ['xlsxwriter']},
    'data': [
        'security/madrasha_security.xml',
        'security/ir.model.access.csv',
        'data/madrasha_sequence.xml',
        'data/madrasha_data.xml',
        'report/madrasha_reports.xml',
        'report/report_id_card.xml',
        'report/report_money_receipt.xml',
        'report/report_result_card.xml',
        'data/mail_template_data.xml',
        'wizard/fee_generate_views.xml',
        'views/config_views.xml',
        'views/teacher_views.xml',
        'views/student_views.xml',
        'views/admission_views.xml',
        'views/attendance_views.xml',
        'views/teacher_attendance_views.xml',
        'views/hifz_views.xml',
        'views/exam_views.xml',
        'views/fee_views.xml',
        'views/notice_views.xml',
        'views/res_config_settings_views.xml',
        'views/dashboard_views.xml',
        'views/menus.xml',
    ],
    'demo': [
        'demo/madrasha_demo.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'al_ishra_madrasha/static/src/dashboard/*',
        ],
    },
    'images': ['static/description/icon.png'],
    'application': True,
    'installable': True,
}
