from collections import defaultdict
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.hms_common import PAYMENT_METHODS, SERVICE_CATEGORIES, WARD_TYPES, period_range


class HmsPaymentWizard(models.TransientModel):
    _name = 'hms.payment.wizard'
    _description = 'Collect Payment'

    bill_id = fields.Many2one('hms.bill')
    admission_id = fields.Many2one('hms.admission')
    patient_id = fields.Many2one('hms.patient', compute='_compute_patient')
    is_refund = fields.Boolean()
    method = fields.Selection(PAYMENT_METHODS, default='cash', required=True)
    amount = fields.Monetary(required=True)
    reference = fields.Char(string='Card Last 4 / Trx ID')
    date = fields.Date(default=fields.Date.context_today, required=True)
    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id)
    due_info = fields.Monetary(string='Due', compute='_compute_patient')
    print_receipt = fields.Boolean(default=True, string='Print Money Receipt')

    @api.depends('bill_id', 'admission_id')
    def _compute_patient(self):
        for wiz in self:
            wiz.patient_id = wiz.bill_id.patient_id or wiz.admission_id.patient_id
            wiz.due_info = wiz.bill_id.amount_due if wiz.bill_id else max(-wiz.admission_id.amount_balance, 0.0)

    @api.model
    def _journal_for_method(self, method, company):
        field = {'cash': 'hms_cash_journal_id', 'card': 'hms_card_journal_id', 'mfs': 'hms_mfs_journal_id',
                 'bank': 'hms_bank_journal_id'}[method]
        journal = company[field]
        if not journal:
            jtype = 'cash' if method == 'cash' else 'bank'
            journal = self.env['account.journal'].search([('type', '=', jtype), ('company_id', '=', company.id)],
                                                         limit=1)
        if not journal:
            raise UserError(_('Configure the %s journal in Hospital settings.', dict(PAYMENT_METHODS)[method]))
        return journal

    def action_confirm(self):
        self.ensure_one()
        if self.amount <= 0:
            raise UserError(_('Amount must be positive.'))
        if self.method in ('card', 'mfs') and not self.reference:
            raise UserError(_('Enter the card last 4 digits or the MFS transaction ID.'))
        if self.bill_id:
            payments = self.bill_id._register_payment(self.amount, self.method, self.reference, self.date)
        elif self.is_refund:
            payments = self.admission_id._refund_advance(self.amount, self.method, self.reference)
        else:
            payments = self.admission_id._register_advance(self.amount, self.method, self.reference, self.date)
        if self.print_receipt and payments:
            return self.env.ref('general_hospital_v_03.action_report_money_receipt').report_action(payments)
        return {'type': 'ir.actions.act_window_close'}


class HmsBillCancelWizard(models.TransientModel):
    _name = 'hms.bill.cancel.wizard'
    _description = 'Cancel / Refund Bill'

    bill_id = fields.Many2one('hms.bill', required=True)
    mode = fields.Selection([('full', 'Cancel Whole Bill'), ('lines', 'Cancel Selected Items')], default='full',
                            required=True)
    line_ids = fields.Many2many('hms.bill.line', domain="[('bill_id', '=', bill_id), ('state', '=', 'active')]")
    reason_id = fields.Many2one('hms.cancel.reason', string='Reason',
                                domain=lambda self: self.env['hms.cancel.reason']._domain_for('investigation', 'cancel'))
    reason = fields.Text(string='Remarks', required=True)
    approved_by = fields.Char(string='Approved By')
    refund_method = fields.Selection(PAYMENT_METHODS, string='Refund Paid Money By',
                                     help='Leave empty to keep the paid money as patient credit.')
    amount_paid = fields.Monetary(related='bill_id.amount_paid')
    currency_id = fields.Many2one(related='bill_id.currency_id')

    def action_confirm(self):
        self.ensure_one()
        bill = self.bill_id
        if bill.state == 'confirmed' and not self.env.user.has_group('general_hospital_v_03.group_hms_manager') \
                and bill.date.date() != fields.Date.today():
            raise UserError(_('Only managers can cancel bills of previous days.'))
        lines = bill.line_ids if self.mode == 'full' else self.line_ids
        remarks = self.reason.strip() + (_(' (approved by %s)', self.approved_by) if self.approved_by else '')
        Log = self.env['hms.revision.log']
        lines = lines.filtered(lambda l: l.state != 'cancelled')
        full = lines == bill.line_ids.filtered(lambda l: l.state != 'cancelled')
        changes = False if full else _('Cancelled: %s', ', '.join(lines.mapped('name')))
        tests = lines.lab_test_ids.filtered(lambda t: t.state != 'cancelled')
        payments = bill._cancel_lines(lines, Log._remark_text(self.reason_id, remarks),
                                      refund_method=self.refund_method)
        if bill.exists():
            if full:
                bill.cancel_reason_id = self.reason_id
            Log._record(bill, 'cancel' if full else 'partial_cancel', remarks, self.reason_id, changes)
        tests.write({'cancel_reason_id': self.reason_id.id, 'cancel_remarks': remarks,
                     'cancel_date': fields.Datetime.now(), 'cancelled_by': self.env.user.id})
        if bill.appointment_id and bill.state == 'cancelled':
            bill.appointment_id.state = 'cancelled'
        if payments:
            return self.env.ref('general_hospital_v_03.action_report_money_receipt').report_action(payments)
        return {'type': 'ir.actions.act_window_close'}


