"""Dental master data: teeth, chart findings (conditions), procedures and allergies."""
from odoo import api, fields, models

SURFACES = [
    ('M', 'Mesial'),
    ('O', 'Occlusal / Incisal'),
    ('D', 'Distal'),
    ('B', 'Buccal / Labial'),
    ('L', 'Lingual / Palatal'),
]
SURFACE_CODES = [s[0] for s in SURFACES]

TOOTH_TYPES = [
    ('incisor', 'Incisor'),
    ('canine', 'Canine'),
    ('premolar', 'Premolar'),
    ('molar', 'Molar'),
]


def clean_surfaces(value):
    """'dom' / 'D,O,M' -> 'MOD' (fixed order, only valid codes)."""
    value = (value or '').upper()
    return ''.join(code for code in SURFACE_CODES if code in value)


class HmsDentalTooth(models.Model):
    _name = 'hms.dental.tooth'
    _description = 'Tooth'
    _order = 'is_primary, sequence, fdi_number'
    _rec_names_search = ['name', 'fdi_number', 'universal_number']

    name = fields.Char(required=True, translate=True, help='e.g. Upper right first molar')
    fdi_number = fields.Char(string='FDI No.', required=True, help='FDI / ISO 3950 two-digit number, e.g. 16')
    universal_number = fields.Char(string='Universal No.', help='American (ADA) numbering: 1-32, A-T for primary teeth')
    quadrant = fields.Selection([
        ('1', 'Upper Right'), ('2', 'Upper Left'), ('3', 'Lower Left'), ('4', 'Lower Right'),
        ('5', 'Upper Right (Primary)'), ('6', 'Upper Left (Primary)'),
        ('7', 'Lower Left (Primary)'), ('8', 'Lower Right (Primary)'),
    ], required=True)
    jaw = fields.Selection([('upper', 'Upper'), ('lower', 'Lower')], compute='_compute_jaw', store=True)
    tooth_type = fields.Selection(TOOTH_TYPES, required=True)
    is_primary = fields.Boolean(string='Primary (Milk) Tooth', compute='_compute_is_primary', store=True)

    @api.depends('quadrant')
    def _compute_is_primary(self):
        for tooth in self:
            tooth.is_primary = int(tooth.quadrant or 0) >= 5
    image = fields.Image(max_width=256, max_height=256, help='Optional picture shown in the tooth configuration.')
    sequence = fields.Integer(default=10, help='Position on the chart, from the patient\'s right to left.')
    active = fields.Boolean(default=True)

    _fdi_uniq = models.Constraint('unique(fdi_number)', 'Each FDI tooth number can be used only once.')

    @api.depends('quadrant')
    def _compute_jaw(self):
        for tooth in self:
            tooth.jaw = 'upper' if tooth.quadrant in ('1', '2', '5', '6') else 'lower'

    @api.depends('name', 'fdi_number')
    def _compute_display_name(self):
        for tooth in self:
            tooth.display_name = f"{tooth.fdi_number} - {tooth.name}" if tooth.fdi_number else tooth.name


class HmsDentalCondition(models.Model):
    """What the dentist sees on a tooth (caries, missing, filling, crown...). Shown on the chart."""
    _name = 'hms.dental.condition'
    _description = 'Dental Finding / Tooth Condition'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    code = fields.Char(help='Short code shown on the chart, e.g. C, MIS, F')
    color = fields.Char(default='#d9534f', help='Colour on the chart (hex, e.g. #d9534f).')
    chart_style = fields.Selection([
        ('fill', 'Colour the selected surfaces'),
        ('whole', 'Colour the whole tooth'),
        ('cross', 'Cross out the tooth (missing / extracted)'),
        ('ring', 'Ring around the tooth (crown / bridge / implant)'),
    ], default='fill', required=True)
    is_pathology = fields.Boolean(string='Needs Treatment', default=True,
                                  help='Problem found by the dentist (shown as "to treat"). '
                                       'Uncheck for existing work such as fillings or crowns.')
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)


class HmsDentalProcedure(models.Model):
    _name = 'hms.dental.procedure'
    _description = 'Dental Procedure / Treatment'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    code = fields.Char()
    category = fields.Selection([
        ('diagnostic', 'Diagnostic'),
        ('preventive', 'Preventive'),
        ('restorative', 'Restorative'),
        ('endodontic', 'Endodontic'),
        ('periodontic', 'Periodontic'),
        ('prosthodontic', 'Prosthodontic'),
        ('orthodontic', 'Orthodontic'),
        ('surgery', 'Oral Surgery'),
        ('cosmetic', 'Cosmetic'),
        ('pediatric', 'Pediatric'),
        ('other', 'Other'),
    ], default='restorative', required=True)
    product_id = fields.Many2one('product.product', string='Billing Item', required=True,
                                 domain=[('type', '=', 'service')],
                                 help='Service item used on the hospital bill.')
    price = fields.Float(related='product_id.lst_price', readonly=False, string='Price')
    scope = fields.Selection([
        ('tooth', 'Per tooth'),
        ('surface', 'Per tooth, with surfaces'),
        ('mouth', 'Whole mouth / not tooth specific'),
    ], default='tooth', required=True,
        help='Per tooth: one treatment line for every selected tooth. '
             'Whole mouth: one line, no tooth needed (e.g. scaling, OPG).')
    sessions = fields.Integer(string='Usual Sessions', default=1)
    duration = fields.Float(string='Duration (hours)', default=0.5)
    result_condition_id = fields.Many2one(
        'hms.dental.condition', string='Chart Result',
        help='Finding written on the chart when this treatment is done, e.g. Extraction -> Missing.')
    color = fields.Char(default='#0d6efd', help='Colour of planned treatments on the chart.')
    description = fields.Text(help='Explanation printed on the treatment plan for the patient.')
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)

    @api.depends('name', 'code')
    def _compute_display_name(self):
        for proc in self:
            proc.display_name = f"[{proc.code}] {proc.name}" if proc.code else proc.name


class HmsAllergy(models.Model):
    _name = 'hms.allergy'
    _description = 'Allergy'
    _order = 'name'

    name = fields.Char(required=True, translate=True)
    allergy_type = fields.Selection([
        ('drug', 'Drug'), ('material', 'Material (latex, metal...)'), ('food', 'Food'), ('other', 'Other'),
    ], default='drug', required=True)
    active = fields.Boolean(default=True)

    _name_uniq = models.Constraint('unique(name)', 'This allergy already exists.')
