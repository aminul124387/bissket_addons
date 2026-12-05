"""Supporting services: insurance, store requisition, optics, laundry & linen."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .hms_common import SERVICE_CATEGORIES


# ---------------------------------------------------------------------------
# Insurance
# ---------------------------------------------------------------------------
class HmsInsurancePlan(models.Model):
    _name = 'hms.insurance.plan'
    _description = 'Insurance Plan'

    name = fields.Char(required=True)
    insurance_company_id = fields.Many2one('res.partner', required=True, domain=[('is_insurance_company', '=', True)])
    coverage_ids = fields.One2many('hms.insurance.coverage', 'plan_id', string='Coverage')
    max_per_bill = fields.Float(string='Max Cover per Bill', help='0 = no limit')
    notes = fields.Text()
    active = fields.Boolean(default=True)

    def _coverage_percent(self, category):
        self.ensure_one()
        line = self.coverage_ids.filtered(lambda c: c.category == category)[:1] or \
            self.coverage_ids.filtered(lambda c: not c.category)[:1]
        return line.percent if line else 0.0


class HmsInsuranceCoverage(models.Model):
    _name = 'hms.insurance.coverage'
    _description = 'Insurance Coverage'

    plan_id = fields.Many2one('hms.insurance.plan', required=True, ondelete='cascade')
    category = fields.Selection(SERVICE_CATEGORIES, help='Empty = all categories')
    percent = fields.Float(string='Covered %', required=True)

    @api.constrains('percent')
    def _check_percent(self):
        for line in self:
            if not 0 <= line.percent <= 100:
                raise ValidationError(_('Coverage must be between 0 and 100%.'))


class HmsInsurancePolicy(models.Model):
    _name = 'hms.insurance.policy'
    _description = 'Patient Insurance Policy'

    patient_id = fields.Many2one('hms.patient', required=True, ondelete='cascade')
    plan_id = fields.Many2one('hms.insurance.plan', required=True)
    policy_no = fields.Char(required=True)
    member_name = fields.Char()
    date_from = fields.Date()
    date_to = fields.Date()
    is_valid = fields.Boolean(compute='_compute_valid')

    def _compute_valid(self):
        today = fields.Date.context_today(self)
        for pol in self:
            pol.is_valid = (not pol.date_from or pol.date_from <= today) and (not pol.date_to or pol.date_to >= today)

    @api.depends('plan_id', 'policy_no')
    def _compute_display_name(self):
        for pol in self:
            pol.display_name = f"{pol.plan_id.name or ''} / {pol.policy_no or ''}"


# ---------------------------------------------------------------------------
# Store requisition (department -> internal transfer)
# ---------------------------------------------------------------------------
class HmsRequisition(models.Model):
    _name = 'hms.requisition'
    _description = 'Department Store Requisition'
    _inherit = ['mail.thread']
    _order = 'id desc'

    name = fields.Char(readonly=True, copy=False, default='New')
    department_id = fields.Many2one('hms.department', required=True)
    requested_by = fields.Many2one('res.users', default=lambda self: self.env.user, readonly=True)
    date = fields.Datetime(default=fields.Datetime.now)
    line_ids = fields.One2many('hms.requisition.line', 'requisition_id', copy=True)
    approved_by = fields.Many2one('res.users', readonly=True, copy=False)
    picking_id = fields.Many2one('stock.picking', readonly=True, copy=False)
    note = fields.Text()
    state = fields.Selection([('draft', 'Draft'), ('submitted', 'Submitted'), ('approved', 'Approved'),
                              ('issued', 'Issued'), ('rejected', 'Rejected')], default='draft', tracking=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('hms.requisition') or 'New'
        return super().create(vals_list)

    def action_submit(self):
        for req in self:
            if not req.line_ids:
                raise UserError(_('Add items to request.'))
            req.state = 'submitted'
        return True

    def action_approve(self):
        if not self.env.user.has_group('general_hospital_v_03.group_hms_manager') and \
                not self.env.user.has_group('stock.group_stock_manager'):
            raise UserError(_('Only store or hospital managers can approve requisitions.'))
        self.filtered(lambda r: r.state == 'submitted').write({'state': 'approved', 'approved_by': self.env.user.id})
        return True

    def action_reject(self):
        self.filtered(lambda r: r.state in ('submitted', 'approved')).write({'state': 'rejected'})
        return True

    def action_issue(self):
        for req in self:
            if req.state != 'approved':
                raise UserError(_('Approve the requisition first.'))
            dest = req.department_id.location_id
            if not dest:
                raise UserError(_('Set a store location on department %s.', req.department_id.name))
            warehouse = self.env['hms.stock.helper']._warehouse(self.env.company)
            src = warehouse.lot_stock_id
            picking = self.env['stock.picking'].sudo().create({
                'picking_type_id': warehouse.int_type_id.id, 'location_id': src.id, 'location_dest_id': dest.id,
                'origin': req.name,
                'move_ids': [(0, 0, {'product_id': l.product_id.id, 'product_uom_qty': l.quantity,
                                     'product_uom': l.product_id.uom_id.id, 'location_id': src.id,
                                     'location_dest_id': dest.id}) for l in req.line_ids],
            })
            picking.action_confirm()
            for move in picking.move_ids:
                line = req.line_ids.filtered(lambda l: l.product_id == move.product_id)[:1]
                move.quantity = line.issued_qty or move.product_uom_qty
                move.picked = True
            picking.with_context(skip_backorder=True, skip_sms=True).button_validate()
            req.write({'picking_id': picking.id, 'state': 'issued'})
        return True


class HmsRequisitionLine(models.Model):
    _name = 'hms.requisition.line'
    _description = 'Requisition Line'

    requisition_id = fields.Many2one('hms.requisition', required=True, ondelete='cascade')
    product_id = fields.Many2one('product.product', required=True)
    quantity = fields.Float(default=1.0, required=True)
    issued_qty = fields.Float()
    uom_id = fields.Many2one(related='product_id.uom_id')
    available_qty = fields.Float(related='product_id.qty_available')


# ---------------------------------------------------------------------------
# Optics
# ---------------------------------------------------------------------------
class HmsOpticPrescription(models.Model):
    _name = 'hms.optic.prescription'
    _description = 'Eye / Spectacle Prescription'
    _order = 'id desc'

    name = fields.Char(readonly=True, copy=False, default='New')
    patient_id = fields.Many2one('hms.patient', required=True)
    doctor_id = fields.Many2one('hms.doctor')
    date = fields.Date(default=fields.Date.context_today)
    re_sph = fields.Char(string='RE SPH')
    re_cyl = fields.Char(string='RE CYL')
    re_axis = fields.Char(string='RE AXIS')
    re_add = fields.Char(string='RE ADD')
    re_va = fields.Char(string='RE VA')
    le_sph = fields.Char(string='LE SPH')
    le_cyl = fields.Char(string='LE CYL')
    le_axis = fields.Char(string='LE AXIS')
    le_add = fields.Char(string='LE ADD')
    le_va = fields.Char(string='LE VA')
    pd = fields.Char(string='PD')
    lens_type = fields.Selection([('single', 'Single Vision'), ('bifocal', 'Bifocal'), ('progressive', 'Progressive'),
                                  ('contact', 'Contact Lens')])
    lens_coating = fields.Char()
    frame = fields.Char()
    delivery_date = fields.Date()
    bill_ids = fields.One2many('hms.bill', 'optic_prescription_id')
    state = fields.Selection([('draft', 'Draft'), ('ordered', 'Ordered'), ('ready', 'Ready'),
                              ('delivered', 'Delivered')], default='draft')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('hms.optic.prescription') or 'New'
        return super().create(vals_list)

    def action_create_bill(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'hms.bill', 'view_mode': 'form',
                'context': {'default_bill_type': 'optic', 'default_patient_id': self.patient_id.id,
                            'default_optic_prescription_id': self.id, 'default_doctor_id': self.doctor_id.id}}

    def action_ordered(self):
        self.write({'state': 'ordered'})

    def action_ready(self):
        self.write({'state': 'ready'})

    def action_delivered(self):
        self.write({'state': 'delivered'})


# ---------------------------------------------------------------------------
# Laundry & linen
# ---------------------------------------------------------------------------
class HmsLinenItem(models.Model):
    _name = 'hms.linen.item'
    _description = 'Linen Item'

    name = fields.Char(required=True)
    total_qty = fields.Integer(string='Total Stock', compute='_compute_qty')
    in_store = fields.Integer(compute='_compute_qty')
    in_wards = fields.Integer(compute='_compute_qty')
    in_laundry = fields.Integer(compute='_compute_qty')
    damaged = fields.Integer(compute='_compute_qty')
    par_level = fields.Integer(help='Minimum clean stock to keep in store.')
    move_ids = fields.One2many('hms.linen.move', 'item_id')
    active = fields.Boolean(default=True)

    # (store, wards, laundry, damaged) deltas per movement type
    EFFECT = {
        'purchase': (1, 0, 0, 0),
        'issue': (-1, 1, 0, 0),
        'collect_dirty': (0, -1, 1, 0),
        'receive_clean': (1, 0, -1, 0),
        'damage': (-1, 0, 0, 1),
        'write_off': (0, 0, 0, -1),
    }

    @api.depends('move_ids.qty', 'move_ids.move_type', 'move_ids.state')
    def _compute_qty(self):
        for item in self:
            store = wards = laundry = damaged = 0
            for mv in item.move_ids.filtered(lambda m: m.state == 'done'):
                s, w, l, d = self.EFFECT[mv.move_type]
                store += s * mv.qty
                wards += w * mv.qty
                laundry += l * mv.qty
                damaged += d * mv.qty
            item.in_store, item.in_wards, item.in_laundry, item.damaged = store, wards, laundry, damaged
            item.total_qty = store + wards + laundry


class HmsLinenMove(models.Model):
    _name = 'hms.linen.move'
    _description = 'Linen Movement'
    _order = 'date desc, id desc'

    date = fields.Datetime(default=fields.Datetime.now, required=True)
    item_id = fields.Many2one('hms.linen.item', required=True)
    ward_id = fields.Many2one('hms.ward')
    move_type = fields.Selection([('purchase', 'New Stock'), ('issue', 'Issue to Ward'),
                                  ('collect_dirty', 'Send to Laundry'), ('receive_clean', 'Receive from Laundry'),
                                  ('damage', 'Damaged / Lost'), ('write_off', 'Write Off')],
                                 required=True, default='issue')
    qty = fields.Integer(required=True, default=1)
    user_id = fields.Many2one('res.users', default=lambda self: self.env.user)
    state = fields.Selection([('draft', 'Draft'), ('done', 'Done')], default='draft')
    note = fields.Char()

    def action_done(self):
        for mv in self.filtered(lambda m: m.state == 'draft'):
            if mv.qty <= 0:
                raise UserError(_('Quantity must be positive.'))
            s, w, l, d = self.env['hms.linen.item'].EFFECT[mv.move_type]
            item = mv.item_id
            if (s < 0 and item.in_store < mv.qty) or (w < 0 and item.in_wards < mv.qty) or \
                    (l < 0 and item.in_laundry < mv.qty) or (d < 0 and item.damaged < mv.qty):
                raise UserError(_('Not enough %s at the source for this movement.', item.name))
            mv.state = 'done'
        return True
