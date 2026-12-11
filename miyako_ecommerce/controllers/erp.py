from urllib.parse import quote

from odoo import http
from odoo.http import request

IMG = '/miyako_ecommerce/static/src/img/erp/'

ERP_CONTACT = {
    'name': 'MD. Aminul Islam',
    'role': 'Odoo ERP Developer & Consultant',
    'phone': '01823310527',
    'phone_intl': '+8801823310527',
    'whatsapp': '8801823310527',
    'email': 'maminuli.cis@gmail.com',
}

ERP_PRODUCTS = [
    {
        'slug': 'madrasha-management',
        'name': 'Madrasha Management Software',
        'short': 'Madrasha Management',
        'tagline': 'Complete digital management for Qawmi, Alia and Hifz madrashas',
        'intro': 'Run admission, students, teachers, Hifz progress, attendance, exams and fees from one '
                 'easy system. Built on Odoo 19 for madrashas in Bangladesh, with Hijri dates, Islamic '
                 'holidays and Bangla-friendly reports.',
        'icon': IMG + 'madrasha_icon.png',
        'fa': 'fa-book',
        'accent': 'green',
        'hero': IMG + 'md_dashboard.jpg',
        'stats': [('15+', 'Modules'), ('5', 'Student types'), ('1-click', 'Excel export'), ('100%', 'Customizable')],
        'gallery': [
            (IMG + 'md_dashboard.jpg', 'Live dashboard',
             'Students, attendance, fees collected and dues at a glance, with Hijri date and notice board.'),
            (IMG + 'md_students.jpg', 'Student profiles',
             'Photo, roll, class, guardian, residential or day scholar, filtered by student type and class.'),
            (IMG + 'md_results.jpg', 'Exam results',
             'Marks, percentage, GPA, grade, pass/fail and merit position calculated automatically.'),
            (IMG + 'md_fees.jpg', 'Fees & receipts',
             'Admission, monthly and exam fees as real invoices, with paid / not paid status and due list.'),
        ],
        'modules': [
            ('fa-user-plus', 'Admission', ['Online-style application form', 'Approval and enrolment in one click',
                                           'Admission fee invoice created automatically']),
            ('fa-users', 'Students & Teachers', ['Profile with photo and guardian details', 'Printable ID cards',
                                                 'Hifzul Quran, Nazera, Noorani, Kitab and General types']),
            ('fa-book', 'Hifz Progress', ['Daily Sabaq, Sabqi and Manzil log', 'Surah / ayah and mistakes tracking',
                                          'Teacher-wise progress report']),
            ('fa-check-square-o', 'Attendance', ['Class and subject-wise registers', 'Teacher attendance',
                                                 'Present, late, absent and leave reports']),
            ('fa-graduation-cap', 'Exams & Results', ['Exam timetable', 'Marks entry, grade and GPA',
                                                      'Merit position and printable result card']),
            ('fa-money', 'Fees & Accounts', ['Monthly fee generation for all students', 'Money receipt and due reminders',
                                             'Fully linked to accounting']),
            ('fa-bullhorn', 'Notice Board', ['Notices with urgent / important labels',
                                             'Islamic and madrasha holiday calendar', 'Shown on the dashboard']),
            ('fa-bar-chart', 'Dashboard & Reports', ['Today / week / month filters', 'Class-wise summary',
                                                     'One-click Excel download']),
        ],
        'benefits': [
            ('fa-clock-o', 'Save hours every day', 'Attendance, fee generation and results take minutes instead of '
                                                   'hours of register work.'),
            ('fa-money', 'Never miss a fee', 'Every fee is an invoice. The due list shows exactly who has not paid.'),
            ('fa-eye', 'Full transparency', 'The muhtamim sees students, attendance and money live, from any device.'),
            ('fa-shield', 'Safe records', 'No lost registers: all data is stored safely with user access rights.'),
            ('fa-line-chart', 'Better results', 'Track Hifz progress and exam performance of every student over time.'),
            ('fa-handshake-o', 'Happy guardians', 'Clear receipts, result cards and notices build trust with parents.'),
        ],
        'friendly': [
            'Clean, simple screens: staff learn it in one day',
            'Works on computer, tablet and mobile browser',
            'Hijri and English dates shown together',
            'Search and filter any list in seconds',
            'Print ID cards, receipts and result cards directly',
            'Bangla and English language support',
        ],
    },
    {
        'slug': 'hospital-management',
        'name': 'Hospital Management Software',
        'short': 'Hospital Management',
        'tagline': 'One system for OPD, IPD, lab, pharmacy, billing and dental clinic',
        'intro': 'A complete hospital and diagnostic centre system on Odoo 19: reception, doctors, beds, '
                 'digital lab reports, pharmacy POS, blood bank, ambulance, commissions and accounts, '
                 'with an optional dental clinic add-on.',
        'icon': IMG + 'hospital_icon.png',
        'fa': 'fa-hospital-o',
        'accent': 'teal',
        'hero': IMG + 'hs_dashboard.jpg',
        'video': 'HsFqecKNYEE',
        'video_title': 'Hospital Management System in Odoo 19 – complete demo',
        'video_chapters': [
            ('0:00', 'Dashboard'), ('0:32', 'Patient registration'), ('0:56', 'Appointments'),
            ('1:14', 'E-prescription'), ('1:27', 'Investigation bills'), ('1:40', 'Lab & IPD admission'),
            ('1:57', 'Bed board'), ('2:08', 'Pharmacy POS'), ('2:22', 'Billing & dental board'),
            ('2:34', 'Dental cases'),
        ],
        'stats': [('20+', 'Modules'), ('Real-time', 'Bed board'), ('Digital', 'Lab reports'), ('100%', 'Customizable')],
        'gallery': [
            (IMG + 'hs_dashboard.jpg', 'Hospital dashboard',
             'Income, patients, OPD, IPD, ICU/CCU occupancy and dues, with quick buttons for daily work.'),
            (IMG + 'hs_bedboard.jpg', 'Live bed board',
             'Every ward, cabin, ICU and CCU bed: available, occupied or cleaning, admit in one click.'),
            (IMG + 'hs_pos.jpg', 'Pharmacy POS',
             'Fast medicine sale by barcode or name, live stock, cash / card / MFS payment.'),
            (IMG + 'hs_lab.jpg', 'Lab worklist',
             'Sample collection, barcode, expected delivery and result entry for every test.'),
            (IMG + 'hs_dental.jpg', 'Dental treatment board',
             'Interactive tooth chart, findings, treatment plans and dental billing.'),
            (IMG + 'hs_bills.jpg', 'Billing',
             'Investigation, OPD, IPD and pharmacy bills with discount, paid, due and refund tracking.'),
        ],
        'modules': [
            ('fa-id-card-o', 'Reception & OPD', ['Patient registration with ID', 'Appointments and OPD tickets',
                                                 'Doctor-wise patient queue and prescriptions']),
            ('fa-bed', 'IPD & Bed Management', ['Ward, cabin, ICU and CCU beds', 'Admission, transfer and discharge',
                                                'Admission packages and final bill']),
            ('fa-flask', 'Laboratory', ['Sample collection with barcode', 'Lab worklist and result entry',
                                        'Online report access for patients']),
            ('fa-medkit', 'Pharmacy', ['Point of sale for medicines', 'Stock, requisition and purchase',
                                       'Generic name and expiry tracking']),
            ('fa-tint', 'Blood Bank', ['Donor records and blood collection', 'Blood stock by group',
                                       'Requests and issue']),
            ('fa-file-text-o', 'Billing & Accounts', ['All bills, due bills and refunds', 'Discount approval workflow',
                                                      'Doctor / broker commission payout']),
            ('fa-ambulance', 'Ambulance & Services', ['Ambulance trips and expenses', 'Optics and eye prescriptions',
                                                      'Laundry and linen stock']),
            ('fa-smile-o', 'Dental Clinic (add-on)', ['Interactive tooth chart', 'Dental cases and treatment plans',
                                                      'Online appointment requests and patient portal']),
        ],
        'benefits': [
            ('fa-bolt', 'Faster patient service', 'Registration, billing and reports in seconds: shorter queues at '
                                                  'reception and the lab.'),
            ('fa-lock', 'Stop revenue leakage', 'Every test, bed day and medicine is billed. Discounts need approval.'),
            ('fa-eye', 'Owner sees everything', 'Live income, dues, bed occupancy and collection from anywhere.'),
            ('fa-cubes', 'Control medicine stock', 'Pharmacy stock moves with every sale, with purchase and requisition.'),
            ('fa-user-md', 'Fair commissions', 'Doctor and referral commissions are calculated automatically.'),
            ('fa-heartbeat', 'Better patient care', 'Full patient history, prescriptions and lab results in one place.'),
        ],
        'friendly': [
            'Quick-action buttons for new patient, appointment and admission',
            'Colour-coded bed board and bill status',
            'Barcode scanning in lab and pharmacy',
            'Works on computer, tablet and mobile browser',
            'Print money receipts, lab reports and prescriptions',
            'Role-based menus: each user sees only their own work',
        ],
    },
]

