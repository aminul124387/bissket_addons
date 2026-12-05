from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.student import FEE_CATEGORIES


class MadrashaFeeGenerate(models.TransientModel):
    _name = 'madrasha.fee.generate'
    _description = 'Generate Fee Invoices'

    category = fields.Selection([c for c in FEE_CATEGORIES if c[0] != 'admission'], required=True,
                                default='monthly')
    fee_type_ids = fields.Many2many('madrasha.fee.type', string='Fees', required=True,
                                    domain="[('category', '=', category)]")
    fee_month = fields.Date(string='Fee Month', default=lambda self: fields.Date.context_today(self).replace(day=1))
    invoice_date = fields.Date(default=fields.Date.context_today, required=True)
    student_type_ids = fields.Many2many('madrasha.student.type', string='Student Types')
    class_ids = fields.Many2many('madrasha.class', string='Classes')
    residential_only = fields.Boolean(string='Residential Students Only')
    student_ids = fields.Many2many('madrasha.student', string='Students',
                                   help='Leave empty to bill every active student of the selected types / classes.')
    skip_existing = fields.Boolean(string='Skip Already Billed', default=True,
                                   help='Do not bill a student twice for the same fee and month.')
    post = fields.Boolean(string='Post Invoices', default=True)

    @api.onchange('category')
    def _onchange_category(self):
        self.fee_type_ids = self.env['madrasha.fee.type'].search([('category', '=', self.category)])
        self.residential_only = self.category == 'hostel'

    def _get_students(self):
        if self.student_ids:
            return self.student_ids.filtered(lambda s: s.state == 'active')
        domain = [('state', '=', 'active')]
        if self.student_type_ids:
            domain.append(('student_type_id', 'in', self.student_type_ids.ids))
        if self.class_ids:
            domain.append(('class_id', 'in', self.class_ids.ids))
        if self.residential_only:
            domain.append(('residential_status', '=', 'residential'))
        return self.env['madrasha.student'].search(domain)

    def action_generate(self):
        self.ensure_one()
        students = self._get_students()
        if not students:
            raise UserError(_('No active student matches the selection.'))
        fee_month = self.fee_month.replace(day=1) if self.fee_month and self.category == 'monthly' else self.fee_month
        Move = self.env['account.move']
        moves = Move
        for student in students:
            fee_types = self.fee_type_ids
            if self.skip_existing and fee_month:
                billed = Move.search([
                    ('student_id', '=', student.id), ('fee_month', '=', fee_month), ('state', '!=', 'cancel'),
                    ('madrasha_fee_category', '=', self.category),
                ]).invoice_line_ids.product_id
                fee_types = fee_types.filtered(lambda f: f.product_id not in billed)
            lines = [(f, f._get_amount(student=student)) for f in fee_types]
            moves |= student._create_fee_invoice(lines, self.category, fee_month=fee_month,
                                                 invoice_date=self.invoice_date, post=self.post)
        if not moves:
            raise UserError(_('Every selected student is already billed for this month.'))
        action = self.env['ir.actions.act_window']._for_xml_id('al_ishra_madrasha.action_madrasha_fee_invoice')
        action['domain'] = [('id', 'in', moves.ids)]
        return action
