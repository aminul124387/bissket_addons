from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .student import FEE_CATEGORIES


class MadrashaFeeType(models.Model):
    _name = 'madrasha.fee.type'
    _description = 'Fee Type / Structure'
    _order = 'category, sequence, name'

    name = fields.Char(required=True, translate=True)
    code = fields.Char()
    sequence = fields.Integer(default=10)
    category = fields.Selection(FEE_CATEGORIES, required=True, default='monthly')
    amount = fields.Monetary(string='Default Amount', required=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    apply_scholarship = fields.Boolean(string='Apply Scholarship',
                                       help="Reduce this fee by the student's scholarship / discount %.")
    product_id = fields.Many2one('product.product', string='Invoice Product', readonly=True, copy=False,
                                 help='Service product used on invoices (created automatically).')
    line_ids = fields.One2many('madrasha.fee.type.line', 'fee_type_id', string='Amount per Class')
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
        """Amount of this fee for a student (or a class): class specific amount, minus scholarship."""
        self.ensure_one()
        klass = student.class_id if student else class_id
        line = self.line_ids.filtered(lambda l: l.class_id == klass)[:1] if klass else False
        amount = line.amount if line else self.amount
        if student and self.apply_scholarship and student.scholarship_percent:
            amount = amount * (100.0 - min(student.scholarship_percent, 100.0)) / 100.0
        return self.currency_id.round(amount)


class MadrashaFeeTypeLine(models.Model):
    _name = 'madrasha.fee.type.line'
    _description = 'Fee Amount per Class'

    fee_type_id = fields.Many2one('madrasha.fee.type', required=True, ondelete='cascade')
    class_id = fields.Many2one('madrasha.class', string='Class', required=True)
    currency_id = fields.Many2one(related='fee_type_id.currency_id')
    amount = fields.Monetary(required=True)

    _fee_class_uniq = models.Constraint('UNIQUE(fee_type_id, class_id)', 'A class is listed twice on this fee.')


class AccountMove(models.Model):
    _inherit = 'account.move'

    student_id = fields.Many2one('madrasha.student', string='Madrasha Student', index=True, copy=False)
    madrasha_class_id = fields.Many2one('madrasha.class', string='Madrasha Class', index=True, copy=False)
    madrasha_student_type_id = fields.Many2one(related='madrasha_class_id.student_type_id', store=True,
                                               string='Student Type')
    madrasha_fee_category = fields.Selection(FEE_CATEGORIES, string='Madrasha Fee Category', copy=False)
    fee_month = fields.Date(string='Madrasha Fee Month', copy=False)
    madrasha_exam_id = fields.Many2one('madrasha.exam', string='Madrasha Exam', copy=False)

    @api.onchange('student_id')
    def _onchange_student_id(self):
        if self.student_id:
            self.student_id._ensure_partner()
            self.partner_id = self.student_id.partner_id
            self.madrasha_class_id = self.student_id.class_id

    def action_print_money_receipt(self):
        moves = self.filtered(lambda m: m.state == 'posted')
        if not moves:
            raise UserError(_('Only posted invoices have a money receipt.'))
        return self.env.ref('al_ishra_madrasha.action_report_money_receipt').report_action(moves)

    def action_send_madrasha_receipt(self):
        template = self.env.ref('al_ishra_madrasha.mail_template_fee_receipt')
        for move in self.filtered(lambda m: m.state == 'posted' and m.partner_id.email):
            template.send_mail(move.id)
        return True

    def _madrasha_payments(self):
        """Payments reconciled with this invoice, for the money receipt."""
        self.ensure_one()
        return (self.invoice_payments_widget or {}).get('content', [])
