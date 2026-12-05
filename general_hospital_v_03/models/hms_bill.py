from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_is_zero

from .hms_common import BILL_TYPES, PAYMENT_METHODS, SERVICE_CATEGORIES

BILL_SEQUENCES = {
    'opd': 'hms.bill.opd',
    'investigation': 'hms.bill.investigation',
    'admission': 'hms.bill.admission',
    'pharmacy': 'hms.bill.pharmacy',
}

# default line category per bill type when the product has none
BILL_TYPE_CATEGORY = {
    'opd': 'opd', 'opd_service': 'other', 'investigation': 'investigation', 'admission': 'admission',
    'pharmacy': 'pharmacy', 'blood': 'blood', 'optic': 'optic', 'ambulance': 'ambulance', 'other': 'other',
}


class HmsBill(models.Model):
    _name = 'hms.bill'
    _description = 'Hospital Bill'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(string='Bill No', readonly=True, copy=False, default='New', index=True)
    bill_type = fields.Selection(BILL_TYPES, required=True, default='investigation', tracking=True, index=True)
    date = fields.Datetime(default=fields.Datetime.now, required=True, index=True)
    patient_id = fields.Many2one('hms.patient', required=True, tracking=True, index=True)
    patient_code = fields.Char(related='patient_id.code')
    patient_mobile = fields.Char(related='patient_id.mobile')
    patient_age = fields.Char(related='patient_id.age_display')
    patient_gender = fields.Selection(related='patient_id.gender')
    doctor_id = fields.Many2one('hms.doctor', string='Consultant', tracking=True,
                                help='Consulting / attending doctor.')
    referred_by_id = fields.Many2one('hms.doctor', string='Referred By (Doctor)', tracking=True)
    broker_id = fields.Many2one('hms.broker', string='Referral / Broker', tracking=True)
    department_id = fields.Many2one('hms.department', index=True)
    admission_id = fields.Many2one('hms.admission', index=True, ondelete='restrict')
    appointment_id = fields.Many2one('hms.appointment', index=True, ondelete='set null')
    corporate_id = fields.Many2one('res.partner', string='Corporate', domain=[('is_hms_corporate', '=', True)])
    insurance_policy_id = fields.Many2one('hms.insurance.policy', domain="[('patient_id', '=', patient_id)]")
    delivery_date = fields.Datetime(string='Report Delivery')
    note = fields.Text()
    line_ids = fields.One2many('hms.bill.line', 'bill_id', string='Lines', copy=True)

    # discount
    discount_category_id = fields.Many2one('hms.discount.category')
    discount_type = fields.Selection([('percent', 'Percentage'), ('fixed', 'Fixed Amount')], default='percent')
    discount_value = fields.Float(string='Discount', tracking=True)
    discount_reason = fields.Char()
    discount_approved_by = fields.Many2one('res.users', readonly=True, copy=False)

    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id, required=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    user_id = fields.Many2one('res.users', string='Billed By', default=lambda self: self.env.user, readonly=True)

    amount_gross = fields.Monetary(compute='_compute_amounts', store=True, string='Gross')
    amount_line_discount = fields.Monetary(compute='_compute_amounts', store=True, string='Contract Discount')
    amount_bill_discount = fields.Monetary(compute='_compute_amounts', store=True, string='Bill Discount')
    amount_discount = fields.Monetary(compute='_compute_amounts', store=True, string='Total Discount')
    amount_net = fields.Monetary(compute='_compute_amounts', store=True, string='Net Total')
    amount_insurance = fields.Monetary(compute='_compute_amounts', store=True, string='Insurance Covers')
    amount_patient = fields.Monetary(compute='_compute_amounts', store=True, string='Patient Payable')
    amount_advance = fields.Monetary(string='Advance Adjusted', readonly=True, copy=False)
    amount_refunded = fields.Monetary(compute='_compute_payment', store=True)
    amount_paid = fields.Monetary(compute='_compute_payment', store=True)
    amount_due = fields.Monetary(compute='_compute_payment', store=True)
    payment_status = fields.Selection([('unpaid', 'Unpaid'), ('partial', 'Partially Paid'), ('paid', 'Paid')],
                                      compute='_compute_payment', store=True)

    state = fields.Selection([
        ('draft', 'Draft'),
        ('to_approve', 'Discount Approval'),
        ('confirmed', 'Confirmed'),
        ('cancelled', 'Cancelled'),
    ], default='draft', tracking=True, index=True, copy=False)

    move_id = fields.Many2one('account.move', string='Invoice', readonly=True, copy=False)
    insurance_move_id = fields.Many2one('account.move', string='Insurance Invoice', readonly=True, copy=False)
    refund_move_ids = fields.Many2many('account.move', 'hms_bill_refund_move_rel', string='Credit Notes',
                                       readonly=True, copy=False)
    payment_ids = fields.One2many('account.payment', 'hms_bill_id', string='Payments')
    commission_ids = fields.One2many('hms.commission', 'bill_id')
    lab_test_ids = fields.One2many('hms.lab.test', 'bill_id')
    picking_ids = fields.Many2many('stock.picking', string='Stock Transfers', copy=False)
    optic_prescription_id = fields.Many2one('hms.optic.prescription', string='Eye Prescription')
    prescription_id = fields.Many2one('hms.prescription', string='Prescription',
                                      domain="[('patient_id', '=', patient_id)]",
                                      help='Load advised investigations or medicines from this prescription.')

    cancel_reason = fields.Text(string='Cancel Remarks', readonly=True, copy=False)
    cancel_reason_id = fields.Many2one('hms.cancel.reason', string='Cancel Reason', readonly=True, copy=False)
    revision_no = fields.Integer(string='Revision', readonly=True, copy=False, default=0)
    revised_from_id = fields.Many2one('hms.bill', string='Revision Of', readonly=True, copy=False, index=True,
                                      ondelete='restrict')
    revision_ids = fields.One2many('hms.bill', 'revised_from_id', string='Revised As', readonly=True)
    revision_log_ids = fields.One2many('hms.revision.log', 'bill_id', string='Revisions & Remarks')
    cancel_date = fields.Datetime(readonly=True, copy=False)
    cancelled_by = fields.Many2one('res.users', readonly=True, copy=False)

    payment_count = fields.Integer(compute='_compute_counts')
    lab_test_count = fields.Integer(compute='_compute_counts')
    lab_sample_ids = fields.One2many('hms.lab.sample', 'bill_id', string='Samples')
    barcode_search = fields.Char(string='Barcode', compute='_compute_barcode_search', search='_search_barcode_search',
                                 help='Find a bill from its own number or any sample / item barcode printed on it')
    commission_total = fields.Monetary(compute='_compute_counts')

    # ------------------------------------------------------------------
    # computes
    # ------------------------------------------------------------------
    @api.depends('line_ids.amount_gross', 'line_ids.amount_after_line_discount', 'line_ids.amount_net',
                 'line_ids.category', 'discount_type', 'discount_value',
                 'insurance_policy_id')
    def _compute_amounts(self):
        for bill in self:
            # cancelled lines stay in the totals: their reversal is tracked through credit notes
            lines = bill.line_ids
            bill.amount_gross = sum(lines.mapped('amount_gross'))
            after = sum(lines.mapped('amount_after_line_discount'))
            bill.amount_line_discount = bill.amount_gross - after
            bill.amount_net = sum(lines.mapped('amount_net'))
            bill.amount_bill_discount = after - bill.amount_net
            bill.amount_discount = bill.amount_gross - bill.amount_net
            bill.amount_insurance = bill._compute_insurance_cover(lines)
            bill.amount_patient = bill.amount_net - bill.amount_insurance

    def _compute_insurance_cover(self, lines):
        self.ensure_one()
        policy = self.insurance_policy_id
        if not policy or not policy.plan_id:
            return 0.0
        cover = sum(line.amount_net * policy.plan_id._coverage_percent(line.category) / 100.0 for line in lines)
        if policy.plan_id.max_per_bill:
            cover = min(cover, policy.plan_id.max_per_bill)
        return self.currency_id.round(cover)

    @api.depends('move_id.amount_residual', 'move_id.state', 'amount_patient', 'state',
                 'refund_move_ids.amount_total', 'refund_move_ids.state')
    def _compute_payment(self):
        for bill in self:
            refunded = sum(bill.refund_move_ids.filtered(lambda m: m.state == 'posted').mapped('amount_total'))
            bill.amount_refunded = refunded
            if bill.state == 'cancelled':
                bill.amount_due = 0.0
                bill.amount_paid = 0.0
                bill.payment_status = 'unpaid'
                continue
            if bill.move_id and bill.move_id.state == 'posted':
                due = bill.move_id.amount_residual
            else:
                due = bill.amount_patient
            bill.amount_due = due
            bill.amount_paid = max(bill.amount_patient - refunded - due, 0.0)
            rounding = bill.currency_id.rounding
            if float_is_zero(due, precision_rounding=rounding) and bill.move_id:
                bill.payment_status = 'paid'
            elif bill.amount_paid > 0:
                bill.payment_status = 'partial'
            else:
                bill.payment_status = 'unpaid'

    def _compute_counts(self):
        for bill in self:
            bill.payment_count = len(bill.payment_ids)
            bill.lab_test_count = len(bill.lab_test_ids)
            bill.commission_total = sum(bill.commission_ids.filtered(lambda c: c.state != 'cancelled').mapped('amount'))

    # ------------------------------------------------------------------
    # onchange
    # ------------------------------------------------------------------
    @api.onchange('patient_id')
    def _onchange_patient(self):
        if self.patient_id:
            self.corporate_id = self.patient_id.corporate_id
            policy = self.patient_id.insurance_policy_ids.filtered(lambda p: p.is_valid)[:1]
            self.insurance_policy_id = policy
            if not self.admission_id and self.patient_id.current_admission_id and self.bill_type == 'investigation':
                self.admission_id = self.patient_id.current_admission_id

    @api.onchange('prescription_id')
    def _onchange_prescription(self):
        presc = self.prescription_id
        if not presc:
            return
        if not self.referred_by_id:
            self.referred_by_id = presc.doctor_id
        existing = self.line_ids.mapped('product_id')
        new_lines = []
        if self.bill_type == 'pharmacy':
            for pl in presc.line_ids.filtered(lambda l: l.product_id not in existing):
                new_lines.append((0, 0, {'product_id': pl.product_id.id, 'quantity': pl.quantity or 1}))
        else:
            for product in presc.investigation_ids - existing:
                new_lines.append((0, 0, {'product_id': product.id}))
        if new_lines:
            self.line_ids = new_lines

    @api.onchange('doctor_id')
    def _onchange_doctor(self):
        if self.doctor_id and self.doctor_id.department_id:
            self.department_id = self.doctor_id.department_id

    @api.onchange('referred_by_id')
    def _onchange_referred_by(self):
        if self.referred_by_id and self.referred_by_id.broker_ids and not self.broker_id:
            self.broker_id = self.referred_by_id.broker_ids[:1]

    # ------------------------------------------------------------------
    # crud
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                code = BILL_SEQUENCES.get(vals.get('bill_type'), 'hms.bill')
                vals['name'] = self.env['ir.sequence'].next_by_code(code) or 'New'
        return super().create(vals_list)

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        if any(bill.state not in ('draft', 'to_approve') for bill in self):
            raise UserError(_('Only draft bills can be deleted. Cancel confirmed bills instead.'))

    @api.constrains('discount_value', 'discount_type')
    def _check_discount_value(self):
        for bill in self:
            if bill.discount_value < 0:
                raise ValidationError(_('Discount cannot be negative.'))
            if bill.discount_type == 'percent' and bill.discount_value > 100:
                raise ValidationError(_('Discount percentage cannot exceed 100%.'))

    # ------------------------------------------------------------------
    # discount control
    # ------------------------------------------------------------------
    def _discount_percent(self):
        self.ensure_one()
        if not self.amount_gross:
            return 0.0
        return self.amount_bill_discount * 100.0 / self.amount_gross

    def _check_discount_rules(self):
        """Hard limits (raise) and soft limit (needs approval). Returns True if approval is needed."""
        self.ensure_one()
        company = self.company_id
        pct = self._discount_percent()
        if not pct:
            return False
        if company.hms_max_discount and float_compare(pct, company.hms_max_discount, 2) > 0:
            raise UserError(_('Discount %(p).2f%% exceeds the hospital maximum of %(m).2f%%.',
                              p=pct, m=company.hms_max_discount))
        if self.referred_by_id and company.hms_doctor_ref_max_discount and \
                float_compare(pct, company.hms_doctor_ref_max_discount, 2) > 0:
            raise UserError(_('Doctor referred bills allow at most %(m).2f%% discount.',
                              m=company.hms_doctor_ref_max_discount))
        if self.discount_category_id and float_compare(pct, self.discount_category_id.max_percent, 2) > 0:
            raise UserError(_('Discount category "%(c)s" allows at most %(m).2f%%.',
                              c=self.discount_category_id.name, m=self.discount_category_id.max_percent))
        if not self.discount_reason and not self.discount_category_id:
            raise UserError(_('Give a discount category or reason.'))
        if self.discount_approved_by:
            return False
        if self.env.user.has_group('general_hospital_v_03.group_hms_manager'):
            self.discount_approved_by = self.env.user
            return False
        limit = self.env.user.hms_discount_limit if self.env.user.hms_discount_limit else company.hms_discount_limit
        needs = float_compare(pct, limit, 2) > 0 or bool(self.discount_category_id.requires_approval)
        return needs

    def action_approve_discount(self):
        if not self.env.user.has_group('general_hospital_v_03.group_hms_manager'):
            raise UserError(_('Only hospital managers can approve discounts.'))
        for bill in self.filtered(lambda b: b.state == 'to_approve'):
            bill.discount_approved_by = self.env.user
            bill.message_post(body=_('Discount of %(a)s approved by %(u)s.',
                                     a=bill.amount_bill_discount, u=self.env.user.name))
            bill.state = 'draft'
            bill.activity_ids.filtered(lambda a: a.res_model == 'hms.bill').action_done()
            bill.action_confirm()
        return True

    def action_reject_discount(self):
        for bill in self.filtered(lambda b: b.state == 'to_approve'):
            bill.write({'state': 'draft', 'discount_value': 0.0})
            bill.message_post(body=_('Discount rejected by %s.', self.env.user.name))
        return True

    # ------------------------------------------------------------------
    # confirmation
    # ------------------------------------------------------------------
    def action_confirm(self):
        for bill in self:
            if bill.state not in ('draft', 'to_approve'):
                raise UserError(_('Bill %s is not in draft.', bill.name))
            if not bill.line_ids:
                raise UserError(_('Add at least one item to bill %s.', bill.name))
            for line in bill.line_ids:
                if line.quantity <= 0 or line.price_unit < 0:
                    raise UserError(_('Quantity must be positive and price cannot be negative (%s).', line.name))
            if bill._check_discount_rules():
                bill.state = 'to_approve'
                bill._notify_discount_approval()
                continue
            bill._create_invoices()
            if bill.revised_from_id:
                bill._apply_revision_credit()
            if bill.admission_id and bill.bill_type == 'admission':
                bill.admission_id._reconcile_advances(bill)
            bill._generate_commissions()
            bill._create_lab_tests()
            bill._issue_stock()
            bill.state = 'confirmed'
            if bill.appointment_id and bill.appointment_id.state == 'draft':
                bill.appointment_id.state = 'confirmed'
        if len(self) == 1 and self.state == 'confirmed' and self.amount_due > 0 \
                and not self.env.context.get('hms_no_payment_wizard'):
            return self.action_register_payment()
        if len(self) == 1 and self.state == 'to_approve':
            return {
                'type': 'ir.actions.client', 'tag': 'display_notification',
                'params': {'title': _('Approval required'), 'type': 'warning', 'sticky': False,
                           'message': _('Discount needs manager approval. The bill was sent for approval.'),
                           'next': {'type': 'ir.actions.act_window_close'}},
            }
        return True

    def _notify_discount_approval(self):
        group = self.env.ref('general_hospital_v_03.group_hms_manager')
        activity_type = self.env.ref('mail.mail_activity_data_todo')
        for bill in self:
            for user in group.user_ids[:5]:
                bill.activity_schedule(activity_type_id=activity_type.id, user_id=user.id,
                                       summary=_('Approve discount on %s', bill.name),
                                       note=_('Discount %(a)s (%(p).2f%%) requested by %(u)s. Reason: %(r)s',
                                              a=bill.amount_bill_discount, p=bill._discount_percent(),
                                              u=self.env.user.name,
                                              r=bill.discount_reason or bill.discount_category_id.name or ''))

    # --- accounting -----------------------------------------------------
    def _income_account(self, move):
        return move.invoice_line_ids.filtered(lambda l: l.display_type == 'product')[:1].account_id \
            or move.journal_id.default_account_id

    def _prepare_invoice_vals(self):
        self.ensure_one()
        vals = {
            'move_type': 'out_invoice',
            'partner_id': self.patient_id.partner_id.id,
            'invoice_date': fields.Date.context_today(self, self.date),
            'invoice_origin': self.name,
            'ref': self.name,
            'hms_bill_id': self.id,
            'currency_id': self.currency_id.id,
            'company_id': self.company_id.id,
            'invoice_line_ids': [],
        }
        if self.company_id.hms_sale_journal_id:
            vals['journal_id'] = self.company_id.hms_sale_journal_id.id
        for line in self.line_ids.filtered(lambda l: l.state != 'cancelled'):
            vals['invoice_line_ids'].append((0, 0, {
                'product_id': line.product_id.id,
                'name': line.name,
                'quantity': line.quantity,
                'price_unit': line.price_unit,
                'discount': line.discount_percent,
                'tax_ids': [(6, 0, [])],
                'hms_bill_line_id': line.id,
            }))
        return vals

    def _create_invoices(self):
        self.ensure_one()
        if self.move_id:
            return
        move = self.env['account.move'].create(self._prepare_invoice_vals())
        extra = []
        income = self._income_account(move)
        if self.amount_bill_discount:
            extra.append((0, 0, {
                'name': _('Discount%s', f" - {self.discount_reason}" if self.discount_reason else ''),
                'quantity': 1, 'price_unit': -self.amount_bill_discount, 'tax_ids': [(6, 0, [])],
                'account_id': (self.company_id.hms_discount_account_id or income).id,
            }))
        if self.amount_insurance:
            extra.append((0, 0, {
                'name': _('Insurance coverage: %s', self.insurance_policy_id.display_name),
                'quantity': 1, 'price_unit': -self.amount_insurance, 'tax_ids': [(6, 0, [])],
                'account_id': income.id,
            }))
        if extra:
            move.write({'invoice_line_ids': extra})
        if float_compare(move.amount_total, self.amount_patient, precision_rounding=self.currency_id.rounding):
            raise UserError(_('Invoice total %(i)s does not match the bill payable %(b)s. Check line prices.',
                              i=move.amount_total, b=self.amount_patient))
        if move.amount_total > 0:
            move.action_post()
        self.move_id = move
        if self.amount_insurance:
            insurer = self.insurance_policy_id.plan_id.insurance_company_id
            ins_move = self.env['account.move'].create({
                'move_type': 'out_invoice',
                'partner_id': insurer.id,
                'invoice_date': fields.Date.context_today(self, self.date),
                'invoice_origin': self.name,
                'ref': _('%(bill)s / Policy %(pol)s', bill=self.name, pol=self.insurance_policy_id.policy_no),
                'hms_bill_id': self.id,
                'journal_id': move.journal_id.id,
                'invoice_line_ids': [(0, 0, {
                    'name': _('Insurance claim for %(p)s, bill %(b)s', p=self.patient_id.name, b=self.name),
                    'quantity': 1, 'price_unit': self.amount_insurance, 'tax_ids': [(6, 0, [])],
                    'account_id': income.id,
                })],
            })
            ins_move.action_post()
            self.insurance_move_id = ins_move

    # --- commission -----------------------------------------------------
    def _commission_vals(self, line, rule, owner, role):
        amount = rule._compute_amount(line.amount_gross, line.amount_net, line.quantity)
        if not amount:
            return False
        is_doctor = owner._name == 'hms.doctor'
        return {
            'date': fields.Date.context_today(self, self.date),
            'partner_id': owner.partner_id.id,
            'beneficiary_type': 'doctor' if is_doctor else 'broker',
            'doctor_id': owner.id if is_doctor else False,
            'broker_id': owner.id if not is_doctor else False,
            'role': role,
            'bill_id': self.id,
            'bill_line_id': line.id,
            'product_id': line.product_id.id,
            'category': line.category,
            'department_id': line.department_id.id,
            'base_amount': line.amount_gross if rule.base == 'gross' else line.amount_net,
            'rate_display': f"{rule.value:g}%" if rule.compute_type == 'percent' else f"{rule.value:g} x {line.quantity:g}",
            'amount': self.currency_id.round(amount),
            'rule_id': rule.id,
            'currency_id': self.currency_id.id,
            'company_id': self.company_id.id,
        }

    def _generate_commissions(self):
        Rule = self.env['hms.commission.rule']
        vals_list = []
        for bill in self:
            date = fields.Date.context_today(bill, bill.date)
            for line in bill.line_ids.filtered(lambda l: l.state != 'cancelled' and l.amount_net > 0):
                lv = {'category': line.category, 'department_id': line.department_id.id,
                      'product_id': line.product_id.id}
                owners = []
                if bill.referred_by_id:
                    owners.append((bill.referred_by_id, 'referral'))
                if bill.broker_id:
                    owners.append((bill.broker_id, 'referral'))
                consultant = line.doctor_id or (bill.doctor_id if bill.bill_type == 'opd' else False)
                if consultant:
                    owners.append((consultant, 'consultant'))
                for owner, role in owners:
                    # broker rules apply whatever their role; doctor rules must match the role
                    rule_role = None if owner._name == 'hms.broker' else role
                    rule = Rule._find_rule(owner.commission_rule_ids, rule_role, lv, date)
                    if rule:
                        vals = bill._commission_vals(line, rule, owner, role)
                        if vals:
                            vals_list.append(vals)
        if vals_list:
            self.env['hms.commission'].sudo().create(vals_list)

    # --- lab --------------------------------------------------------------
    def _create_lab_tests(self):
        LabTest = self.env['hms.lab.test']
        for bill in self:
            for line in bill.line_ids.filtered(lambda l: l.state != 'cancelled' and l.product_id.is_lab_test
                                               and not l.lab_test_ids and not l.admission_charge_id):
                for _i in range(int(line.quantity) or 1):
                    LabTest.create(LabTest._prepare_from_service(
                        line.product_id, bill.patient_id, doctor=bill.referred_by_id or bill.doctor_id,
                        bill_line=line, admission=bill.admission_id))

    # --- stock ------------------------------------------------------------
    def _issue_stock(self):
        for bill in self:
            lines = bill.line_ids.filtered(lambda l: l.state != 'cancelled' and l.product_id.is_storable
                                           and not l.admission_charge_id)
            if lines:
                picking = self.env['hms.stock.helper'].issue(
                    [(l.product_id, l.quantity) for l in lines], bill.company_id, origin=bill.name,
                    partner=bill.patient_id.partner_id)
                if picking:
                    bill.picking_ids = [(4, picking.id)]

    # ------------------------------------------------------------------
    # payments
    # ------------------------------------------------------------------
    def action_register_payment(self):
        self.ensure_one()
        if self.state != 'confirmed':
            raise UserError(_('Confirm the bill first.'))
        if self.amount_due <= 0:
            raise UserError(_('Bill %s has no due amount.', self.name))
        return {
            'type': 'ir.actions.act_window', 'name': _('Collect Payment'), 'res_model': 'hms.payment.wizard',
            'view_mode': 'form', 'target': 'new',
            'context': {'default_bill_id': self.id, 'default_amount': self.amount_due},
        }

    def _register_payment(self, amount, method, reference=False, date=False):
        """Register a patient payment against the bill invoice and return the account.payment."""
        self.ensure_one()
        if not self.move_id or self.move_id.state != 'posted':
            raise UserError(_('Bill %s has no posted invoice.', self.name))
        if float_compare(amount, self.amount_due, precision_rounding=self.currency_id.rounding) > 0:
            raise UserError(_('Amount %(a)s is more than the due %(d)s.', a=amount, d=self.amount_due))
        journal = self.env['hms.payment.wizard']._journal_for_method(method, self.company_id)
        wizard = self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=self.move_id.ids).create({
                'journal_id': journal.id,
                'amount': amount,
                'payment_date': date or fields.Date.context_today(self),
                'communication': ' / '.join(filter(None, [self.name, reference])),
            })
        payments = wizard._create_payments()
        payments.write({'hms_bill_id': self.id, 'hms_method': method, 'hms_reference': reference,
                        'hms_patient_id': self.patient_id.id, 'hms_admission_id': self.admission_id.id})
        self.message_post(body=_('Payment %(p)s of %(a)s received (%(m)s).', p=payments[:1].name, a=amount,
                                 m=dict(PAYMENT_METHODS).get(method)))
        return payments

    def action_view_payments(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Payments'), 'res_model': 'account.payment',
                'view_mode': 'list,form', 'domain': [('hms_bill_id', '=', self.id)]}

    def action_view_invoice(self):
        self.ensure_one()
        moves = self.move_id | self.insurance_move_id | self.refund_move_ids
        return {'type': 'ir.actions.act_window', 'name': _('Journal Entries'), 'res_model': 'account.move',
                'view_mode': 'list,form', 'domain': [('id', 'in', moves.ids)]}

    def _compute_barcode_search(self):
        self.barcode_search = False

    def _search_barcode_search(self, operator, value):
        if operator not in ('ilike', '=', 'like'):
            return [('id', '=', 0)]
        value = (value or '').strip()
        return ['|', '|', '|', ('name', operator, value), ('lab_test_ids.barcode', operator, value),
                ('lab_test_ids.sample_id.barcode', operator, value), ('lab_test_ids.name', operator, value)]

    def _tracking_items(self):
        """Barcoded items of this bill: one per sample container, plus one per order without a sample
        (X-ray, USG, ECG...). Used by the invoice and the stickers."""
        self.ensure_one()
        items = []
        tests = self.lab_test_ids.filtered(lambda t: t.state != 'cancelled').sorted('id')
        for sample in tests.sample_id.filtered(lambda smp: smp.state not in ('cancelled', 'rejected')).sorted('id'):
            stests = tests.filtered(lambda t: t.sample_id == sample)
            items.append({
                'barcode': sample.barcode, 'kind': 'sample', 'record': sample,
                'title': sample.sample_type_id.name, 'container': sample.container or '',
                'tests': stests.mapped('product_id.name'), 'state': dict(sample._fields['state'].selection)[sample.state],
                'copies': max(sample.label_copies or 1, 1), 'patient': sample.patient_id,
                'when': sample.collected_datetime if sample.state != 'pending' else False,
            })
        for test in tests.filtered(lambda t: not t.sample_id):
            items.append({
                'barcode': test.barcode, 'kind': 'item', 'record': test,
                'title': test.department_id.name or test.product_id.name, 'container': '',
                'tests': [test.product_id.name], 'state': dict(test._fields['state'].selection)[test.state],
                'copies': 1, 'patient': test.patient_id, 'when': False,
            })
        return items

    def action_print_stickers(self):
        if not any(bill.lab_test_ids for bill in self):
            raise UserError(_('This bill has no investigation to label.'))
        return self.env.ref('general_hospital_v_03.action_report_bill_stickers').report_action(self)

    def action_view_lab_tests(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Lab Orders'), 'res_model': 'hms.lab.test',
                'view_mode': 'list,form', 'domain': [('bill_id', '=', self.id)]}

    def action_view_commissions(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Commissions'), 'res_model': 'hms.commission',
                'view_mode': 'list,form', 'domain': [('bill_id', '=', self.id)]}

    # ------------------------------------------------------------------
    # cancel / refund
    # ------------------------------------------------------------------
    def action_open_cancel_wizard(self):
        self.ensure_one()
        if self.state == 'cancelled':
            raise UserError(_('Bill is already cancelled.'))
        return {
            'type': 'ir.actions.act_window', 'name': _('Cancel / Refund Bill'), 'res_model': 'hms.bill.cancel.wizard',
            'view_mode': 'form', 'target': 'new', 'context': {'default_bill_id': self.id},
        }

    def _cancel_lines(self, lines, reason, refund_method=False, refund_amount=0.0):
        """Cancel some or all lines of a confirmed bill: credit note, commission clawback, lab/stock reversal."""
        self.ensure_one()
        lines = lines.filtered(lambda l: l.state != 'cancelled')
        if not lines:
            raise UserError(_('Nothing to cancel.'))
        if self.state in ('draft', 'to_approve'):
            if lines == self.line_ids:
                self.write({'state': 'cancelled', 'cancel_reason': reason, 'cancel_date': fields.Datetime.now(),
                            'cancelled_by': self.env.user.id})
            else:
                lines.unlink()
            return self.env['account.payment']
        delivered = lines.lab_test_ids.filtered(lambda t: t.state == 'delivered')
        if delivered:
            raise UserError(_('Reports already delivered for: %s', ', '.join(delivered.mapped('name'))))
        full = (self.line_ids.filtered(lambda l: l.state != 'cancelled') == lines)
        refund_total = self.amount_patient - self.amount_refunded if full else \
            self.currency_id.round(sum(lines.mapped('amount_net')))
        refund_total = min(refund_total, self.amount_patient - self.amount_refunded)
        payments = self.env['account.payment']
        if refund_total > 0 and self.move_id.state == 'posted':
            # free the invoice so the credit note can be reconciled on it
            paid_before = self.amount_paid
            rec_lines = self.move_id.line_ids.filtered(lambda l: l.account_id.account_type == 'asset_receivable')
            counterpart = rec_lines.matched_debit_ids.debit_move_id | rec_lines.matched_credit_ids.credit_move_id
            counterpart = counterpart.filtered(lambda l: l.move_id != self.move_id)
            rec_lines.remove_move_reconcile()
            credit = self.env['account.move'].create({
                'move_type': 'out_refund',
                'partner_id': self.patient_id.partner_id.id,
                'invoice_date': fields.Date.context_today(self),
                'invoice_origin': self.name,
                'ref': _('Cancel %(b)s: %(r)s', b=self.name, r=reason),
                'hms_bill_id': self.id,
                'journal_id': self.move_id.journal_id.id,
                'reversed_entry_id': self.move_id.id,
                'invoice_line_ids': [(0, 0, {
                    'name': _('Cancelled: %s', ', '.join(lines.mapped('name'))) if not full else _('Bill cancelled'),
                    'quantity': 1, 'price_unit': refund_total, 'tax_ids': [(6, 0, [])],
                    'account_id': self._income_account(self.move_id).id,
                })],
            })
            credit.action_post()
            self.refund_move_ids = [(4, credit.id)]
            # reconcile invoice with credit note first, then whatever payments remain
            inv_rec = self.move_id.line_ids.filtered(lambda l: l.account_id.account_type == 'asset_receivable')
            cr_rec = credit.line_ids.filtered(lambda l: l.account_id.account_type == 'asset_receivable')
            self._reconcile_open(inv_rec | cr_rec)
            if counterpart:
                self._reconcile_open(inv_rec | counterpart)
            # money back to the patient
            overpaid = max(paid_before - (self.amount_patient - self.amount_refunded - refund_total), 0.0) \
                if not full else paid_before
            amount_back = min(refund_amount or overpaid, overpaid) if refund_method else 0.0
            if amount_back > 0:
                payments = self._refund_payment(amount_back, refund_method, reason)
        # commission clawback
        for com in self.commission_ids.filtered(lambda c: c.bill_line_id in lines and c.state != 'cancelled'):
            if com.state == 'confirmed':
                com.state = 'cancelled'
            else:
                com.copy({'amount': -com.amount, 'state': 'confirmed', 'move_id': False,
                          'rate_display': _('Reversal')})
        lines.lab_test_ids.filtered(lambda t: t.state != 'cancelled').write({'state': 'cancelled'})
        storable = lines.filtered(lambda l: l.product_id.is_storable and not l.admission_charge_id)
        if storable:
            picking = self.env['hms.stock.helper'].issue(
                [(l.product_id, l.quantity) for l in storable], self.company_id,
                origin=_('Return %s', self.name), partner=self.patient_id.partner_id, return_=True)
            if picking:
                self.picking_ids = [(4, picking.id)]
        lines.write({'state': 'cancelled'})
        vals = {'cancel_reason': reason, 'cancel_date': fields.Datetime.now(), 'cancelled_by': self.env.user.id}
        if full:
            vals['state'] = 'cancelled'
        self.write(vals)
        self.message_post(body=_('%(what)s cancelled. Reason: %(r)s', r=reason,
                                 what=_('Bill') if full else ', '.join(lines.mapped('name'))))
        return payments

    # ------------------------------------------------------------------
    # revision (investigation bills)
    # ------------------------------------------------------------------
    def action_open_revise_wizard(self):
        self.ensure_one()
        self._check_revisable()
        return {'type': 'ir.actions.act_window', 'name': _('Revise Investigation Bill'),
                'res_model': 'hms.bill.revise.wizard', 'view_mode': 'form', 'target': 'new',
                'context': {'default_bill_id': self.id}}

    def _check_revisable(self):
        self.ensure_one()
        if self.bill_type != 'investigation':
            raise UserError(_('Only investigation bills can be revised.'))
        if self.state != 'confirmed':
            raise UserError(_('Only confirmed bills are revised. Edit a draft bill directly.'))
        if self.revision_ids.filtered(lambda b: b.state != 'cancelled'):
            raise UserError(_('Bill %s was already revised. Revise the latest revision.', self.name))
        if self.insurance_move_id:
            raise UserError(_('Insurance bills cannot be revised. Cancel the bill and bill again.'))

    def _revision_root(self):
        bill = self
        while bill.revised_from_id:
            bill = bill.revised_from_id
        return bill

    def _revise(self, remove_lines, add_products, remarks, reason=False, refund_method=False):
        """Replace a confirmed investigation bill by a revised one (BILL-R1, R2 ...).

        Kept items move to the new bill with their lab orders, samples and barcodes (stickers stay valid);
        removed items are cancelled like in a cancellation (credit note, commission reversal, lab cancel);
        money already paid is applied to the new bill and any excess is refunded or kept as patient credit.
        """
        self.ensure_one()
        self._check_revisable()
        Log = self.env['hms.revision.log']
        if not (remarks or '').strip():
            raise UserError(_('Remarks are required to revise a bill.'))
        active = self.line_ids.filtered(lambda l: l.state == 'active')
        remove_lines = remove_lines & active
        keep = active - remove_lines
        if not remove_lines and not add_products:
            raise UserError(_('Remove or add at least one investigation to revise the bill.'))
        if not keep and not add_products:
            raise UserError(_('Nothing would be left on the bill. Cancel the bill instead.'))
        delivered = remove_lines.lab_test_ids.filtered(lambda t: t.state == 'delivered')
        if delivered:
            raise UserError(_('Reports already delivered cannot be removed: %s', ', '.join(delivered.mapped('name'))))
        text = Log._remark_text(reason, remarks)
        number = self.revision_no + 1
        line_vals = []
        for line in keep:
            vals = line.copy_data()[0]
            vals.pop('bill_id', None)
            vals.update(state='active', price_unit=line.price_unit, discount_percent=line.discount_percent,
                        name=line.name)
            line_vals.append((0, 0, vals))
        line_vals += [(0, 0, {'product_id': p.id}) for p in add_products]
        new = self.copy({
            'name': f'{self._revision_root().name}-R{number}',
            'revision_no': number,
            'revised_from_id': self.id,
            'date': fields.Datetime.now(),
            'line_ids': line_vals,
            'discount_approved_by': self.discount_approved_by.id,
            'note': '\n'.join(filter(None, [self.note, _('Revision R%(n)s of %(b)s: %(r)s', n=number,
                                                              b=self.name, r=text)])),
        })
        # kept lab orders (and their samples / barcodes) belong to the new bill now
        new_keep = new.line_ids.sorted('id')[:len(keep)]
        for old_line, new_line in zip(keep.sorted('id'), new_keep):
            old_line.lab_test_ids.write({'bill_line_id': new_line.id})
        moved_tests = new.line_ids.lab_test_ids
        moved_tests.sample_id.filtered(lambda smp: smp.bill_id == self).write({'bill_id': new.id})
        # cancel the old bill: credit note for everything, removed tests are cancelled, money stays as credit
        self._cancel_lines(active, _('Revised as %(b)s. %(r)s', b=new.name, r=text))
        self.cancel_reason_id = reason
        Log._record(self, 'revise', remarks, reason, self._revision_changes(remove_lines, add_products),
                    new_bill_id=new.id)
        new.with_context(hms_no_payment_wizard=True).action_confirm()
        payments = self.env['account.payment']
        if new.state == 'confirmed':
            Log._record(new, 'revise', remarks, reason, self._revision_changes(remove_lines, add_products))
            excess = self._open_credit()
            if excess > 0 and refund_method:
                payments = self._refund_payment(excess, refund_method, _('Revised as %s', new.name))
            elif excess > 0:
                new.message_post(body=_('%s paid on the earlier bill is more than this bill and is kept as patient '
                                        'credit.', excess))
        new.message_post(body=_('Revision R%(n)s of %(b)s. Reason: %(r)s', n=number, b=self.name, r=text))
        return new, payments

    def _revision_changes(self, remove_lines, add_products):
        lines = [_('Removed: %s', ', '.join(remove_lines.mapped('name')))] if remove_lines else []
        if add_products:
            lines.append(_('Added: %s', ', '.join(add_products.mapped('display_name'))))
        return '\n'.join(lines)

    def _revision_chain(self):
        bills = self.env['hms.bill']
        bill = self.revised_from_id
        while bill:
            bills |= bill
            bill = bill.revised_from_id
        return bills

    def _credit_lines(self):
        """Open patient credit (unmatched payments) left on this bill and the bills it revises."""
        bills = self | self._revision_chain()
        moves = bills.payment_ids.move_id | bills.refund_move_ids
        return moves.line_ids.filtered(lambda l: l.account_id.account_type == 'asset_receivable'
                                       and not l.reconciled and l.parent_state == 'posted' and l.balance < 0)

    def _open_credit(self):
        return -sum(self._credit_lines().mapped('amount_residual'))

    def _apply_revision_credit(self):
        """Use the money paid on the revised bill(s) for this bill's invoice."""
        self.ensure_one()
        if not self.move_id or self.move_id.state != 'posted':
            return
        inv = self.move_id.line_ids.filtered(lambda l: l.account_id.account_type == 'asset_receivable'
                                             and not l.reconciled)
        credit = self.revised_from_id._credit_lines()
        if inv and credit:
            self._reconcile_open(inv | credit)

    @api.model
    def _reconcile_open(self, move_lines):
        """Reconcile what is still open, if there is something on both sides."""
        open_lines = move_lines.filtered(lambda l: not l.reconciled)
        if open_lines.filtered(lambda l: l.balance > 0) and open_lines.filtered(lambda l: l.balance < 0):
            open_lines.reconcile()

    def _refund_payment(self, amount, method, reason):
        self.ensure_one()
        journal = self.env['hms.payment.wizard']._journal_for_method(method, self.company_id)
        payment = self.env['account.payment'].with_context(force_payment_move=True).create({
            'payment_type': 'outbound',
            'partner_type': 'customer',
            'partner_id': self.patient_id.partner_id.id,
            'amount': amount,
            'journal_id': journal.id,
            'date': fields.Date.context_today(self),
            'memo': _('Refund %(b)s: %(r)s', b=self.name, r=reason),
            'hms_bill_id': self.id,
            'hms_patient_id': self.patient_id.id,
            'hms_method': method,
            'hms_is_refund': True,
        })
        payment.action_post()
        # reconcile refund with the patient's open credit (overpayment)
        partner_lines = self.env['account.move.line'].search([
            ('partner_id', '=', self.patient_id.partner_id.id),
            ('account_id.account_type', '=', 'asset_receivable'),
            ('reconciled', '=', False), ('parent_state', '=', 'posted'),
            ('move_id', 'in', (payment.move_id | self.payment_ids.move_id | self.refund_move_ids).ids),
        ])
        if len(partner_lines) > 1 and partner_lines.filtered(lambda l: l.balance > 0) and \
                partner_lines.filtered(lambda l: l.balance < 0):
            partner_lines.reconcile()
        return payment

    # ------------------------------------------------------------------
    # printing
    # ------------------------------------------------------------------
    def action_print_bill(self):
        return self.env.ref('general_hospital_v_03.action_report_hms_bill').report_action(self)


