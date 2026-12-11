from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.student import FEE_CATEGORIES


class IsmFeeGenerate(models.TransientModel):
    _name = 'ism.fee.generate'
    _description = 'Generate Fee Invoices'

    category = fields.Selection([c for c in FEE_CATEGORIES if c[0] not in ('admission', 'exam', 'certificate')],
                                required=True, default='monthly')
    fee_type_ids = fields.Many2many('ism.fee.type', string='Fees', required=True,
                                    domain="[('category', '=', category)]",
                                    compute='_compute_fee_type_ids', store=True, readonly=False)
    fee_month = fields.Date(string='Fee Month', default=lambda self: fields.Date.context_today(self).replace(day=1))
    invoice_date = fields.Date(default=fields.Date.context_today, required=True)
    class_ids = fields.Many2many('ism.class', string='Classes')
    section_ids = fields.Many2many('ism.section', string='Sections', domain="[('class_id', 'in', class_ids)]")
    student_ids = fields.Many2many('ism.student', string='Students',
                                   help='Leave empty to bill every active student of the selected classes.')
    skip_existing = fields.Boolean(string='Skip Already Billed', default=True,
                                   help='Do not bill a student twice for the same fee and month.')
    post = fields.Boolean(string='Post Invoices', default=True)

    @api.depends('category')
    def _compute_fee_type_ids(self):
        for rec in self:
            rec.fee_type_ids = self.env['ism.fee.type'].search([('category', '=', rec.category)])

    def _get_students(self):
        if self.student_ids:
            return self.student_ids.filtered(lambda s: s.state == 'active')
        domain = [('state', '=', 'active')]
        if self.class_ids:
            domain.append(('class_id', 'in', self.class_ids.ids))
        if self.section_ids:
            domain.append(('section_id', 'in', self.section_ids.ids))
        return self.env['ism.student'].search(domain)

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
                    ('ism_student_id', '=', student.id), ('ism_fee_month', '=', fee_month), ('state', '!=', 'cancel'),
                    ('ism_fee_category', '=', self.category),
                ]).invoice_line_ids.product_id
                fee_types = fee_types.filtered(lambda f: f.product_id not in billed)
            lines = [(f, f._get_amount(student=student)) for f in fee_types]
            moves |= student._create_fee_invoice(lines, self.category, fee_month=fee_month,
                                                 invoice_date=self.invoice_date, post=self.post)
        if not moves:
            raise UserError(_('Every selected student is already billed for this month.'))
        action = self.env['ir.actions.act_window']._for_xml_id('ideal_school_management.action_ism_fee_invoice')
        action['domain'] = [('id', 'in', moves.ids)]
        return action