CUSTOMIZABLE = [
    ('fa-sliders', 'Your workflow', 'Screens, fields and approval steps are changed to match how you work.'),
    ('fa-print', 'Your reports', 'Receipts, ID cards, result cards and invoices with your logo and format.'),
    ('fa-language', 'Your language', 'Bangla, English or Arabic labels on screens and printouts.'),
    ('fa-puzzle-piece', 'Add any module', 'Payroll, HR, inventory, website, SMS or accounting when you need them.'),
    ('fa-cloud', 'Cloud or local server', 'Hosted online or installed on your own computer / server.'),
    ('fa-life-ring', 'Training & support', 'Setup, data import, staff training and ongoing support.'),
]


def _whatsapp_url(product=None):
    text = 'Assalamu Alaikum, I am interested in your %s. Please share details and a demo.' % (
        product['name'] if product else 'ERP software')
    return 'https://wa.me/%s?text=%s' % (ERP_CONTACT['whatsapp'], quote(text))


class MiyakoErpSoftware(http.Controller):

    def _values(self, **extra):
        values = {
            'erp_products': ERP_PRODUCTS,
            'erp_contact': ERP_CONTACT,
            'erp_customizable': CUSTOMIZABLE,
            'erp_whatsapp_url': _whatsapp_url,
        }
        values.update(extra)
        return values

    @http.route('/erp-software', type='http', auth='public', website=True, sitemap=True)
    def erp_software(self, **kw):
        return request.render('miyako_ecommerce.erp_software_index', self._values())

    @http.route('/erp-software/<string:slug>', type='http', auth='public', website=True, sitemap=False)
    def erp_software_product(self, slug, **kw):
        product = next((p for p in ERP_PRODUCTS if p['slug'] == slug), None)
        if not product:
            raise request.not_found()
        others = [p for p in ERP_PRODUCTS if p['slug'] != slug]
        return request.render('miyako_ecommerce.erp_software_product',
                              self._values(product=product, other_products=others))
