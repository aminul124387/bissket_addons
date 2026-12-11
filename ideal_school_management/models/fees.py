from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .student import FEE_CATEGORIES


class IsmFeeType(models.Model):
    _name = 'ism.fee.type'
    _description = 'Fee Type'
    _order = 'category, sequence, name'

    name = fields.Char(required=True, translate=True)
    code = fields.Char()
    sequence = fields.Integer(default=10)
    category = fields.Selection(FEE_CATEGORIES, required=True, default='monthly')
    amount = fields.Monetary(string='Default Amount', required=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    apply_scholarship = fields.Boolean(string='Apply Waiver',
                                       help="Reduce this fee by the student's waiver / scholarship %.")
    product_id = fields.Many2one('product.product', string='Invoice Product', readonly=True, copy=False)
    line_ids = fields.One2many('ism.fee.type.line', 'fee_type_id', string='Amount per Class')
    description = fields.Text()
    active = fields.Boolean(default=True)

    def _get_product(self):
        self.ensure_one()
        if not self.product_id:
            self.sudo().product_id = self.env['product.product'].sudo().create({
                'name': self.name,
                'type': 'service',
                'list_price': self.amount,
                'sale_ok': True,
                'purchase_ok': False,
                'taxes_id': [(5, 0, 0)],
                'default_code': self.code or False,
                'company_id': False,
            })
        return self.product_id

    def _get_amount(self, student=False, class_id=False):
        """Amount for a student (or a class): class specific amount, minus the waiver if it applies."""
        self.ensure_one()
        klass = student.class_id if student else class_id
        line = self.line_ids.filtered(lambda l: l.class_id == klass)[:1] if klass else False
        amount = line.amount if line else self.amount
        if student and self.apply_scholarship and student.scholarship_percent:
            amount = amount * (100.0 - min(student.scholarship_percent, 100.0)) / 100.0
        return self.currency_id.round(amount)


class IsmFeeTypeLine(models.Model):
    _name = 'ism.fee.type.line'
    _description = 'Fee Amount per Class'

    fee_type_id = fields.Many2one('ism.fee.type', required=True, ondelete='cascade')
    class_id = fields.Many2one('ism.class', string='Class', required=True)
    currency_id = fields.Many2one(related='fee_type_id.currency_id')
    amount = fields.Monetary(required=True)

    _fee_class_uniq = models.Constraint('UNIQUE(fee_type_id, class_id)', 'A class is listed twice on this fee.')


class AccountMove(models.Model):
    _inherit = 'account.move'

    ism_student_id = fields.Many2one('ism.student', string='Student', index=True, copy=False)
    ism_class_id = fields.Many2one('ism.class', string='Class', index=True, copy=False)
    ism_section_id = fields.Many2one('ism.section', string='Section', copy=False)
    ism_fee_category = fields.Selection(FEE_CATEGORIES, string='Fee Category', copy=False)
    ism_fee_month = fields.Date(string='Fee Month', copy=False)
    ism_exam_id = fields.Many2one('ism.exam', string='Exam', copy=False)
    ism_admission_id = fields.Many2one('ism.admission', string='Admission', copy=False)

    @api.onchange('ism_student_id')
    def _onchange_ism_student_id(self):
        if self.ism_student_id:
            self.ism_student_id._ensure_partner()
            self.partner_id = self.ism_student_id.partner_id
            self.ism_class_id = self.ism_student_id.class_id
            self.ism_section_id = self.ism_student_id.section_id

    def action_print_money_receipt(self):
        moves = self.filtered(lambda m: m.state == 'posted')
        if not moves:
            raise UserError(_('Only posted invoices have a money receipt.'))
        return self.env.ref('ideal_school_management.action_report_money_receipt').report_action(moves)

    def _ism_payments(self):
        """Payments reconciled with this invoice, for the money receipt."""
        self.ensure_one()
        return (self.invoice_payments_widget or {}).get('content', [])
