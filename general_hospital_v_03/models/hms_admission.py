from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_is_zero, plaintext2html

from .hms_common import SERVICE_CATEGORIES, WARD_TYPES, PAYMENT_METHODS


class HmsAdmission(models.Model):
    _name = 'hms.admission'
    _description = 'Admission (IPD)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'admission_datetime desc, id desc'

    name = fields.Char(string='Admission No', readonly=True, copy=False, default='New', index=True)
    patient_id = fields.Many2one('hms.patient', required=True, tracking=True, index=True)
    patient_code = fields.Char(related='patient_id.code')
    patient_mobile = fields.Char(related='patient_id.mobile')
    patient_age = fields.Char(related='patient_id.age_display')
    patient_gender = fields.Selection(related='patient_id.gender')
    admission_datetime = fields.Datetime(string='Admitted On', default=fields.Datetime.now, required=True,
                                         tracking=True, index=True)
    discharge_datetime = fields.Datetime(string='Discharge Time', tracking=True, copy=False)
    admission_type = fields.Selection([
        ('general', 'General'),
        ('emergency', 'Emergency'),
        ('surgery', 'Surgery / OT'),
        ('maternity', 'Maternity'),
        ('day_care', 'Day Care'),
    ], default='general', required=True, tracking=True)
    doctor_id = fields.Many2one('hms.doctor', string='Attending Consultant', required=True, tracking=True)
    referred_by_id = fields.Many2one('hms.doctor', string='Referred By (Doctor)', tracking=True)
    broker_id = fields.Many2one('hms.broker', string='Referral / Broker', tracking=True)
    department_id = fields.Many2one('hms.department', tracking=True, index=True)
    corporate_id = fields.Many2one('res.partner', domain=[('is_hms_corporate', '=', True)])
    insurance_policy_id = fields.Many2one('hms.insurance.policy', domain="[('patient_id', '=', patient_id)]")
    package_id = fields.Many2one('hms.package', tracking=True)

    bed_id = fields.Many2one('hms.bed', string='Admit to Bed', domain=[('state', '=', 'available')],
                             help='Bed used when the patient is admitted. Later moves use Transfer.')
    current_bed_id = fields.Many2one('hms.bed', compute='_compute_current_bed', store=True)
    current_ward_type = fields.Selection(WARD_TYPES, compute='_compute_current_bed', store=True)
    allocation_ids = fields.One2many('hms.bed.allocation', 'admission_id', string='Bed History')
    charge_ids = fields.One2many('hms.admission.charge', 'admission_id', string='Charges')
    lab_test_ids = fields.One2many('hms.lab.test', 'admission_id')
    prescription_ids = fields.One2many('hms.prescription', 'admission_id')
    bill_ids = fields.One2many('hms.bill', 'admission_id', string='Bills')
    bill_id = fields.Many2one('hms.bill', string='Final Bill', copy=False, readonly=True)
    payment_ids = fields.One2many('account.payment', 'hms_admission_id', string='Payments')

    # clinical
    chief_complaint = fields.Text()
    provisional_diagnosis = fields.Char()
    final_diagnosis = fields.Char()
    disease_ids = fields.Many2many('hms.disease', string='Diagnoses (ICD)')
    operation_date = fields.Date()
    operation_name = fields.Char()
    treatment = fields.Html(string='Treatment / Course in Hospital')
    discharge_type = fields.Selection([
        ('normal', 'Normal Discharge'), ('lama', 'Left Against Medical Advice'), ('referred', 'Referred'),
        ('absconded', 'Absconded'), ('death', 'Death')], default='normal')
    condition_on_discharge = fields.Char()
    discharge_advice = fields.Html()
    follow_up_date = fields.Date()

    # attendant / guarantor
    attendant_name = fields.Char()
    attendant_relation = fields.Char()
    attendant_phone = fields.Char()
    attendant_nid = fields.Char()
    attendant_address = fields.Char()

    state = fields.Selection([
        ('draft', 'Draft'),
        ('admitted', 'Admitted'),
        ('billing', 'Final Billing'),
        ('discharged', 'Discharged'),
        ('cancelled', 'Cancelled'),
    ], default='draft', tracking=True, index=True, copy=False)

    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    user_id = fields.Many2one('res.users', string='Admitted By', default=lambda self: self.env.user, readonly=True)

    stay_days = fields.Integer(compute='_compute_running')
    icu_days = fields.Integer(string='ICU Days', compute='_compute_running')
    ccu_days = fields.Integer(string='CCU Days', compute='_compute_running')
    amount_bed = fields.Monetary(string='Bed Charges', compute='_compute_running')
    amount_charges = fields.Monetary(string='Service Charges', compute='_compute_running')
    amount_running = fields.Monetary(string='Running Total', compute='_compute_running')
    amount_advance = fields.Monetary(string='Advance Paid', compute='_compute_running')
    amount_balance = fields.Monetary(string='Balance (Advance - Bill)', compute='_compute_running')
    amount_due = fields.Monetary(related='bill_id.amount_due', string='Final Due')

    # revision / cancellation remarks
    revision_no = fields.Integer(string='Revision', readonly=True, copy=False, default=0)
    revision_log_ids = fields.One2many('hms.revision.log', 'admission_id', string='Revisions & Remarks',
                                       domain=[('target', '=', 'admission')])
    cancel_reason_id = fields.Many2one('hms.cancel.reason', string='Cancel Reason', readonly=True, copy=False)
    cancel_remarks = fields.Text(readonly=True, copy=False)
    cancel_date = fields.Datetime(readonly=True, copy=False)
    cancelled_by = fields.Many2one('res.users', readonly=True, copy=False)

    # ------------------------------------------------------------------
    @api.depends('allocation_ids.state', 'allocation_ids.bed_id')
    def _compute_current_bed(self):
        for adm in self:
            alloc = adm.allocation_ids.filtered(lambda a: a.state == 'active')[:1]
            adm.current_bed_id = alloc.bed_id
            adm.current_ward_type = alloc.ward_type or False

    def _stay_end(self):
        self.ensure_one()
        return self.discharge_datetime or fields.Datetime.now()

    @api.depends('state', 'admission_datetime', 'discharge_datetime', 'package_id.price',
                 'allocation_ids.amount', 'allocation_ids.days', 'allocation_ids.ward_type',
                 'charge_ids.state', 'charge_ids.quantity', 'charge_ids.price_unit',
                 'payment_ids.state', 'payment_ids.amount', 'bill_id.amount_due')
    def _compute_running(self):
        Alloc = self.env['hms.bed.allocation']
        for adm in self:
            grace = adm.company_id.hms_bed_grace_hours or 0.0
            adm.stay_days = Alloc._days_between(adm.admission_datetime, adm._stay_end(), grace) \
                if adm.admission_datetime and adm.state != 'draft' else 0
            adm.icu_days = sum(adm.allocation_ids.filtered(lambda a: a._bill_category() == 'icu').mapped('days'))
            adm.ccu_days = sum(adm.allocation_ids.filtered(lambda a: a._bill_category() == 'ccu').mapped('days'))
            adm.amount_bed = sum(adm.allocation_ids.mapped('amount'))
            adm.amount_charges = sum(c._billable_qty() * c.price_unit for c in adm.charge_ids
                                     if c.state != 'cancelled')
            adm.amount_running = adm.amount_bed + adm.amount_charges + (adm.package_id.price or 0.0)
            pays = adm._advance_payments()
            adm.amount_advance = sum(pays.filtered(lambda p: p.payment_type == 'inbound').mapped('amount')) - \
                sum(pays.filtered(lambda p: p.payment_type == 'outbound').mapped('amount'))
            if adm.bill_id and adm.bill_id.state == 'confirmed':
                adm.amount_balance = -adm.bill_id.amount_due + adm._unapplied_advance()
            else:
                adm.amount_balance = adm.amount_advance - adm.amount_running

    def _advance_payments(self):
        """Posted advance and advance-refund payments (not payments of separate bills)."""
        self.ensure_one()
        return self.payment_ids.filtered(
            lambda p: p.state in ('in_process', 'paid') and (p.hms_is_advance or p.hms_is_refund))

    def _unapplied_advance(self):
        """Advance money not yet matched with an invoice (credit left for the patient)."""
        self.ensure_one()
        lines = self._advance_payments().move_id.line_ids.filtered(
            lambda l: l.account_id.account_type == 'asset_receivable' and not l.reconciled)
        return -sum(lines.mapped('amount_residual'))

    # ------------------------------------------------------------------
    @api.onchange('patient_id')
    def _onchange_patient(self):
        if self.patient_id:
            self.corporate_id = self.patient_id.corporate_id
            self.insurance_policy_id = self.patient_id.insurance_policy_ids.filtered(lambda p: p.is_valid)[:1]

    @api.onchange('doctor_id')
    def _onchange_doctor(self):
        if self.doctor_id.department_id:
            self.department_id = self.doctor_id.department_id

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('hms.admission') or 'New'
        return super().create(vals_list)

    @api.ondelete(at_uninstall=False)
    def _unlink_draft_only(self):
        if any(adm.state != 'draft' for adm in self):
            raise UserError(_('Only draft admissions can be deleted.'))

    # ------------------------------------------------------------------
    # workflow
    # ------------------------------------------------------------------
    def action_admit(self):
        for adm in self:
            if adm.state != 'draft':
                raise UserError(_('Admission %s is not in draft.', adm.name))
            other = self.search([('patient_id', '=', adm.patient_id.id), ('state', 'in', ('admitted', 'billing')),
                                 ('id', '!=', adm.id)], limit=1)
            if other:
                raise UserError(_('%(p)s is already admitted in %(a)s.', p=adm.patient_id.name, a=other.name))
            if not adm.bed_id:
                raise UserError(_('Select a bed / cabin to admit the patient.'))
            if adm.bed_id.state != 'available':
                raise UserError(_('Bed %s is not available.', adm.bed_id.display_name))
            adm._allocate_bed(adm.bed_id, adm.admission_datetime)
            products = self.env['product.product'].search([('auto_add_on_admission', '=', True),
                                                           ('sale_ok', '=', True)])
            if products:
                self.env['hms.admission.charge'].create([{
                    'admission_id': adm.id, 'product_id': p.id, 'quantity': 1, 'source': 'auto',
                    'date': adm.admission_datetime,
                } for p in products])
            adm.state = 'admitted'
            adm.message_post(body=_('Patient admitted to %s.', adm.bed_id.display_name))
        return True

    def _allocate_bed(self, bed, start, reason=False):
        self.ensure_one()
        if bed.state not in ('available', 'reserved'):
            raise UserError(_('Bed %s is not available.', bed.display_name))
        free_days = 0
        if self.package_id and self.package_id.included_bed_days:
            used = sum(self.allocation_ids.mapped('free_days'))
            if not self.package_id.ward_type or self.package_id.ward_type == bed.ward_type:
                free_days = max(self.package_id.included_bed_days - used, 0)
        alloc = self.env['hms.bed.allocation'].create({
            'admission_id': self.id, 'bed_id': bed.id, 'ward_type': bed.ward_type,
            'start_datetime': start, 'daily_rate': bed.daily_rate, 'transfer_reason': reason,
            'free_days': free_days, 'currency_id': self.currency_id.id,
        })
        bed.state = 'occupied'
        return alloc

    def _release_bed(self, end, transferred=False):
        self.ensure_one()
        alloc = self.allocation_ids.filtered(lambda a: a.state == 'active')
        for a in alloc:
            a.write({'state': 'closed', 'end_datetime': end, 'transferred_out': transferred})
            # package free days cannot exceed what was actually used in this bed
            if a.free_days and a.free_days > a.days:
                a.free_days = a.days
            a.bed_id.state = 'cleaning' if self.company_id.hms_bed_cleaning else 'available'
        return alloc

    def transfer_bed(self, new_bed, when=None, reason=False):
        """Move the patient: bed <-> cabin <-> ICU <-> CCU <-> HDU etc."""
        self.ensure_one()
        if self.state != 'admitted':
            raise UserError(_('Only admitted patients can be transferred.'))
        if new_bed == self.current_bed_id:
            raise UserError(_('Patient is already in %s.', new_bed.display_name))
        if new_bed.state not in ('available', 'reserved'):
            raise UserError(_('Bed %s is not available.', new_bed.display_name))
        when = when or fields.Datetime.now()
        current = self.allocation_ids.filtered(lambda a: a.state == 'active')[:1]
        if current and when < current.start_datetime:
            raise UserError(_('Transfer time cannot be before the patient entered the current bed.'))
        old = self.current_bed_id
        self._release_bed(when, transferred=True)
        alloc = self._allocate_bed(new_bed, when, reason)
        self.message_post(body=_('Transferred from %(o)s to %(n)s. %(r)s',
                                 o=old.display_name or '-', n=new_bed.display_name, r=reason or ''))
        return alloc

    def action_open_transfer(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Transfer Patient'), 'res_model': 'hms.bed.transfer.wizard',
                'view_mode': 'form', 'target': 'new', 'context': {'default_admission_id': self.id}}

    def action_add_advance(self):
        self.ensure_one()
        if self.state not in ('admitted', 'billing'):
            raise UserError(_('Advance can be taken only for admitted patients.'))
        return {'type': 'ir.actions.act_window', 'name': _('Advance Payment'), 'res_model': 'hms.payment.wizard',
                'view_mode': 'form', 'target': 'new',
                'context': {'default_admission_id': self.id, 'default_amount': max(-self.amount_balance, 0.0)}}

    def _register_advance(self, amount, method, reference=False, date=False):
        self.ensure_one()
        journal = self.env['hms.payment.wizard']._journal_for_method(method, self.company_id)
        payment = self.env['account.payment'].with_context(force_payment_move=True).create({
            'payment_type': 'inbound',
            'partner_type': 'customer',
            'partner_id': self.patient_id.partner_id.id,
            'amount': amount,
            'journal_id': journal.id,
            'date': date or fields.Date.context_today(self),
            'memo': ' / '.join(filter(None, [_('Advance %s', self.name), reference])),
            'hms_admission_id': self.id,
            'hms_patient_id': self.patient_id.id,
            'hms_method': method,
            'hms_reference': reference,
            'hms_is_advance': True,
        })
        payment.action_post()
        if self.bill_id and self.bill_id.state == 'confirmed':
            self._reconcile_advances(self.bill_id)
        self.message_post(body=_('Advance %(p)s of %(a)s received.', p=payment.name, a=amount))
        return payment

    def action_add_investigation(self):
        self.ensure_one()
        if self.state not in ('admitted', 'billing'):
            raise UserError(_('Patient is not admitted.'))
        return {'type': 'ir.actions.act_window', 'name': _('Order Investigation'),
                'res_model': 'hms.investigation.order.wizard', 'view_mode': 'form', 'target': 'new',
                'context': {'default_admission_id': self.id}}

    def _check_cancellable(self):
        for adm in self:
            if adm.state in ('discharged', 'cancelled'):
                raise UserError(_('Admission %s cannot be cancelled.', adm.name))
            if adm.bill_id and adm.bill_id.state == 'confirmed':
                raise UserError(_('Cancel the final bill first.'))
            if adm.amount_advance > 0:
                raise UserError(_('Refund the advance (%s) before cancelling.', adm.amount_advance))

    def action_open_cancel_wizard(self):
        self.ensure_one()
        self._check_cancellable()
        return {'type': 'ir.actions.act_window', 'name': _('Cancel Admission'), 'res_model': 'hms.remark.wizard',
                'view_mode': 'form', 'target': 'new',
                'context': {'default_mode': 'admission_cancel', 'default_admission_id': self.id}}

    def action_open_revise_wizard(self):
        self.ensure_one()
        if self.state not in ('admitted', 'billing'):
            raise UserError(_('Only admitted patients can be revised. Edit a draft admission directly.'))
        if self.bill_id.state == 'confirmed':
            raise UserError(_('The final bill is confirmed. Cancel it before revising the admission.'))
        return {'type': 'ir.actions.act_window', 'name': _('Revise Admission'),
                'res_model': 'hms.admission.revise.wizard', 'view_mode': 'form', 'target': 'new',
                'context': {'default_admission_id': self.id}}

    def action_cancel(self, remarks=False, reason=False):
        self._check_cancellable()
        for adm in self:
            adm._release_bed(fields.Datetime.now())
            adm.charge_ids.filtered(lambda c: c.state != 'cancelled').action_cancel()
            if adm.bill_id and adm.bill_id.state in ('draft', 'to_approve'):
                adm.bill_id.write({'state': 'cancelled'})
            text = self.env['hms.revision.log']._remark_text(reason, remarks)
            adm.write({'state': 'cancelled', 'cancel_reason_id': reason.id if reason else False,
                       'cancel_remarks': remarks or False, 'cancel_date': fields.Datetime.now(),
                       'cancelled_by': self.env.user.id})
            if remarks:
                self.env['hms.revision.log']._record(adm, 'cancel', remarks, reason)
            adm.message_post(body=_('Admission cancelled. Reason: %s', text or '-'))
        return True

    REVISABLE_FIELDS = ['admission_datetime', 'admission_type', 'doctor_id', 'department_id', 'referred_by_id',
                        'broker_id', 'package_id', 'corporate_id', 'insurance_policy_id', 'provisional_diagnosis']

    def _revise(self, vals, remarks, reason=False):
        """Change admission details after admission, keeping a remark with the old -> new values."""
        self.ensure_one()
        if self.state not in ('admitted', 'billing'):
            raise UserError(_('Only admitted patients can be revised.'))
        if self.bill_id.state == 'confirmed':
            raise UserError(_('The final bill is confirmed. Cancel it before revising the admission.'))
        vals = {k: v for k, v in vals.items() if k in self.REVISABLE_FIELDS}
        Log = self.env['hms.revision.log']
        changes = Log._describe_changes(self, vals)
        if not changes:
            raise UserError(_('Nothing was changed. Change at least one detail to revise the admission.'))
        if 'admission_datetime' in vals:
            self._move_admission_time(fields.Datetime.to_datetime(vals['admission_datetime']))
        if 'package_id' in vals and self.allocation_ids:
            package = self.env['hms.package'].browse(vals['package_id'])
            if (self.package_id.included_bed_days or package.included_bed_days) and len(self.allocation_ids) > 1:
                raise UserError(_('The package includes bed days and the patient was already transferred. '
                                  'Change the package before transferring, or cancel and re-admit.'))
        vals['revision_no'] = self.revision_no + 1
        self.write(vals)
        if 'package_id' in vals:
            # free bed days of the (new) package on the first bed
            first = self.allocation_ids.sorted('start_datetime')[:1]
            pkg = self.package_id
            if first and len(self.allocation_ids) == 1:
                first.free_days = pkg.included_bed_days if pkg and (not pkg.ward_type or
                                                                    pkg.ward_type == first.ward_type) else 0
        Log._record(self, 'revise', remarks, reason, changes)
        self.message_post(body=plaintext2html(_('Admission revised (R%(n)s). Reason: %(r)s\n%(c)s', n=self.revision_no,
                                                r=Log._remark_text(reason, remarks), c=changes)))
        if self.state == 'billing' and self.bill_id.state in ('draft', 'to_approve'):
            self.bill_id.write({'state': 'draft'})
            self.action_prepare_bill()
        return True

    def _move_admission_time(self, new_dt):
        self.ensure_one()
        if new_dt > fields.Datetime.now():
            raise UserError(_('Admission time cannot be in the future.'))
        allocs = self.allocation_ids.sorted('start_datetime')
        first = allocs[:1]
        if first:
            limit = first.end_datetime or (allocs[1:2].start_datetime) or self.discharge_datetime
            if limit and new_dt >= limit:
                raise UserError(_('Admission time must be before the patient left the first bed (%s).',
                                  fields.Datetime.context_timestamp(self, limit).strftime('%d/%m/%Y %H:%M')))
            first.start_datetime = new_dt
        self.charge_ids.filtered(lambda c: c.source == 'auto' and c.date == self.admission_datetime).write(
            {'date': new_dt})

    # --- final bill -------------------------------------------------------
    def action_prepare_bill(self):
        self.ensure_one()
        if self.state not in ('admitted', 'billing'):
            raise UserError(_('Patient is not admitted.'))
        if not self.discharge_datetime:
            self.discharge_datetime = fields.Datetime.now()
        bill = self.bill_id
        if bill and bill.state == 'confirmed':
            raise UserError(_('Final bill is already confirmed.'))
        vals = {
            'bill_type': 'admission', 'patient_id': self.patient_id.id, 'doctor_id': self.doctor_id.id,
            'referred_by_id': self.referred_by_id.id, 'broker_id': self.broker_id.id,
            'department_id': self.department_id.id, 'admission_id': self.id, 'corporate_id': self.corporate_id.id,
            'insurance_policy_id': self.insurance_policy_id.id, 'company_id': self.company_id.id,
            'line_ids': [(5, 0, 0)] + [(0, 0, v) for v in self._prepare_bill_lines()],
        }
        if bill:
            bill.write(vals)
        else:
            bill = self.env['hms.bill'].create(vals)
            self.bill_id = bill
        self.state = 'billing'
        return {'type': 'ir.actions.act_window', 'res_model': 'hms.bill', 'view_mode': 'form', 'res_id': bill.id}

    def _prepare_bill_lines(self):
        self.ensure_one()
        lines = []
        seq = 10
        tz_fmt = lambda dt: fields.Datetime.context_timestamp(self, dt).strftime('%d/%m %H:%M') if dt else ''
        end = self._stay_end()
        if self.package_id:
            lines.append({'sequence': seq, 'product_id': self.package_id.product_id.id,
                          'name': _('Package: %s', self.package_id.name), 'quantity': 1,
                          'price_unit': self.package_id.price, 'category': self.package_id.category or 'admission',
                          'department_id': self.department_id.id})
            seq += 1
        for alloc in self.allocation_ids:
            if alloc.state == 'active':
                # charge up to the planned discharge time
                alloc_end = end
            else:
                alloc_end = alloc.end_datetime
            grace = self.company_id.hms_bed_grace_hours or 0.0
            days = self.env['hms.bed.allocation']._days_between(alloc.start_datetime, alloc_end, grace,
                                                                 alloc.transferred_out)
            chargeable = max(days - (alloc.free_days or 0), 0)
            if not chargeable:
                continue
            lines.append({
                'sequence': seq, 'product_id': alloc.bed_id.product_id.id,
                'name': _('%(bed)s (%(s)s - %(e)s) %(d)s day(s)', bed=alloc.bed_id.display_name,
                          s=tz_fmt(alloc.start_datetime), e=tz_fmt(alloc_end), d=chargeable),
                'quantity': chargeable, 'price_unit': alloc.daily_rate, 'category': alloc._bill_category(),
                'department_id': self.department_id.id, 'bed_allocation_id': alloc.id,
            })
            seq += 1
        included = {l.product_id: l.quantity for l in self.package_id.line_ids} if self.package_id else {}
        for charge in self.charge_ids.filtered(lambda c: c.state != 'cancelled').sorted('date'):
            qty = charge._billable_qty()
            covered = min(included.get(charge.product_id, 0.0), qty)
            if covered:
                included[charge.product_id] -= covered
                lines.append({'sequence': seq, 'product_id': charge.product_id.id,
                              'name': _('%s (package)', charge.name), 'quantity': covered, 'price_unit': 0.0,
                              'category': charge.category, 'department_id': charge.department_id.id,
                              'doctor_id': charge.doctor_id.id, 'admission_charge_id': charge.id})
                seq += 1
            if qty - covered > 0:
                lines.append({'sequence': seq, 'product_id': charge.product_id.id, 'name': charge.name,
                              'quantity': qty - covered, 'price_unit': charge.price_unit,
                              'category': charge.category, 'department_id': charge.department_id.id,
                              'doctor_id': charge.doctor_id.id, 'admission_charge_id': charge.id})
                seq += 1
        return lines

    def _reconcile_advances(self, bill):
        """Match the admission advances with the final invoice."""
        self.ensure_one()
        if not bill.move_id or bill.move_id.state != 'posted':
            return
        inv_lines = bill.move_id.line_ids.filtered(
            lambda l: l.account_id.account_type == 'asset_receivable' and not l.reconciled)
        pay_lines = self._advance_payments().filtered(
            lambda p: p.state in ('in_process', 'paid') and p.payment_type == 'inbound').move_id.line_ids.filtered(
            lambda l: l.account_id.account_type == 'asset_receivable' and not l.reconciled)
        if inv_lines and pay_lines:
            before = bill.move_id.amount_residual
            (inv_lines | pay_lines).reconcile()
            bill.amount_advance = (bill.amount_advance or 0.0) + before - bill.move_id.amount_residual

    def action_refund_excess(self):
        self.ensure_one()
        excess = self._unapplied_advance()
        if excess <= 0:
            raise UserError(_('There is no excess advance to refund.'))
        return {'type': 'ir.actions.act_window', 'name': _('Refund Excess Advance'),
                'res_model': 'hms.payment.wizard', 'view_mode': 'form', 'target': 'new',
                'context': {'default_admission_id': self.id, 'default_amount': excess, 'default_is_refund': True}}

    def _refund_advance(self, amount, method, reference=False):
        self.ensure_one()
        excess = self._unapplied_advance()
        if float_compare(amount, excess, precision_rounding=self.currency_id.rounding) > 0:
            raise UserError(_('Only %s of advance is unused.', excess))
        journal = self.env['hms.payment.wizard']._journal_for_method(method, self.company_id)
        payment = self.env['account.payment'].with_context(force_payment_move=True).create({
            'payment_type': 'outbound', 'partner_type': 'customer',
            'partner_id': self.patient_id.partner_id.id, 'amount': amount, 'journal_id': journal.id,
            'date': fields.Date.context_today(self), 'memo': _('Advance refund %s', self.name),
            'hms_admission_id': self.id, 'hms_patient_id': self.patient_id.id, 'hms_method': method,
            'hms_reference': reference, 'hms_is_refund': True,
        })
        payment.action_post()
        lines = (payment | self._advance_payments()).move_id.line_ids.filtered(
            lambda l: l.account_id.account_type == 'asset_receivable' and not l.reconciled)
        if lines.filtered(lambda l: l.balance > 0) and lines.filtered(lambda l: l.balance < 0):
            lines.reconcile()
        return payment

    def action_discharge(self):
        for adm in self:
            if adm.state != 'billing' or not adm.bill_id or adm.bill_id.state != 'confirmed':
                raise UserError(_('Prepare and confirm the final bill before discharge.'))
            rounding = adm.currency_id.rounding
            if not float_is_zero(adm.bill_id.amount_due, precision_rounding=rounding):
                is_manager = self.env.user.has_group('general_hospital_v_03.group_hms_manager')
                if not (adm.company_id.hms_allow_discharge_with_due and is_manager):
                    raise UserError(_('Patient has %s due. Collect it or ask a manager to discharge with due.',
                                      adm.bill_id.amount_due))
                adm.message_post(body=_('Discharged with due %(d)s, approved by %(u)s.',
                                        d=adm.bill_id.amount_due, u=self.env.user.name))
            if adm._unapplied_advance() > rounding:
                raise UserError(_('Refund the unused advance (%s) before discharge.', adm._unapplied_advance()))
            adm._release_bed(adm.discharge_datetime or fields.Datetime.now())
            adm.state = 'discharged'
            adm.message_post(body=_('Patient discharged.'))
        return True

    def action_back_to_admitted(self):
        for adm in self:
            if adm.state != 'billing':
                continue
            if adm.bill_id.state == 'confirmed':
                raise UserError(_('Cancel the confirmed final bill first.'))
            if adm.bill_id:
                adm.bill_id.unlink()
            adm.write({'state': 'admitted', 'discharge_datetime': False})
        return True

    # --- views ------------------------------------------------------------
    def action_view_bill(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'hms.bill', 'view_mode': 'list,form',
                'domain': [('admission_id', '=', self.id)], 'name': _('Bills')}

    def action_view_payments(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'account.payment', 'view_mode': 'list,form',
                'domain': ['|', ('hms_admission_id', '=', self.id), ('hms_bill_id.admission_id', '=', self.id)],
                'name': _('Payments')}

    def action_print_admission(self):
        return self.env.ref('general_hospital_v_03.action_report_admission_form').report_action(self)

    def action_print_discharge(self):
        return self.env.ref('general_hospital_v_03.action_report_discharge_summary').report_action(self)


