from odoo import api, fields, models

from .hms_common import SERVICE_CATEGORIES


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    is_hms_service = fields.Boolean(string='Hospital Item')
    hms_category = fields.Selection(SERVICE_CATEGORIES, string='Hospital Category')
    hms_department_id = fields.Many2one('hms.department', string='Hospital Department')
    hms_code = fields.Char(string='Hospital Code')

    # Investigation / lab
    is_lab_test = fields.Boolean(string='Creates Lab/Diagnostic Order')
    lab_report_type = fields.Selection([
        ('parameters', 'Parameter Results (Pathology)'),
        ('text', 'Narrative Report (Imaging / ECG)'),
    ], default='parameters', string='Report Type')
    sample_type_id = fields.Many2one('hms.sample.type', string='Sample Type')
    sample_required = fields.Boolean(string='Sample Collection Required', default=True)
    report_delay_hours = fields.Float(string='Report Delivery Time (h)', default=24)
    lab_parameter_ids = fields.One2many('hms.lab.parameter', 'product_tmpl_id', string='Test Parameters')
    lab_report_template = fields.Html(string='Report Template',
                                      help='Default narrative text for imaging/ECG style reports.')

    # Admission
    auto_add_on_admission = fields.Boolean(string='Auto Add on Admission',
                                           help='Charged once automatically when a patient is admitted.')
    hms_daily_charge = fields.Boolean(string='Charged Per Day',
                                      help='Charged for every day of stay at discharge (e.g. nursing, service charge).')

    # Pharmacy
    is_medicine = fields.Boolean(string='Medicine')
    generic_name = fields.Char()
    medicine_strength = fields.Char(string='Strength')
    medicine_form = fields.Selection([
        ('tablet', 'Tablet'), ('capsule', 'Capsule'), ('syrup', 'Syrup'), ('injection', 'Injection'),
        ('infusion', 'Infusion'), ('cream', 'Cream/Ointment'), ('drop', 'Drop'), ('inhaler', 'Inhaler'),
        ('suppository', 'Suppository'), ('other', 'Other'),
    ], string='Dosage Form')

    @api.onchange('hms_category')
    def _onchange_hms_category(self):
        if self.hms_category:
            self.is_hms_service = True
        if self.hms_category == 'investigation':
            self.is_lab_test = True
        if self.hms_category == 'pharmacy':
            self.is_medicine = True


class HmsSampleType(models.Model):
    _name = 'hms.sample.type'
    _description = 'Lab Sample Type'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    code = fields.Char()
    container = fields.Char(help='e.g. EDTA tube (purple), Plain tube (red), Sterile container')
    color = fields.Integer()
    sequence = fields.Integer(default=10)
    label_copies = fields.Integer(string='Stickers per Sample', default=1,
                                  help='How many barcode stickers to print for one container (e.g. 2 for a sample '
                                       'that is split into aliquots).')
    active = fields.Boolean(default=True)


class HmsLabParameter(models.Model):
    _name = 'hms.lab.parameter'
    _description = 'Lab Test Parameter'
    _order = 'sequence, id'

    product_tmpl_id = fields.Many2one('product.template', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(required=True)
    is_heading = fields.Boolean(string='Section Heading')
    unit = fields.Char()
    normal_range = fields.Char(string='Reference Range (text)')
    low = fields.Float(string='Low Limit')
    high = fields.Float(string='High Limit')
    low_female = fields.Float(string='Low (Female)')
    high_female = fields.Float(string='High (Female)')
    method = fields.Char()
    default_value = fields.Char()
