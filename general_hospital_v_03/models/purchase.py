from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ResCompanyPurchase(models.Model):
    _inherit = 'res.company'

    hms_purchase_approval = fields.Boolean(string='Purchases Need Hospital Manager Approval', default=True)
    hms_purchase_approval_amount = fields.Monetary(
        string='Approval Needed Above', currency_field='currency_id', default=0.0,
        help='Purchase orders with a total above this amount wait for a hospital manager. 0 = all orders.')


class ResConfigSettingsPurchase(models.TransientModel):
    _inherit = 'res.config.settings'

    hms_purchase_approval = fields.Boolean(related='company_id.hms_purchase_approval', readonly=False)
    hms_purchase_approval_amount = fields.Monetary(related='company_id.hms_purchase_approval_amount',
                                                   readonly=False)


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    hms_requisition_id = fields.Many2one('hms.requisition', string='Requisition', readonly=True, copy=False)
    hms_approved_by = fields.Many2one('res.users', string='Approved By', readonly=True, copy=False)
    hms_needs_approval = fields.Boolean(compute='_compute_hms_needs_approval')

    @api.depends('amount_total', 'company_id.hms_purchase_approval', 'company_id.hms_purchase_approval_amount')
    def _compute_hms_needs_approval(self):
        for po in self:
            po.hms_needs_approval = bool(po.company_id.hms_purchase_approval and
                                         po.amount_total > po.company_id.hms_purchase_approval_amount)

    def _approval_allowed(self):
        self.ensure_one()
        if self.hms_needs_approval:
            return self.env.user.has_group('general_hospital_v_03.group_hms_manager')
        return super()._approval_allowed()

    def button_approve(self, force=False):
        if any(po.hms_needs_approval and po.state == 'to approve' for po in self) and \
                not self.env.user.has_group('general_hospital_v_03.group_hms_manager'):
            raise UserError(_('Only a hospital manager can approve this purchase order.'))
        to_mark = self.filtered(lambda po: po.hms_needs_approval)
        res = super().button_approve(force=force)
        to_mark.filtered(lambda po: po.state == 'purchase').write({'hms_approved_by': self.env.user.id})
        return res

    def button_confirm(self):
        res = super().button_confirm()
        group = self.env.ref('general_hospital_v_03.group_hms_manager')
        todo = self.env.ref('mail.mail_activity_data_todo')
        for po in self.filtered(lambda p: p.state == 'to approve'):
            for user in group.user_ids[:5]:
                po.activity_schedule(activity_type_id=todo.id, user_id=user.id,
                                     summary=_('Approve purchase %s', po.name))
        return res


class HmsRequisitionPurchase(models.Model):
    _inherit = 'hms.requisition'

    purchase_ids = fields.One2many('purchase.order', 'hms_requisition_id', string='Purchase Orders')

    def action_create_rfq(self):
        """Items short in store: raise an RFQ (approval applies when it is confirmed)."""
        self.ensure_one()
        if self.state not in ('submitted', 'approved'):
            raise UserError(_('Submit the requisition first.'))
        short = self.line_ids.filtered(lambda l: l.product_id.qty_available < l.quantity)
        lines = short or self.line_ids
        vendor = lines.product_id.seller_ids[:1].partner_id
        return {
            'type': 'ir.actions.act_window', 'res_model': 'purchase.order', 'view_mode': 'form',
            'context': {
                'default_hms_requisition_id': self.id,
                'default_partner_id': vendor.id,
                'default_origin': self.name,
                'default_order_line': [(0, 0, {
                    'product_id': l.product_id.id,
                    'product_qty': max(l.quantity - max(l.product_id.qty_available, 0), 1) if short else l.quantity,
                }) for l in lines],
            },
        }