class HmsRemarkWizard(models.TransientModel):
    """Cancel an admission or lab orders with a reason and remarks."""
    _name = 'hms.remark.wizard'
    _description = 'Cancel with Remarks'

    mode = fields.Selection([('admission_cancel', 'Cancel Admission'), ('lab_cancel', 'Cancel Investigation')],
                            required=True)
    admission_id = fields.Many2one('hms.admission')
    lab_test_ids = fields.Many2many('hms.lab.test', string='Lab Orders')
    target = fields.Char(compute='_compute_target')
    reason_id = fields.Many2one('hms.cancel.reason', string='Reason', domain="[('applies_to', 'in', ('all', target)), "
                                                                             "('action', 'in', ('both', 'cancel'))]")
    remarks = fields.Text(required=True)
    refund_method = fields.Selection(PAYMENT_METHODS, string='Refund Paid Money By',
                                     help='For billed investigations: leave empty to keep the money as patient credit.')
    billed = fields.Boolean(compute='_compute_target')

    @api.depends('mode', 'lab_test_ids')
    def _compute_target(self):
        for wiz in self:
            wiz.target = 'admission' if wiz.mode == 'admission_cancel' else 'lab'
            wiz.billed = bool(wiz.lab_test_ids.bill_id.filtered(lambda b: b.state == 'confirmed' and b.amount_paid))

    def action_confirm(self):
        self.ensure_one()
        if not (self.remarks or '').strip():
            raise UserError(_('Write the remarks for the cancellation.'))
        if self.mode == 'admission_cancel':
            self.admission_id.action_cancel(remarks=self.remarks.strip(), reason=self.reason_id)
            return {'type': 'ir.actions.act_window_close'}
        payments = self.lab_test_ids._cancel_with_remarks(self.remarks.strip(), self.reason_id,
                                                          refund_method=self.refund_method)
        if payments:
            return self.env.ref('general_hospital_v_03.action_report_money_receipt').report_action(payments)
        return {'type': 'ir.actions.act_window_close'}


class HmsAdmissionReviseWizard(models.TransientModel):
    _name = 'hms.admission.revise.wizard'
    _description = 'Revise Admission'

    admission_id = fields.Many2one('hms.admission', required=True)
    patient_id = fields.Many2one(related='admission_id.patient_id')
    revision_no = fields.Integer(related='admission_id.revision_no')
    admission_datetime = fields.Datetime(string='Admitted On', required=True)
    admission_type = fields.Selection(selection=lambda self: self.env['hms.admission']._fields[
        'admission_type'].selection, required=True)
    doctor_id = fields.Many2one('hms.doctor', string='Attending Consultant', required=True)
    department_id = fields.Many2one('hms.department')
    referred_by_id = fields.Many2one('hms.doctor', string='Referred By (Doctor)')
    broker_id = fields.Many2one('hms.broker', string='Referral / Broker')
    package_id = fields.Many2one('hms.package')
    corporate_id = fields.Many2one('res.partner', domain=[('is_hms_corporate', '=', True)])
    insurance_policy_id = fields.Many2one('hms.insurance.policy', domain="[('patient_id', '=', patient_id)]")
    provisional_diagnosis = fields.Char()
    reason_id = fields.Many2one('hms.cancel.reason', string='Reason',
                                domain=lambda self: self.env['hms.cancel.reason']._domain_for('admission', 'revise'))
    remarks = fields.Text(required=True)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        adm = self.env['hms.admission'].browse(res.get('admission_id') or self.env.context.get('default_admission_id'))
        if adm:
            for name in adm.REVISABLE_FIELDS:
                if name in fields_list:
                    value = adm[name]
                    res[name] = value.id if hasattr(value, '_name') else value
        return res

    def action_confirm(self):
        self.ensure_one()
        adm = self.admission_id
        vals = {}
        for name in adm.REVISABLE_FIELDS:
            value = self[name]
            vals[name] = value.id if hasattr(value, '_name') else value
        adm._revise(vals, self.remarks, self.reason_id)
        return {'type': 'ir.actions.act_window_close'}


