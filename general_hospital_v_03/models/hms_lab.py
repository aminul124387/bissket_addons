import base64
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class HmsLabTest(models.Model):
    _name = 'hms.lab.test'
    _description = 'Lab / Diagnostic Order'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(string='Lab No', readonly=True, copy=False, default='New', index=True)
    patient_id = fields.Many2one('hms.patient', required=True, index=True, tracking=True)
    patient_age = fields.Char(related='patient_id.age_display')
    patient_gender = fields.Selection(related='patient_id.gender')
    product_id = fields.Many2one('product.product', string='Test', required=True, domain=[('is_lab_test', '=', True)])
    department_id = fields.Many2one('hms.department', related='product_id.hms_department_id', store=True)
    report_type = fields.Selection(related='product_id.lab_report_type', store=True)
    doctor_id = fields.Many2one('hms.doctor', string='Referred By')
    bill_id = fields.Many2one('hms.bill', related='bill_line_id.bill_id', store=True, index=True)
    bill_line_id = fields.Many2one('hms.bill.line', ondelete='set null', index=True)
    admission_id = fields.Many2one('hms.admission', index=True)
    admission_charge_id = fields.Many2one('hms.admission.charge', ondelete='set null')
    billing_mode = fields.Selection([('separate', 'Separate Bill'), ('admission', 'With Admission Bill')],
                                    compute='_compute_billing_mode', store=True)
    sample_type_id = fields.Many2one('hms.sample.type')
    sample_required = fields.Boolean()
    sample_id = fields.Many2one('hms.lab.sample', string='Sample', copy=False, index=True)
    sample_barcode = fields.Char(related='sample_id.barcode')
    barcode = fields.Char(string='Item Barcode', readonly=True, copy=False, index=True,
                          help='Tracking barcode of this order (used for items without a sample: X-ray, USG, ECG...)')
    tracking_barcode = fields.Char(compute='_compute_tracking_barcode',
                                   help='Barcode on the sticker: the sample barcode, else the item barcode')
    request_datetime = fields.Datetime(default=fields.Datetime.now, required=True, index=True)
    expected_datetime = fields.Datetime(string='Expected Delivery')
    result_ids = fields.One2many('hms.lab.result', 'test_id', string='Results', copy=True)
    report_html = fields.Html(string='Report')
    impression = fields.Text(string='Comment / Impression')
    technician_id = fields.Many2one('res.users', string='Technologist', copy=False)
    result_datetime = fields.Datetime(copy=False)
    verified_by = fields.Many2one('res.users', string='Verified By (Pathologist)', copy=False)
    verified_datetime = fields.Datetime(copy=False)
    delivered_datetime = fields.Datetime(copy=False)
    delivered_to = fields.Char(copy=False)
    has_abnormal = fields.Boolean(compute='_compute_abnormal', store=True)
    is_urgent = fields.Boolean(string='Urgent')
    state = fields.Selection([
        ('requested', 'Sample Pending'),
        ('collected', 'Sample Collected'),
        ('in_lab', 'In Lab'),
        ('result', 'Result Entered'),
        ('verified', 'Verified'),
        ('delivered', 'Delivered'),
        ('cancelled', 'Cancelled'),
    ], default='requested', tracking=True, index=True, copy=False)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)
    cancel_reason_id = fields.Many2one('hms.cancel.reason', string='Cancel Reason', readonly=True, copy=False)
    cancel_remarks = fields.Text(readonly=True, copy=False)
    cancel_date = fields.Datetime(readonly=True, copy=False)
    cancelled_by = fields.Many2one('res.users', readonly=True, copy=False)
    revision_log_ids = fields.One2many('hms.revision.log', 'lab_test_id', string='Remarks')

    @api.depends('barcode', 'sample_id.barcode')
    def _compute_tracking_barcode(self):
        for test in self:
            test.tracking_barcode = test.sample_id.barcode or test.barcode

    @api.depends('admission_charge_id', 'bill_line_id')
    def _compute_billing_mode(self):
        for test in self:
            test.billing_mode = 'admission' if test.admission_charge_id else 'separate'

    @api.depends('result_ids.flag')
    def _compute_abnormal(self):
        for test in self:
            test.has_abnormal = any(r.flag in ('low', 'high') for r in test.result_ids)

    @api.model
    def _prepare_from_service(self, product, patient, doctor=False, bill_line=False, admission=False, charge=False):
        tmpl = product.product_tmpl_id
        now = fields.Datetime.now()
        needs_sample = bool(tmpl.sample_required and tmpl.lab_report_type == 'parameters')
        return {
            'patient_id': patient.id,
            'product_id': product.id,
            'doctor_id': doctor.id if doctor else False,
            'bill_line_id': bill_line.id if bill_line else False,
            'admission_id': admission.id if admission else False,
            'admission_charge_id': charge.id if charge else False,
            'sample_type_id': tmpl.sample_type_id.id,
            'sample_required': needs_sample,
            'state': 'requested' if needs_sample else 'in_lab',
            'expected_datetime': now + timedelta(hours=tmpl.report_delay_hours or 0),
            'report_html': tmpl.lab_report_template if tmpl.lab_report_type == 'text' else False,
            'result_ids': [(0, 0, {
                'sequence': p.sequence, 'name': p.name, 'is_heading': p.is_heading, 'unit': p.unit,
                'normal_range': p.normal_range, 'parameter_id': p.id, 'value': p.default_value,
            }) for p in tmpl.lab_parameter_ids],
        }

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('hms.lab.test') or 'New'
            if not vals.get('barcode'):
                vals['barcode'] = ''.join(ch for ch in vals['name'] if ch.isalnum())
        # Reception / nurses request tests (bill, admission) but only the lab may touch result lines:
        # the empty result lines of a new test are created as superuser.
        result_cmds = [vals.pop('result_ids', None) for vals in vals_list]
        tests = super().create(vals_list)
        for test, cmds in zip(tests, result_cmds):
            if cmds:
                test.sudo().write({'result_ids': cmds})
        tests._assign_pending_samples()
        return tests

    def write(self, vals):
        res = super().write(vals)
        if vals.get('state') == 'cancelled':
            self.sample_id._cancel_if_empty()
        return res

    def _assign_pending_samples(self):
        """Give tests waiting for collection a 'To Collect' sample (one per patient, container and bill or admission),
        so its barcode exists from billing and can be printed on the invoice and the sticker."""
        Sample = self.env['hms.lab.sample']
        for test in self.filtered(lambda t: t.state == 'requested' and t.sample_required and t.sample_type_id
                                  and not t.sample_id):
            key = [('state', '=', 'pending'), ('patient_id', '=', test.patient_id.id),
                   ('sample_type_id', '=', test.sample_type_id.id), ('bill_id', '=', test.bill_id.id),
                   ('admission_id', '=', test.admission_id.id), ('company_id', '=', test.company_id.id)]
            sample = Sample.search(key, limit=1) or Sample.create({
                'patient_id': test.patient_id.id, 'sample_type_id': test.sample_type_id.id,
                'bill_id': test.bill_id.id, 'admission_id': test.admission_id.id, 'company_id': test.company_id.id,
                'state': 'pending', 'collected_by': False, 'collected_datetime': False,
            })
            test.sample_id = sample.id

    def action_print_sticker(self):
        return self.env.ref('general_hospital_v_03.action_report_lab_test_sticker').report_action(self)

    # --- workflow ---------------------------------------------------------
    def action_collect_sample(self):
        tests = self.filtered(lambda t: t.state == 'requested')
        if not tests:
            raise UserError(_('Select tests waiting for sample collection.'))
        return {'type': 'ir.actions.act_window', 'name': _('Collect Sample'),
                'res_model': 'hms.sample.collect.wizard', 'view_mode': 'form', 'target': 'new',
                'context': {'default_test_ids': tests.ids}}

    def action_receive(self):
        for test in self:
            if test.state not in ('collected', 'requested'):
                continue
            test.state = 'in_lab'
        return True

    def action_submit_result(self):
        for test in self:
            if test.state not in ('in_lab', 'collected', 'result'):
                raise UserError(_('%s is not in the lab.', test.name))
            if test.report_type == 'parameters' and not any(
                    r.value for r in test.result_ids if not r.is_heading):
                raise UserError(_('Enter at least one result value for %s.', test.name))
            if test.report_type == 'text' and not test.report_html:
                raise UserError(_('Write the report for %s.', test.name))
            test.write({'state': 'result', 'technician_id': self.env.user.id,
                        'result_datetime': fields.Datetime.now()})
        return True

    def action_verify(self):
        if not self.env.user.has_group('general_hospital_v_03.group_hms_pathologist'):
            raise UserError(_('Only pathologists / consultants can verify reports.'))
        for test in self:
            if test.state != 'result':
                raise UserError(_('Result of %s is not entered.', test.name))
            test.write({'state': 'verified', 'verified_by': self.env.user.id,
                        'verified_datetime': fields.Datetime.now()})
        return True

    def action_unverify(self):
        if not self.env.user.has_group('general_hospital_v_03.group_hms_pathologist'):
            raise UserError(_('Only pathologists can reopen reports.'))
        self.filtered(lambda t: t.state in ('verified', 'result')).write(
            {'state': 'in_lab', 'verified_by': False, 'verified_datetime': False})
        return True

    def _check_due_for_delivery(self):
        for test in self:
            if not test.company_id.hms_block_report_on_due:
                continue
            if test.bill_id and test.bill_id.amount_due > 0:
                raise UserError(_('Bill %(b)s has %(d)s due. Collect it before delivering the report.',
                                  b=test.bill_id.name, d=test.bill_id.amount_due))

    def action_deliver(self):
        for test in self:
            if test.state != 'verified':
                raise UserError(_('%s is not verified yet.', test.name))
        self._check_due_for_delivery()
        self.write({'state': 'delivered', 'delivered_datetime': fields.Datetime.now()})
        return True

    def action_print_report(self):
        not_ready = self.filtered(lambda t: t.state not in ('verified', 'delivered'))
        if not_ready:
            raise UserError(_('Only verified reports can be printed: %s', ', '.join(not_ready.mapped('name'))))
        return self.env.ref('general_hospital_v_03.action_report_lab_result').report_action(self)

    def action_cancel(self):
        if self.filtered(lambda t: t.state == 'delivered'):
            raise UserError(_('Delivered reports cannot be cancelled.'))
        self.write({'state': 'cancelled'})
        return True

    def action_open_cancel_wizard(self):
        tests = self.filtered(lambda t: t.state not in ('delivered', 'cancelled'))
        if not tests:
            raise UserError(_('Select lab orders that are not delivered or cancelled.'))
        return {'type': 'ir.actions.act_window', 'name': _('Cancel Investigation'), 'res_model': 'hms.remark.wizard',
                'view_mode': 'form', 'target': 'new',
                'context': {'default_mode': 'lab_cancel', 'default_lab_test_ids': [(6, 0, tests.ids)]}}

    def _cancel_with_remarks(self, remarks, reason=False, refund_method=False):
        """Cancel lab orders with a reason; the bill item / admission charge is reversed when all its orders go."""
        Log = self.env['hms.revision.log']
        if not (remarks or '').strip():
            raise UserError(_('Remarks are required to cancel an investigation.'))
        delivered = self.filtered(lambda t: t.state == 'delivered')
        if delivered:
            raise UserError(_('Delivered reports cannot be cancelled: %s', ', '.join(delivered.mapped('name'))))
        tests = self.filtered(lambda t: t.state != 'cancelled')
        if not tests:
            raise UserError(_('Nothing to cancel.'))
        text = Log._remark_text(reason, remarks)
        payments = self.env['account.payment']
        for line in tests.bill_line_id.filtered(lambda l: l.state == 'active' and l.bill_id.state == 'confirmed'):
            if not (line.lab_test_ids.filtered(lambda t: t.state != 'cancelled') - tests):
                payments |= line.bill_id._cancel_lines(line, text, refund_method=refund_method)
        for charge in tests.admission_charge_id.filtered(lambda c: c.state == 'active'):
            if not (charge.lab_test_ids.filtered(lambda t: t.state != 'cancelled') - tests):
                charge.action_cancel()
                charge.admission_id.message_post(body=_('%(t)s cancelled. Reason: %(r)s', t=charge.name, r=text))
        tests.filtered(lambda t: t.state != 'cancelled').write({'state': 'cancelled'})
        tests.write({'cancel_reason_id': reason.id if reason else False, 'cancel_remarks': remarks,
                     'cancel_date': fields.Datetime.now(), 'cancelled_by': self.env.user.id})
        for test in tests:
            Log._record(test, 'cancel', remarks, reason)
            test.message_post(body=_('Investigation cancelled. Reason: %s', text))
        return payments


