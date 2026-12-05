from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .hms_common import PAYMENT_METHODS


class AccountMove(models.Model):
    _inherit = 'account.move'

    hms_bill_id = fields.Many2one('hms.bill', string='Hospital Bill', index=True, copy=False, readonly=True)
    hms_patient_id = fields.Many2one('hms.patient', related='hms_bill_id.patient_id', store=True)


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    hms_bill_line_id = fields.Many2one('hms.bill.line', index=True, copy=False)


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    hms_bill_id = fields.Many2one('hms.bill', string='Hospital Bill', index=True, copy=False)
    hms_admission_id = fields.Many2one('hms.admission', string='Admission', index=True, copy=False)
    hms_patient_id = fields.Many2one('hms.patient', string='Patient', index=True, copy=False)
    hms_method = fields.Selection(PAYMENT_METHODS, string='Collection Method')
    hms_reference = fields.Char(string='Card / Transaction Ref')
    hms_is_advance = fields.Boolean(string='Admission Advance')
    hms_is_refund = fields.Boolean(string='Patient Refund')
    hms_bill_type = fields.Selection(related='hms_bill_id.bill_type', store=True, string='Bill Type')
    hms_department_id = fields.Many2one('hms.department', compute='_compute_hms_department', store=True)

    @api.depends('hms_bill_id.department_id', 'hms_admission_id.department_id')
    def _compute_hms_department(self):
        for pay in self:
            pay.hms_department_id = pay.hms_bill_id.department_id or pay.hms_admission_id.department_id

    def action_print_money_receipt(self):
        return self.env.ref('general_hospital_v_03.action_report_money_receipt').report_action(self)


class ResUsers(models.Model):
    _inherit = 'res.users'

    hms_discount_limit = fields.Float(string='Hospital Discount Limit (%)',
                                      help='Bill discount this user may give without approval. '
                                           '0 = use the company limit.')


class HmsStockHelper(models.AbstractModel):
    """Issue / return storable items from the pharmacy location in one validated transfer."""
    _name = 'hms.stock.helper'
    _description = 'Hospital Stock Helper'

    @api.model
    def _warehouse(self, company):
        return self.env['stock.warehouse'].sudo().search([('company_id', '=', company.id)], limit=1)

    @api.model
    def issue(self, product_qtys, company, origin, partner=False, return_=False, dest_location=False):
        product_qtys = [(p, q) for p, q in product_qtys if p.is_storable and q > 0]
        if not product_qtys:
            return False
        warehouse = self._warehouse(company)
        if not warehouse:
            raise UserError(_('No warehouse configured for %s.', company.name))
        picking_type = warehouse.out_type_id if not return_ else (warehouse.in_type_id or warehouse.out_type_id)
        stock_loc = company.hms_pharmacy_location_id or warehouse.lot_stock_id
        customer_loc = dest_location or self.env.ref('stock.stock_location_customers')
        src, dst = (customer_loc, stock_loc) if return_ else (stock_loc, customer_loc)
        Picking = self.env['stock.picking'].sudo()
        picking = Picking.create({
            'picking_type_id': picking_type.id,
            'location_id': src.id,
            'location_dest_id': dst.id,
            'partner_id': partner.id if partner else False,
            'origin': origin,
            'company_id': company.id,
            'move_ids': [(0, 0, {
                'product_id': product.id,
                'product_uom_qty': qty,
                'product_uom': product.uom_id.id,
                'location_id': src.id,
                'location_dest_id': dst.id,
                'company_id': company.id,
            }) for product, qty in product_qtys],
        })
        picking.action_confirm()
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        picking.with_context(skip_backorder=True, skip_sms=True, skip_immediate=True).button_validate()
        return picking