class HmsBillReviseWizard(models.TransientModel):
    _name = 'hms.bill.revise.wizard'
    _description = 'Revise Investigation Bill'

    bill_id = fields.Many2one('hms.bill', required=True)
    patient_id = fields.Many2one(related='bill_id.patient_id')
    remove_line_ids = fields.Many2many('hms.bill.line', string='Remove Investigations',
                                       domain="[('bill_id', '=', bill_id), ('state', '=', 'active')]")
    add_product_ids = fields.Many2many('product.product', string='Add Investigations',
                                       domain=[('is_lab_test', '=', True), ('sale_ok', '=', True)])
    reason_id = fields.Many2one('hms.cancel.reason', string='Reason',
                                domain=lambda self: self.env['hms.cancel.reason']._domain_for('investigation', 'revise'))
    remarks = fields.Text(required=True)
    amount_paid = fields.Monetary(related='bill_id.amount_paid')
    currency_id = fields.Many2one(related='bill_id.currency_id')
    refund_method = fields.Selection(PAYMENT_METHODS, string='Refund Excess By',
                                     help='If the revised bill is smaller than what was paid. '
                                          'Leave empty to keep the excess as patient credit.')

    def action_confirm(self):
        self.ensure_one()
        bill = self.bill_id
        if not self.env.user.has_group('general_hospital_v_03.group_hms_manager') \
                and bill.date.date() != fields.Date.today():
            raise UserError(_('Only managers can revise bills of previous days.'))
        new, payments = bill._revise(self.remove_line_ids, self.add_product_ids, self.remarks, self.reason_id,
                                     refund_method=self.refund_method)
        if payments:
            return self.env.ref('general_hospital_v_03.action_report_money_receipt').report_action(payments)
        return {'type': 'ir.actions.act_window', 'res_model': 'hms.bill', 'view_mode': 'form', 'res_id': new.id}


class HmsBedTransferWizard(models.TransientModel):
    _name = 'hms.bed.transfer.wizard'
    _description = 'Transfer Patient Between Bed / Cabin / ICU / CCU'

    admission_id = fields.Many2one('hms.admission', required=True)
    current_bed_id = fields.Many2one(related='admission_id.current_bed_id')
    current_ward_type = fields.Selection(related='admission_id.current_ward_type')
    target_ward_type = fields.Selection(WARD_TYPES, string='Move To')
    new_bed_id = fields.Many2one('hms.bed', required=True,
                                 domain="[('state', 'in', ('available', 'reserved')), "
                                        "('ward_type', '=', target_ward_type or ward_type)]")
    ward_type = fields.Selection(WARD_TYPES, compute='_compute_ward_type')
    new_rate = fields.Monetary(related='new_bed_id.daily_rate', string='Daily Rate')
    currency_id = fields.Many2one(related='admission_id.currency_id')
    transfer_datetime = fields.Datetime(default=fields.Datetime.now, required=True)
    reason = fields.Char(required=True)

    @api.depends('target_ward_type', 'current_ward_type')
    def _compute_ward_type(self):
        for wiz in self:
            wiz.ward_type = wiz.target_ward_type or wiz.current_ward_type

    def action_transfer(self):
        self.ensure_one()
        self.admission_id.transfer_bed(self.new_bed_id, self.transfer_datetime, self.reason)
        return {'type': 'ir.actions.act_window_close'}