class HmsLabResult(models.Model):
    _name = 'hms.lab.result'
    _description = 'Lab Result Line'
    _order = 'test_id, sequence, id'

    test_id = fields.Many2one('hms.lab.test', required=True, ondelete='cascade', index=True)
    parameter_id = fields.Many2one('hms.lab.parameter', string='Parameter Master', ondelete='set null')
    sequence = fields.Integer(default=10)
    name = fields.Char(string='Parameter', required=True)
    is_heading = fields.Boolean()
    value = fields.Char(string='Result')
    unit = fields.Char()
    normal_range = fields.Char(string='Reference Range')
    flag = fields.Selection([('normal', 'Normal'), ('low', 'Low'), ('high', 'High')], compute='_compute_flag',
                            store=True)

    @api.depends('value', 'parameter_id', 'test_id.patient_gender')
    def _compute_flag(self):
        for res in self:
            res.flag = False
            p = res.parameter_id
            if res.is_heading or not p or not res.value:
                continue
            try:
                val = float(str(res.value).replace(',', '').strip())
            except ValueError:
                continue
            low, high = p.low, p.high
            if res.test_id.patient_gender == 'female' and (p.low_female or p.high_female):
                low, high = p.low_female, p.high_female
            if not (low or high):
                continue
            if low and val < low:
                res.flag = 'low'
            elif high and val > high:
                res.flag = 'high'
            else:
                res.flag = 'normal'