class HmsBillLine(models.Model):
    _name = 'hms.bill.line'
    _description = 'Hospital Bill Line'
    _order = 'bill_id, sequence, id'

    bill_id = fields.Many2one('hms.bill', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    product_id = fields.Many2one('product.product', string='Service / Item', required=True,
                                 domain=[('sale_ok', '=', True)])
    name = fields.Char(string='Description', required=True, compute='_compute_from_product', store=True,
                       readonly=False, precompute=True)
    category = fields.Selection(SERVICE_CATEGORIES, compute='_compute_from_product', store=True, readonly=False,
                                precompute=True, required=True)
    department_id = fields.Many2one('hms.department', compute='_compute_from_product', store=True, readonly=False,
                                    precompute=True)
    doctor_id = fields.Many2one('hms.doctor', string='Performed By',
                                help='Consultant doctor who earns the consultant commission for this line.')
    quantity = fields.Float(default=1.0, required=True, digits='Product Unit')
    price_unit = fields.Float(string='Unit Price', compute='_compute_from_product', store=True, readonly=False,
                              precompute=True, digits='Product Price')
    discount_percent = fields.Float(string='Contract Disc. %', compute='_compute_contract_discount', store=True,
                                    readonly=False, precompute=True)
    currency_id = fields.Many2one(related='bill_id.currency_id')
    amount_gross = fields.Monetary(compute='_compute_line_amounts', store=True)
    amount_after_line_discount = fields.Monetary(compute='_compute_line_amounts', store=True)
    amount_bill_discount = fields.Monetary(compute='_compute_bill_discount', store=True)
    amount_net = fields.Monetary(compute='_compute_bill_discount', store=True, string='Net')
    state = fields.Selection([('active', 'Active'), ('cancelled', 'Cancelled')], default='active', required=True)
    lab_test_ids = fields.One2many('hms.lab.test', 'bill_line_id')
    admission_charge_id = fields.Many2one('hms.admission.charge', ondelete='set null')
    bed_allocation_id = fields.Many2one('hms.bed.allocation', ondelete='set null')
    patient_id = fields.Many2one(related='bill_id.patient_id', store=True)
    date = fields.Datetime(related='bill_id.date', store=True)
    bill_state = fields.Selection(related='bill_id.state', string='Bill Status', store=True)
    bill_type = fields.Selection(related='bill_id.bill_type', store=True)

    @api.depends('product_id')
    def _compute_from_product(self):
        for line in self:
            product = line.product_id
            if not product:
                continue
            line.name = product.display_name
            line.price_unit = product.lst_price
            line.department_id = product.hms_department_id or line.bill_id.department_id
            line.category = product.hms_category or BILL_TYPE_CATEGORY.get(line.bill_id.bill_type, 'other')

    @api.depends('category', 'bill_id.corporate_id')
    def _compute_contract_discount(self):
        for line in self:
            corp = line.bill_id.corporate_id
            line.discount_percent = corp._hms_corporate_discount(line.category) if corp and line.category else 0.0

    @api.depends('quantity', 'price_unit', 'discount_percent', 'currency_id')
    def _compute_line_amounts(self):
        for line in self:
            cur = line.currency_id or line.env.company.currency_id
            line.amount_gross = cur.round(line.quantity * line.price_unit)
            line.amount_after_line_discount = cur.round(
                line.quantity * line.price_unit * (1 - (line.discount_percent or 0.0) / 100.0))

    @api.depends('amount_after_line_discount', 'bill_id.discount_type', 'bill_id.discount_value',
                 'bill_id.line_ids.amount_after_line_discount')
    def _compute_bill_discount(self):
        for bill in self.bill_id:
            cur = bill.currency_id
            lines = bill.line_ids.sorted(lambda l: (l.sequence, l.id or 0))
            base = sum(lines.mapped('amount_after_line_discount'))
            if bill.discount_type == 'fixed':
                total_disc = min(bill.discount_value or 0.0, base)
            else:
                total_disc = cur.round(base * (bill.discount_value or 0.0) / 100.0)
            allocated = 0.0
            shares = {}
            for i, line in enumerate(lines):
                if i == len(lines) - 1:
                    share = cur.round(total_disc - allocated)
                else:
                    share = cur.round(total_disc * line.amount_after_line_discount / base) if base else 0.0
                allocated += share
                shares[line] = share
            for line in self.filtered(lambda l: l.bill_id == bill):
                share = shares.get(line, 0.0)
                line.amount_bill_discount = share
                line.amount_net = line.amount_after_line_discount - share
        for line in self.filtered(lambda l: not l.bill_id):
            line.amount_bill_discount = 0.0
            line.amount_net = line.amount_after_line_discount