class HmsInvestigationOrderWizard(models.TransientModel):
    _name = 'hms.investigation.order.wizard'
    _description = 'Order Investigation for Admitted Patient'

    admission_id = fields.Many2one('hms.admission', required=True)
    patient_id = fields.Many2one(related='admission_id.patient_id')
    prescription_id = fields.Many2one('hms.prescription', domain="[('patient_id', '=', patient_id)]")
    product_ids = fields.Many2many('product.product', string='Tests', domain=[('is_lab_test', '=', True)],
                                   required=True)
    doctor_id = fields.Many2one('hms.doctor', string='Ordered By')
    billing_mode = fields.Selection([('admission', 'Add to Admission Bill'), ('separate', 'Separate Bill Now')],
                                    default='admission', required=True)
    is_urgent = fields.Boolean()

    @api.onchange('prescription_id')
    def _onchange_prescription(self):
        if self.prescription_id:
            self.product_ids = [(4, p.id) for p in self.prescription_id.investigation_ids]
            self.doctor_id = self.prescription_id.doctor_id

    def action_order(self):
        self.ensure_one()
        adm = self.admission_id
        doctor = self.doctor_id or adm.doctor_id
        if self.billing_mode == 'admission':
            charges = self.env['hms.admission.charge'].create([{
                'admission_id': adm.id, 'product_id': p.id, 'quantity': 1, 'source': 'investigation',
                'doctor_id': doctor.id,
            } for p in self.product_ids])
            if self.is_urgent:
                charges.lab_test_ids.write({'is_urgent': True})
            return {'type': 'ir.actions.act_window_close'}
        bill = self.env['hms.bill'].create({
            'bill_type': 'investigation', 'patient_id': adm.patient_id.id, 'admission_id': adm.id,
            'referred_by_id': doctor.id, 'department_id': adm.department_id.id,
            'corporate_id': adm.corporate_id.id, 'insurance_policy_id': adm.insurance_policy_id.id,
            'prescription_id': self.prescription_id.id,
            'line_ids': [(0, 0, {'product_id': p.id}) for p in self.product_ids],
        })
        return {'type': 'ir.actions.act_window', 'res_model': 'hms.bill', 'view_mode': 'form', 'res_id': bill.id}


class HmsSampleCollectWizard(models.TransientModel):
    _name = 'hms.sample.collect.wizard'
    _description = 'Collect Samples'

    test_ids = fields.Many2many('hms.lab.test', required=True)
    collection_site = fields.Selection([('opd', 'OPD Collection Room'), ('ward', 'Ward / Bedside'),
                                        ('home', 'Home Collection')], default='opd')
    fasting = fields.Boolean()
    note = fields.Char()
    print_labels = fields.Boolean(default=True)

    def action_collect(self):
        self.ensure_one()
        tests = self.test_ids.filtered(lambda t: t.state == 'requested')
        if not tests:
            raise UserError(_('Nothing to collect.'))
        groups = defaultdict(lambda: self.env['hms.lab.test'])
        for test in tests:
            groups[(test.patient_id, test.sample_type_id)] |= test
        samples = self.env['hms.lab.sample']
        collect_vals = {'collection_site': self.collection_site, 'fasting': self.fasting, 'note': self.note,
                        'collected_by': self.env.user.id, 'collected_datetime': fields.Datetime.now()}
        for (patient, stype), ptests in groups.items():
            if not stype:
                raise UserError(_('Set a sample type on test %s.', ptests[0].product_id.display_name))
            # reuse the barcode issued at billing (already on the invoice), if there is one
            pending = ptests.sample_id.filtered(lambda smp: smp.state == 'pending')
            sample = pending[:1]
            if sample:
                left_behind = sample.test_ids.filtered(lambda t: t.state == 'requested') - ptests
                sample.write(collect_vals)
                sample.state = 'collected'
            else:
                sample = samples.create(dict(collect_vals, patient_id=patient.id, sample_type_id=stype.id))
                left_behind = self.env['hms.lab.test']
            ptests.write({'sample_id': sample.id, 'state': 'collected'})
            if left_behind:  # tests of that tube not collected now keep waiting with a new barcode
                left_behind.write({'sample_id': False})
                left_behind._assign_pending_samples()
            (pending - sample)._cancel_if_empty()
            samples |= sample
        if self.print_labels:
            return self.env.ref('general_hospital_v_03.action_report_sample_label').report_action(samples)
        return {'type': 'ir.actions.act_window_close'}


class HmsMedicineReturnWizard(models.TransientModel):
    _name = 'hms.medicine.return.wizard'
    _description = 'Return Item from Admission'

    charge_id = fields.Many2one('hms.admission.charge', required=True)
    issued_qty = fields.Float(related='charge_id.quantity')
    qty = fields.Float(string='Return Quantity', required=True, default=1.0)
    reason = fields.Char()

    def action_return(self):
        self.ensure_one()
        self.charge_id.return_quantity(self.qty, self.reason)
        return {'type': 'ir.actions.act_window_close'}