class HmsLabSample(models.Model):
    """Blood / specimen collection with barcode, from phlebotomy desk to the lab bench."""
    _name = 'hms.lab.sample'
    _description = 'Lab Sample'
    _inherit = ['mail.thread']
    _order = 'id desc'

    name = fields.Char(string='Sample No', readonly=True, copy=False, default='New')
    barcode = fields.Char(readonly=True, copy=False, index=True)
    patient_id = fields.Many2one('hms.patient', required=True, index=True)
    sample_type_id = fields.Many2one('hms.sample.type', required=True)
    container = fields.Char(related='sample_type_id.container')
    test_ids = fields.One2many('hms.lab.test', 'sample_id', string='Tests')
    bill_id = fields.Many2one('hms.bill', index=True, readonly=True)
    admission_id = fields.Many2one('hms.admission', index=True, readonly=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)
    label_copies = fields.Integer(related='sample_type_id.label_copies')
    collected_by = fields.Many2one('res.users', default=lambda self: self.env.user)
    collected_datetime = fields.Datetime(default=fields.Datetime.now)
    collection_site = fields.Selection([('opd', 'OPD Collection Room'), ('ward', 'Ward / Bedside'),
                                        ('home', 'Home Collection')], default='opd')
    fasting = fields.Boolean()
    received_by = fields.Many2one('res.users', copy=False)
    received_datetime = fields.Datetime(copy=False)
    rejection_reason = fields.Char(copy=False)
    state = fields.Selection([('pending', 'To Collect'), ('collected', 'Collected'), ('received', 'Received in Lab'),
                              ('rejected', 'Rejected'), ('cancelled', 'Cancelled')],
                             default='collected', tracking=True, index=True)
    note = fields.Char()

    _barcode_uniq = models.Constraint('UNIQUE(barcode)', 'Sample barcode must be unique.')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('hms.lab.sample') or 'New'
            if not vals.get('barcode'):
                vals['barcode'] = ''.join(ch for ch in vals['name'] if ch.isalnum())
        return super().create(vals_list)

    def _cancel_if_empty(self):
        """A sample still to collect whose tests are all cancelled is not needed any more."""
        for sample in self.filtered(lambda s: s.state == 'pending'):
            if all(t.state == 'cancelled' for t in sample.test_ids):
                sample.state = 'cancelled'

    def action_collect(self):
        tests = self.test_ids.filtered(lambda t: t.state == 'requested')
        if not tests:
            raise UserError(_('Nothing is waiting for collection on %s.', ', '.join(self.mapped('name'))))
        return tests.action_collect_sample()

    def action_receive(self):
        for sample in self.filtered(lambda s: s.state == 'collected'):
            sample.write({'state': 'received', 'received_by': self.env.user.id,
                          'received_datetime': fields.Datetime.now()})
            sample.test_ids.filtered(lambda t: t.state == 'collected').write({'state': 'in_lab'})
        return True

    def action_reject(self):
        """Reject a bad sample: tests go back to collection pending."""
        for sample in self:
            if not sample.rejection_reason:
                raise UserError(_('Write the rejection reason (haemolysed, clotted, insufficient...).'))
            tests = sample.test_ids.filtered(lambda t: t.state in ('collected', 'in_lab'))
            tests.write({'state': 'requested', 'sample_id': False})
            sample.state = 'rejected'
            tests._assign_pending_samples()  # recollection gets a new tube and a new barcode
        return True

    @api.model
    def receive_by_barcode(self, barcode):
        sample = self.search([('barcode', '=', barcode)], limit=1)
        if not sample:
            raise UserError(_('No sample with barcode %s.', barcode))
        if sample.state == 'pending':
            raise UserError(_('Sample %s is not collected yet.', barcode))
        sample.action_receive()
        return sample.id

    def action_print_label(self):
        return self.env.ref('general_hospital_v_03.action_report_sample_label').report_action(self)


class IrActionsReport(models.Model):
    _inherit = 'ir.actions.report'

    @api.model
    def _hms_barcode_src(self, value, width=600, height=110):
        """Code128 barcode as an embedded image, so PDFs never depend on the PDF engine reaching the web server."""
        if not value:
            return ''
        try:
            png = self.barcode('Code128', value, width=width, height=height, quiet=False)
        except (ValueError, AttributeError):
            return ''
        return 'data:image/png;base64,' + base64.b64encode(png).decode()
