from odoo import fields, models


class HmsDepartment(models.Model):
    _name = 'hms.department'
    _description = 'Hospital Department'
    _parent_store = True
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    code = fields.Char()
    sequence = fields.Integer(default=10)
    department_type = fields.Selection([
        ('clinical', 'Clinical'),
        ('diagnostic', 'Diagnostic / Lab'),
        ('ward', 'Ward / Nursing'),
        ('support', 'Support / Admin'),
    ], default='clinical', required=True)
    parent_id = fields.Many2one('hms.department', string='Parent Department', index=True, ondelete='restrict')
    parent_path = fields.Char(index=True)
    child_ids = fields.One2many('hms.department', 'parent_id', string='Sub Departments')
    head_doctor_id = fields.Many2one('hms.doctor', string='Head of Department')
    location_id = fields.Many2one('stock.location', string='Store Location',
                                  help='Stock location used for this department\'s requisitions.')
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)
    color = fields.Integer()

    _name_uniq = models.Constraint('UNIQUE(name, company_id)', 'Department name must be unique.')