class HmsCommissionPayoutWizard(models.TransientModel):
    _name = 'hms.commission.payout.wizard'
    _description = 'Commission Payout'

    date_from = fields.Date(required=True, default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_to = fields.Date(required=True, default=fields.Date.context_today)
    beneficiary_type = fields.Selection([('doctor', 'Doctors'), ('broker', 'Brokers'), ('all', 'All')],
                                        default='all', required=True)
    partner_ids = fields.Many2many('res.partner', string='Only These')

    def _domain(self):
        dom = [('state', '=', 'confirmed'), ('date', '>=', self.date_from), ('date', '<=', self.date_to)]
        if self.beneficiary_type != 'all':
            dom.append(('beneficiary_type', '=', self.beneficiary_type))
        if self.partner_ids:
            dom.append(('partner_id', 'in', self.partner_ids.ids))
        return dom

    def action_create_bills(self):
        coms = self.env['hms.commission'].search(self._domain())
        if not coms:
            raise UserError(_('No payable commission in this period.'))
        return coms.action_create_vendor_bill()


class HmsCollectionReportWizard(models.TransientModel):
    """Doctor / broker collection report: daily, monthly or yearly."""
    _name = 'hms.collection.report.wizard'
    _description = 'Doctor / Broker Collection Report'

    report_for = fields.Selection([('doctor', 'Doctor'), ('broker', 'Broker')], default='doctor', required=True)
    doctor_ids = fields.Many2many('hms.doctor')
    broker_ids = fields.Many2many('hms.broker')
    period = fields.Selection([('daily', 'Daily'), ('monthly', 'Monthly'), ('yearly', 'Yearly')],
                              default='daily', required=True)
    date_from = fields.Date(required=True, default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_to = fields.Date(required=True, default=fields.Date.context_today)
    line_ids = fields.One2many('hms.collection.report.line', 'wizard_id')
    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id)

    def _period_key(self, d):
        if self.period == 'yearly':
            return d.strftime('%Y')
        if self.period == 'monthly':
            return d.strftime('%Y-%m')
        return d.strftime('%Y-%m-%d')

    def _compute_lines(self):
        """Rows per beneficiary per period: patients, bills, gross, discount, net, collected, commission, paid."""
        self.ensure_one()
        Line = self.env['hms.bill.line']
        rows = {}
        start = fields.Datetime.to_datetime(self.date_from)
        end = fields.Datetime.to_datetime(self.date_to) + timedelta(days=1)
        if self.report_for == 'doctor':
            owners = self.doctor_ids or self.env['hms.doctor'].search([])
        else:
            owners = self.broker_ids or self.env['hms.broker'].search([])
        for owner in owners:
            if owner._name == 'hms.doctor':
                bill_dom = ['|', '|', ('bill_id.doctor_id', '=', owner.id), ('bill_id.referred_by_id', '=', owner.id),
                            ('doctor_id', '=', owner.id)]
            else:
                bill_dom = [('bill_id.broker_id', '=', owner.id)]
            lines = Line.search(bill_dom + [('bill_state', '=', 'confirmed'), ('date', '>=', start),
                                            ('date', '<', end)])
            for line in lines:
                key = (owner.partner_id.id, self._period_key(fields.Date.context_today(self, line.date)))
                r = rows.setdefault(key, {'partner_id': owner.partner_id.id, 'name': owner.display_name,
                                          'period_label': key[1], 'patients': set(), 'bills': set(),
                                          'gross': 0.0, 'discount': 0.0, 'net': 0.0, 'collected': 0.0,
                                          'commission': 0.0, 'commission_paid': 0.0})
                r['patients'].add(line.patient_id.id)
                r['bills'].add(line.bill_id.id)
                r['gross'] += line.amount_gross
                r['discount'] += line.amount_gross - line.amount_net
                r['net'] += line.amount_net
                bill = line.bill_id
                ratio = (bill.amount_paid / bill.amount_patient) if bill.amount_patient else 0.0
                r['collected'] += line.amount_net * ratio
            coms = self.env['hms.commission'].search([('partner_id', '=', owner.partner_id.id),
                                                      ('state', '!=', 'cancelled'),
                                                      ('date', '>=', self.date_from), ('date', '<=', self.date_to)])
            for com in coms:
                key = (owner.partner_id.id, self._period_key(com.date))
                r = rows.setdefault(key, {'partner_id': owner.partner_id.id, 'name': owner.display_name,
                                          'period_label': key[1], 'patients': set(), 'bills': set(),
                                          'gross': 0.0, 'discount': 0.0, 'net': 0.0, 'collected': 0.0,
                                          'commission': 0.0, 'commission_paid': 0.0})
                com._sync_paid_state()
                r['commission'] += com.amount
                if com.state == 'paid':
                    r['commission_paid'] += com.amount
        result = []
        for key in sorted(rows, key=lambda k: (rows[k]['name'], k[1])):
            r = rows[key]
            result.append({
                'partner_id': r['partner_id'], 'name': r['name'], 'period_label': r['period_label'],
                'patient_count': len(r['patients']), 'bill_count': len(r['bills']),
                'gross': r['gross'], 'discount': r['discount'], 'net': r['net'], 'collected': r['collected'],
                'commission': r['commission'], 'commission_paid': r['commission_paid'],
                'commission_due': r['commission'] - r['commission_paid'],
            })
        return result

    def action_view(self):
        self.ensure_one()
        self.line_ids.unlink()
        self.env['hms.collection.report.line'].create([dict(v, wizard_id=self.id) for v in self._compute_lines()])
        return {
            'type': 'ir.actions.act_window', 'name': _('Collection Report'), 'res_model': 'hms.collection.report.line',
            'view_mode': 'list,pivot', 'domain': [('wizard_id', '=', self.id)],
            'context': {'group_by': ['name'], 'search_default_group_name': 1},
        }

    def action_print(self):
        self.ensure_one()
        self.line_ids.unlink()
        self.env['hms.collection.report.line'].create([dict(v, wizard_id=self.id) for v in self._compute_lines()])
        return self.env.ref('general_hospital_v_03.action_report_collection').report_action(self)


class HmsCollectionReportLine(models.TransientModel):
    _name = 'hms.collection.report.line'
    _description = 'Collection Report Line'
    _order = 'name, period_label'

    wizard_id = fields.Many2one('hms.collection.report.wizard', ondelete='cascade')
    partner_id = fields.Many2one('res.partner')
    name = fields.Char(string='Doctor / Broker')
    period_label = fields.Char(string='Period')
    patient_count = fields.Integer(string='Patients')
    bill_count = fields.Integer(string='Bills')
    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id)
    gross = fields.Monetary()
    discount = fields.Monetary()
    net = fields.Monetary(string='Net Billed')
    collected = fields.Monetary()
    commission = fields.Monetary(string='Commission Earned')
    commission_paid = fields.Monetary()
    commission_due = fields.Monetary()