class HmsAdmissionCharge(models.Model):
    _name = 'hms.admission.charge'
    _description = 'Admission Charge'
    _order = 'date desc, id desc'

    admission_id = fields.Many2one('hms.admission', required=True, ondelete='cascade', index=True)
    patient_id = fields.Many2one(related='admission_id.patient_id', store=True)
    date = fields.Datetime(default=fields.Datetime.now, required=True)
    product_id = fields.Many2one('product.product', required=True, domain=[('sale_ok', '=', True)])
    name = fields.Char(compute='_compute_from_product', store=True, readonly=False, required=True, precompute=True)
    category = fields.Selection(SERVICE_CATEGORIES, compute='_compute_from_product', store=True, readonly=False,
                                required=True, precompute=True)
    department_id = fields.Many2one('hms.department', compute='_compute_from_product', store=True, readonly=False,
                                    precompute=True)
    doctor_id = fields.Many2one('hms.doctor', string='Doctor')
    quantity = fields.Float(default=1.0, required=True)
    price_unit = fields.Float(compute='_compute_from_product', store=True, readonly=False, precompute=True)
    is_daily = fields.Boolean(compute='_compute_from_product', store=True, readonly=False, precompute=True,
                              help='Quantity becomes the number of stay days on the final bill.')
    currency_id = fields.Many2one(related='admission_id.currency_id')
    amount = fields.Monetary(compute='_compute_amount')
    source = fields.Selection([('service', 'Service'), ('investigation', 'Investigation'),
                               ('medicine', 'Medicine'), ('doctor_visit', 'Doctor Visit'),
                               ('procedure', 'Procedure / OT'), ('auto', 'Auto on Admission'),
                               ('blood', 'Blood')], default='service', required=True)
    state = fields.Selection([('active', 'Active'), ('cancelled', 'Cancelled')], default='active', required=True)
    lab_test_ids = fields.One2many('hms.lab.test', 'admission_charge_id')
    picking_id = fields.Many2one('stock.picking', readonly=True, copy=False)
    user_id = fields.Many2one('res.users', default=lambda self: self.env.user, readonly=True)
    note = fields.Char()

    @api.depends('product_id')
    def _compute_from_product(self):
        for charge in self:
            p = charge.product_id
            if not p:
                continue
            charge.name = p.display_name
            charge.price_unit = p.lst_price
            charge.department_id = p.hms_department_id
            charge.category = p.hms_category if p.hms_category and p.hms_category != 'opd' else 'admission'
            charge.is_daily = p.hms_daily_charge

    def _billable_qty(self):
        self.ensure_one()
        if self.is_daily:
            return max(self.admission_id.stay_days, 1)
        return self.quantity

    @api.depends('quantity', 'price_unit', 'is_daily', 'admission_id.stay_days')
    def _compute_amount(self):
        for charge in self:
            charge.amount = charge._billable_qty() * charge.price_unit

    def _check_editable(self):
        for charge in self:
            if charge.admission_id.state not in ('draft', 'admitted', 'billing'):
                raise UserError(_('Charges of admission %s can no longer be changed.', charge.admission_id.name))
            if charge.admission_id.bill_id.state == 'confirmed':
                raise UserError(_('Final bill of %s is confirmed.', charge.admission_id.name))

    @api.model_create_multi
    def create(self, vals_list):
        charges = super().create(vals_list)
        charges._check_editable()
        for charge in charges:
            if charge.quantity <= 0:
                raise ValidationError(_('Quantity must be positive.'))
            if charge.product_id.is_lab_test and not charge.lab_test_ids:
                LabTest = self.env['hms.lab.test']
                for _i in range(int(charge.quantity) or 1):
                    LabTest.create(LabTest._prepare_from_service(
                        charge.product_id, charge.patient_id,
                        doctor=charge.doctor_id or charge.admission_id.doctor_id,
                        admission=charge.admission_id, charge=charge))
            if charge.product_id.is_storable:
                charge.picking_id = self.env['hms.stock.helper'].issue(
                    [(charge.product_id, charge.quantity)], charge.admission_id.company_id,
                    origin=charge.admission_id.name, partner=charge.patient_id.partner_id)
        return charges

    def write(self, vals):
        if set(vals) - {'note', 'doctor_id'}:
            self._check_editable()
        if 'quantity' in vals and any(c.picking_id or c.lab_test_ids for c in self):
            raise UserError(_('Use "Return" to lower the quantity of issued medicine or ordered tests.'))
        return super().write(vals)

    def return_quantity(self, qty, reason=False):
        """Return part of an issued item (e.g. unused medicine): lowers the charge and puts stock back."""
        self.ensure_one()
        self._check_editable()
        if qty <= 0 or qty > self.quantity:
            raise UserError(_('Return quantity must be between 0 and %s.', self.quantity))
        if qty == self.quantity:
            return self.action_cancel()
        if self.lab_test_ids:
            raise UserError(_('Cancel lab orders individually instead of returning quantity.'))
        if self.picking_id:
            self.env['hms.stock.helper'].issue([(self.product_id, qty)], self.admission_id.company_id,
                                               origin=_('Return %s', self.admission_id.name),
                                               partner=self.patient_id.partner_id, return_=True)
        super(HmsAdmissionCharge, self).write({'quantity': self.quantity - qty})
        self.admission_id.message_post(body=_('Returned %(q)s x %(p)s. %(r)s', q=qty, p=self.name, r=reason or ''))
        return True

    def action_cancel(self):
        self._check_editable()
        for charge in self.filtered(lambda c: c.state != 'cancelled'):
            if charge.lab_test_ids.filtered(lambda t: t.state in ('verified', 'delivered')):
                raise UserError(_('Report of %s is already verified.', charge.name))
            charge.lab_test_ids.write({'state': 'cancelled'})
            if charge.picking_id:
                self.env['hms.stock.helper'].issue([(charge.product_id, charge.quantity)],
                                                   charge.admission_id.company_id,
                                                   origin=_('Return %s', charge.admission_id.name),
                                                   partner=charge.patient_id.partner_id, return_=True)
            charge.state = 'cancelled'
        return True

    @api.ondelete(at_uninstall=False)
    def _unlink_check(self):
        for charge in self:
            if charge.lab_test_ids or charge.picking_id:
                raise UserError(_('Cancel the charge "%s" instead of deleting it.', charge.name))


class HmsPackage(models.Model):
    _name = 'hms.package'
    _description = 'Admission Package'

    name = fields.Char(required=True)
    product_id = fields.Many2one('product.product', required=True, string='Package Item',
                                 domain=[('type', '=', 'service')])
    price = fields.Float(required=True)
    category = fields.Selection(SERVICE_CATEGORIES, default='admission')
    included_bed_days = fields.Integer(help='Bed days included in the package price.')
    ward_type = fields.Selection(WARD_TYPES, help='Bed days are free only in this ward type (empty = any).')
    line_ids = fields.One2many('hms.package.line', 'package_id', string='Included Services')
    description = fields.Text()
    active = fields.Boolean(default=True)


class HmsPackageLine(models.Model):
    _name = 'hms.package.line'
    _description = 'Package Included Service'

    package_id = fields.Many2one('hms.package', required=True, ondelete='cascade')
    product_id = fields.Many2one('product.product', required=True)
    quantity = fields.Float(default=1.0)
