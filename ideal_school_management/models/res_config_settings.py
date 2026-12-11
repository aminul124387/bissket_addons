from odoo import fields, models

from .school_config import EDUCATION_BOARDS


class ResCompany(models.Model):
    _inherit = 'res.company'

    ism_name_bn = fields.Char(string='Institution Name (Bangla)', help='e.g. বাঙ্গড্ডা আইডিয়াল মাধ্যমিক স্কুল')
    ism_eiin = fields.Char(string='EIIN', help='Educational Institution Identification Number (BANBEIS).')
    ism_institute_code = fields.Char(string='Institute Code', help='Board institute / centre code.')
    ism_board = fields.Selection(EDUCATION_BOARDS, string='Education Board', default='dhaka')
    ism_head_title = fields.Char(string='Head of Institution Title', default='Headmaster')
    ism_head_name = fields.Char(string='Head of Institution')
    ism_head_signature = fields.Binary(string='Head Signature', attachment=True)
    ism_established = fields.Char(string='Established')


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    ism_name_bn = fields.Char(related='company_id.ism_name_bn', readonly=False)
    ism_eiin = fields.Char(related='company_id.ism_eiin', readonly=False)
    ism_institute_code = fields.Char(related='company_id.ism_institute_code', readonly=False)
    ism_board = fields.Selection(related='company_id.ism_board', readonly=False)
    ism_head_title = fields.Char(related='company_id.ism_head_title', readonly=False)
    ism_head_name = fields.Char(related='company_id.ism_head_name', readonly=False)
    ism_head_signature = fields.Binary(related='company_id.ism_head_signature', readonly=False)
    ism_established = fields.Char(related='company_id.ism_established', readonly=False)

    ism_online_admission = fields.Boolean(string='Online Admission Form',
                                          config_parameter='ideal_school_management.online_admission')
    ism_absent_alert = fields.Boolean(string='Absent Alerts to Guardians',
                                      config_parameter='ideal_school_management.absent_alert',
                                      help='Send a WhatsApp / e-mail alert when an attendance register with '
                                           'absent students is confirmed.')
    ism_week_start = fields.Selection([
        ('5', 'Saturday'), ('6', 'Sunday'), ('0', 'Monday'),
    ], string='Week Starts On', default='5', config_parameter='ideal_school_management.week_start')

    ism_whatsapp_mode = fields.Selection([
        ('link', 'Click-to-chat links (wa.me, no setup)'),
        ('cloud', 'WhatsApp Cloud API (automatic sending)'),
    ], string='WhatsApp Sending', default='link', config_parameter='ideal_school_management.whatsapp_mode')
    ism_whatsapp_token = fields.Char(string='Cloud API Access Token',
                                     config_parameter='ideal_school_management.whatsapp_token')
    ism_whatsapp_phone_id = fields.Char(string='Phone Number ID',
                                        config_parameter='ideal_school_management.whatsapp_phone_id')
    ism_whatsapp_api_version = fields.Char(string='Graph API Version', default='v21.0',
                                           config_parameter='ideal_school_management.whatsapp_api_version')
    ism_whatsapp_template = fields.Char(
        string='Message Template', config_parameter='ideal_school_management.whatsapp_template',
        help='Approved template name for messages outside the 24-hour customer window. The template body '
             'must have one variable ({{1}}) that receives the message text. Leave empty to send plain text.')
    ism_whatsapp_template_lang = fields.Char(string='Template Language', default='en',
                                             config_parameter='ideal_school_management.whatsapp_template_lang')
    ism_whatsapp_template_document = fields.Boolean(
        string='Template Has Document Header',
        config_parameter='ideal_school_management.whatsapp_template_document',
        help='The template header is a document: PDFs (mark sheets) are sent in the header.')