class HmsCashCollectionWizard(models.TransientModel):
    _name = 'hms.cash.collection.wizard'
    _description = 'Cash Collection Report'

    date_from = fields.Date(required=True, default=fields.Date.context_today)
    date_to = fields.Date(required=True, default=fields.Date.context_today)
    user_ids = fields.Many2many('res.users', string='Cashiers')
    bill_type = fields.Selection(selection=lambda self: self.env['hms.bill']._fields['bill_type'].selection)

    def _get_payments(self):
        self.ensure_one()
        dom = [('state', 'in', ('in_process', 'paid')), ('date', '>=', self.date_from), ('date', '<=', self.date_to),
               '|', '|', ('hms_bill_id', '!=', False), ('hms_admission_id', '!=', False),
               ('hms_patient_id', '!=', False)]
        if self.user_ids:
            dom.append(('create_uid', 'in', self.user_ids.ids))
        if self.bill_type:
            dom.append(('hms_bill_type', '=', self.bill_type))
        return self.env['account.payment'].search(dom, order='date, id')

    def _summary(self):
        pays = self._get_payments()
        by_user = defaultdict(lambda: defaultdict(float))
        methods = dict(PAYMENT_METHODS)
        for p in pays:
            sign = 1 if p.payment_type == 'inbound' else -1
            by_user[p.create_uid.name][methods.get(p.hms_method, p.journal_id.name)] += sign * p.amount
        return {'payments': pays, 'by_user': {u: dict(m) for u, m in by_user.items()},
                'total': sum(p.amount if p.payment_type == 'inbound' else -p.amount for p in pays)}

    def action_print(self):
        return self.env.ref('general_hospital_v_03.action_report_cash_collection').report_action(self)
