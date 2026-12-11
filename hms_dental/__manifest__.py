{
    'name': 'Hospital Dental Clinic',
    'version': '19.0.1.1.0',
    'summary': 'Dental unit for the hospital: interactive tooth chart, dental cases, diagnosis, '
               'treatment plans, escalation, billing, online appointment requests and patient portal',
    'category': 'Industries/Healthcare',
    'author': 'ITL',
    'license': 'LGPL-3',
    'depends': ['general_hospital_v_03'],
    'data': [
        'security/ir.model.access.csv',
        'security/dental_security.xml',
        'data/dental_sequence.xml',
        'data/dental_tooth_data.xml',
        'data/dental_master_data.xml',
        'data/dental_mail_data.xml',
        'report/dental_reports.xml',
        'wizard/dental_wizard_views.xml',
        'views/dental_config_views.xml',
        'views/dental_case_views.xml',
        'views/dental_request_views.xml',
        'views/hms_inherit_views.xml',
        'views/dental_portal_templates.xml',
        'views/dental_menus.xml',
    ],
    'demo': [
        'demo/dental_demo.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'hms_dental/static/src/chart/*',
            'hms_dental/static/src/board/*',
        ],
        'web.assets_frontend': [
            'hms_dental/static/src/chart/dental_chart.scss',
        ],
    },
    'application': True,
    'installable': True,
}
