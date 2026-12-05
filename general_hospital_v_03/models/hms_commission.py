from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .hms_common import SERVICE_CATEGORIES


class HmsCommissionRule(models.Model):
    """Commission % or fixed amount a doctor or broker earns per service category.

    The most specific rule wins: product > department > category > catch-all.
    """
    _name = 'hms.commission.rule'
    _description = 'Commission Rule'
    _order = 'sequence, id'

    sequence = fields.Integer(default=10)
    doctor_id = fields.Many2one('hms.doctor', ondelete='cascade', index=True)
    broker_id = fields.Many2one('hms.broker', ondelete='cascade', index=True)
    role = fields.Selection([('referral', 'Referring'), ('consultant', 'Consultant / Attending')],
                            default='referral', required=True,
                            help='Referring: earned when the doctor refers the patient. '
                                 'Consultant: share of fees for services the doctor gives (OPD, IPD visit).')
    category = fields.Selection(SERVICE_CATEGORIES, help='Empty = all categories')
    department_id = fields.Many2one('hms.department')
    product_id = fields.Many2one('product.product', string='Specific Service')
    compute_type = fields.Selection([('percent', 'Percentage'), ('fixed', 'Fixed per Unit')],
                                    default='percent', required=True)
    value = fields.Float(required=True)
    base = fields.Selection([('gross', 'Gross Price'), ('net', 'Net after Discount')], default='net', required=True,
                            help='Net: discount given on the bill reduces the commission.')
    max_amount = fields.Float(string='Max per Line', help='0 = no limit')
    date_from = fields.Date(string='Valid From (MOU)')
    date_to = fields.Date(string='Valid To (MOU)')
    active = fields.Boolean(default=True)

    @api.constrains('doctor_id', 'broker_id', 'value', 'compute_type')
    def _check_owner(self):
        for rule in self:
            if bool(rule.doctor_id) == bool(rule.broker_id):
                raise ValidationError(_('A commission rule belongs to exactly one doctor or one broker.'))
            if rule.value < 0 or (rule.compute_type == 'percent' and rule.value > 100):
                raise ValidationError(_('Commission percentage must be between 0 and 100.'))

    def _specificity(self):
        self.ensure_one()
        return (3 if self.product_id else 0) + (2 if self.department_id else 0) + (1 if self.category else 0)

    @api.model
    def _find_rule(self, rules, role, line_vals, date):
        candidates = rules.filtered(lambda r: r.active and (role is None or r.role == role)
                                    and (not r.category or r.category == line_vals['category'])
                                    and (not r.department_id or r.department_id.id == line_vals.get('department_id'))
                                    and (not r.product_id or r.product_id.id == line_vals.get('product_id'))
                                    and (not r.date_from or r.date_from <= date)
                                    and (not r.date_to or r.date_to >= date))
        return candidates.sorted(lambda r: (-r._specificity(), r.sequence))[:1]

    def _compute_amount(self, gross, net, qty):
        self.ensure_one()
        if self.compute_type == 'fixed':
            amount = self.value * qty
        else:
            amount = (gross if self.base == 'gross' else net) * self.value / 100.0
        if self.max_amount:
            amount = min(amount, self.max_amount)
        return max(amount, 0.0)


class HmsCommission(models.Model):
    _name = 'hms.commission'
    _description = 'Doctor / Broker Commission'
    _order = 'date desc, id desc'

    date = fields.Date(required=True, default=fields.Date.context_today, index=True)
    partner_id = fields.Many2one('res.partner', string='Beneficiary', required=True, index=True)
    beneficiary_type = fields.Selection([('doctor', 'Doctor'), ('broker', 'Broker')], required=True)
    doctor_id = fields.Many2one('hms.doctor')
    broker_id = fields.Many2one('hms.broker')
    role = fields.Selection([('referral', 'Referring'), ('consultant', 'Consultant')])
    bill_id = fields.Many2one('hms.bill', ondelete='cascade', index=True)
    bill_line_id = fields.Many2one('hms.bill.line', ondelete='cascade')
    patient_id = fields.Many2one('hms.patient', related='bill_id.patient_id', store=True)
    bill_type = fields.Selection(related='bill_id.bill_type', store=True)
    product_id = fields.Many2one('product.product', string='Service')
    category = fields.Selection(SERVICE_CATEGORIES)
    department_id = fields.Many2one('hms.department')
    base_amount = fields.Monetary(string='Line Amount')
    rate_display = fields.Char(string='Rate')
    amount = fields.Monetary(string='Commission')
    rule_id = fields.Many2one('hms.commission.rule', ondelete='set null')
    state = fields.Selection([('confirmed', 'Payable'), ('billed', 'Vendor Bill Created'), ('paid', 'Paid'),
                              ('cancelled', 'Cancelled')], default='confirmed', required=True, index=True)
    move_id = fields.Many2one('account.move', string='Vendor Bill', readonly=True)
    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)

    def _sync_paid_state(self):
        for com in self.filtered(lambda c: c.state == 'billed' and c.move_id):
            if com.move_id.payment_state in ('paid', 'in_payment'):
                com.state = 'paid'

    def action_create_vendor_bill(self):
        """Group payable commissions per beneficiary into vendor bills."""
        coms = self.filtered(lambda c: c.state == 'confirmed')
        if not coms:
            raise UserError(_('Select payable (unbilled) commission lines.'))
        company = self.env.company
        account = company.hms_commission_account_id
        if not account:
            raise UserError(_('Set the Commission Expense Account in Hospital settings.'))
        moves = self.env['account.move']
        for partner in coms.partner_id:
            plines = coms.filtered(lambda c: c.partner_id == partner)
            move_vals = {
                'move_type': 'in_invoice',
                'partner_id': partner.id,
                'invoice_date': fields.Date.context_today(self),
                'ref': _('Commission %s - %s', min(plines.mapped('date')), max(plines.mapped('date'))),
                'invoice_line_ids': [(0, 0, {
                    'name': self.env._('Commission: %(cat)s', cat=dict(SERVICE_CATEGORIES).get(cat, self.env._('Other'))),
                    'quantity': 1,
                    'price_unit': sum(plines.filtered(lambda c: c.category == cat).mapped('amount')),
                    'account_id': account.id,
                    'tax_ids': [(6, 0, [])],
                }) for cat in set(plines.mapped('category'))],
            }
            if company.hms_commission_journal_id:
                move_vals['journal_id'] = company.hms_commission_journal_id.id
            move = self.env['account.move'].create(move_vals)
            move.action_post()
            plines.write({'state': 'billed', 'move_id': move.id})
            moves |= move
        return {
            'type': 'ir.actions.act_window', 'name': _('Commission Bills'), 'res_model': 'account.move',
            'view_mode': 'list,form', 'domain': [('id', 'in', moves.ids)],
        }


class HmsDiscountCategory(models.Model):
    _name = 'hms.discount.category'
    _description = 'Discount Category'
    _order = 'name'

    name = fields.Char(required=True)
    max_percent = fields.Float(string='Max Discount (%)', default=100.0)
    requires_approval = fields.Boolean(default=True)
    description = fields.Text()
    active = fields.Boolean(default=True)
