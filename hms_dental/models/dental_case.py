"""Dental case: examination, chart findings, treatment plan, escalation and billing."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .dental_config import SURFACES, clean_surfaces

CASE_STATES = [
    ('draft', 'New'),
    ('diagnosis', 'Diagnosis'),
    ('treatment', 'Treatment'),
    ('done', 'Done'),
    ('cancelled', 'Cancelled'),
]
TREATMENT_STATES = [
    ('planned', 'Planned'),
    ('in_progress', 'In Progress'),
    ('done', 'Done'),
    ('cancelled', 'Cancelled'),
]


class HmsDentalCase(models.Model):
    _name = 'hms.dental.case'
    _description = 'Dental Case'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _rec_names_search = ['name', 'patient_id']

    name = fields.Char(string='Case No', readonly=True, copy=False, default='New', index=True)
    date = fields.Datetime(default=fields.Datetime.now, required=True, tracking=True)
    patient_id = fields.Many2one('hms.patient', required=True, index=True, tracking=True)
    patient_code = fields.Char(related='patient_id.code')
    patient_age = fields.Char(related='patient_id.age_display')
    patient_gender = fields.Selection(related='patient_id.gender')
    patient_mobile = fields.Char(related='patient_id.mobile')
    allergy_ids = fields.Many2many(related='patient_id.allergy_ids', readonly=False)
    medical_alert_summary = fields.Char(related='patient_id.medical_alert_summary')
    patient_disease_ids = fields.One2many(related='patient_id.disease_ids', string='Medical History')
    dentist_id = fields.Many2one('hms.doctor', string='Dentist', required=True, index=True, tracking=True,
                                 domain=[('is_dentist', '=', True), ('state', '=', 'active')])
    department_id = fields.Many2one('hms.department', compute='_compute_department', store=True, readonly=False)
    appointment_id = fields.Many2one('hms.appointment', index=True, ondelete='set null', copy=False)
    request_id = fields.Many2one('hms.dental.request', string='Online Request', readonly=True, copy=False)
    state = fields.Selection(CASE_STATES, default='draft', required=True, tracking=True, index=True, copy=False)
    dentition = fields.Selection([
        ('permanent', 'Permanent (Adult)'),
        ('mixed', 'Mixed (Child 6-12)'),
        ('primary', 'Primary (Milk teeth)'),
    ], compute='_compute_dentition', store=True, readonly=False, required=True, precompute=True)

    # examination
    chief_complaint = fields.Text(tracking=True)
    history = fields.Text(string='History of Present Illness')
    extraoral_exam = fields.Text(string='Extra-oral Examination')
    intraoral_exam = fields.Text(string='Intra-oral Examination')
    oral_hygiene = fields.Selection([('good', 'Good'), ('fair', 'Fair'), ('poor', 'Poor')])
    gingival_status = fields.Selection([('healthy', 'Healthy'), ('gingivitis', 'Gingivitis'),
                                        ('periodontitis', 'Periodontitis')], string='Gums')
    diagnosis = fields.Text(tracking=True)
    disease_ids = fields.Many2many('hms.disease', string='Diagnosis (ICD)')
    diagnosis_done = fields.Boolean(string='Diagnosis Completed', readonly=True, copy=False)
    xray_attachment_ids = fields.Many2many('ir.attachment', 'hms_dental_case_xray_rel', 'case_id', 'attachment_id',
                                           string='X-rays / Documents')
    notes = fields.Html(string='Progress Notes')
    next_visit_date = fields.Date(tracking=True)

    finding_ids = fields.One2many('hms.dental.finding', 'case_id', string='Chart Findings', copy=False)
    treatment_ids = fields.One2many('hms.dental.treatment', 'case_id', string='Treatment Plan', copy=False)
    escalation_ids = fields.One2many('hms.dental.escalation', 'case_id', string='Escalations', copy=False)
    prescription_ids = fields.One2many('hms.prescription', 'dental_case_id', string='Prescriptions')
    bill_ids = fields.One2many('hms.bill', 'dental_case_id', string='Bills')

    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id, required=True)
    amount_planned = fields.Monetary(string='Plan Total', compute='_compute_amounts')
    amount_done = fields.Monetary(string='Completed', compute='_compute_amounts')
    amount_to_bill = fields.Monetary(string='Completed, Not Billed', compute='_compute_amounts')
    amount_billed = fields.Monetary(string='Billed', compute='_compute_amounts')
    amount_due = fields.Monetary(string='Due', compute='_compute_amounts')
    treatment_progress = fields.Float(string='Progress', compute='_compute_amounts')
    treatment_count = fields.Integer(compute='_compute_amounts')
    bill_count = fields.Integer(compute='_compute_amounts')
    prescription_count = fields.Integer(compute='_compute_amounts')

    chart_data = fields.Json(compute='_compute_chart_data', string='Tooth Chart')
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    color = fields.Integer(compute='_compute_color')

    # ------------------------------------------------------------------
    # computes
    # ------------------------------------------------------------------
    @api.depends('dentist_id')
    def _compute_department(self):
        for case in self:
            case.department_id = case.dentist_id.department_id or case.department_id

    @api.depends('patient_id')
    def _compute_dentition(self):
        for case in self:
            age = case.patient_id.age_years if case.patient_id else 0
            if case.dentition and case.id:
                continue
            if age and age < 6:
                case.dentition = 'primary'
            elif age and age <= 12:
                case.dentition = 'mixed'
            else:
                case.dentition = 'permanent'

    @api.depends('treatment_ids.state', 'treatment_ids.price', 'treatment_ids.bill_line_id',
                 'bill_ids.amount_due', 'bill_ids.state', 'prescription_ids')
    def _compute_amounts(self):
        for case in self:
            active = case.treatment_ids.filtered(lambda t: t.state != 'cancelled')
            done = active.filtered(lambda t: t.state == 'done')
            bills = case.bill_ids.filtered(lambda b: b.state == 'confirmed')
            case.amount_planned = sum(active.mapped('price'))
            case.amount_done = sum(done.mapped('price'))
            case.amount_to_bill = sum(done.filtered(lambda t: not t.is_billed).mapped('price'))
            case.amount_billed = sum(bills.mapped('amount_patient'))
            case.amount_due = sum(bills.mapped('amount_due'))
            case.treatment_count = len(active)
            case.treatment_progress = 100.0 * len(done) / len(active) if active else 0.0
            case.bill_count = len(case.bill_ids)
            case.prescription_count = len(case.prescription_ids)

    @api.depends('state')
    def _compute_color(self):
        colors = {'draft': 0, 'diagnosis': 3, 'treatment': 4, 'done': 10, 'cancelled': 1}
        for case in self:
            case.color = colors.get(case.state, 0)

    @api.depends('finding_ids', 'finding_ids.state', 'finding_ids.surfaces', 'treatment_ids',
                 'treatment_ids.state', 'treatment_ids.surfaces', 'dentition', 'state')
    def _compute_chart_data(self):
        for case in self:
            case.chart_data = case._chart_payload() if case.id else {}

    # ------------------------------------------------------------------
    # ORM
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('hms.dental.case') or 'New'
        return super().create(vals_list)

    @api.ondelete(at_uninstall=False)
    def _unlink_only_new(self):
        for case in self:
            if case.state not in ('draft', 'cancelled') or case.bill_ids:
                raise UserError(_('Only new or cancelled dental cases without bills can be deleted (%s).', case.name))

    # ------------------------------------------------------------------
    # workflow
    # ------------------------------------------------------------------
    def action_start_diagnosis(self):
        for case in self:
            if case.state != 'draft':
                raise UserError(_('Case %s has already started.', case.name))
            case.state = 'diagnosis'
            if case.appointment_id and case.appointment_id.state in ('confirmed', 'checked_in'):
                case.appointment_id.state = 'in_consultation'
        return True

    def action_diagnosis_done(self):
        for case in self:
            if not (case.diagnosis or case.finding_ids or case.disease_ids):
                raise UserError(_('Write the diagnosis or mark findings on the tooth chart first (%s).', case.name))
            case.diagnosis_done = True
            case.message_post(body=_('Diagnosis completed by %s.', self.env.user.name))
        return True

    def action_start_treatment(self):
        for case in self:
            if case.state not in ('draft', 'diagnosis'):
                raise UserError(_('Case %s is not in diagnosis.', case.name))
            if not case.treatment_ids.filtered(lambda t: t.state != 'cancelled'):
                raise UserError(_('Add at least one treatment to the plan of %s '
                                  '(tooth chart > Treatment, or the Treatment Plan tab).', case.name))
            if not case.diagnosis_done:
                case.diagnosis_done = True
            case.state = 'treatment'
        return True

    def action_done(self):
        """Close the case; bill completed treatments that are not billed yet."""
        self.ensure_one()
        if self.state not in ('diagnosis', 'treatment'):
            raise UserError(_('Only cases in diagnosis or treatment can be closed.'))
        open_lines = self.treatment_ids.filtered(lambda t: t.state in ('planned', 'in_progress'))
        if open_lines:
            raise UserError(_('Finish or cancel these treatments first:\n%s',
                              '\n'.join(f'- {t.display_name}' for t in open_lines)))
        action = True
        if self.treatment_ids.filtered(lambda t: t.state == 'done' and not t.is_billed):
            action = self.action_bill_done_treatments()
        self.state = 'done'
        if self.appointment_id and self.appointment_id.state in ('confirmed', 'checked_in', 'in_consultation'):
            self.appointment_id.state = 'done'
        self.message_post(body=_('Case closed.'))
        return action

    def action_cancel(self):
        for case in self:
            if case.state == 'done':
                raise UserError(_('A finished case cannot be cancelled.'))
            if case.treatment_ids.filtered('is_billed'):
                raise UserError(_('Case %s has billed treatments. Cancel its bills first.', case.name))
            case.treatment_ids.filtered(lambda t: t.state in ('planned', 'in_progress')).write({'state': 'cancelled'})
            case.state = 'cancelled'
        return True

    def action_reopen(self):
        for case in self.filtered(lambda c: c.state in ('done', 'cancelled')):
            case.state = 'treatment' if case.treatment_ids.filtered(lambda t: t.state != 'cancelled') else 'diagnosis'
            case.message_post(body=_('Case re-opened by %s.', self.env.user.name))
        return True

    # ------------------------------------------------------------------
    # billing (through the hospital bill: invoice, payments, commission)
    # ------------------------------------------------------------------
    def action_bill_done_treatments(self):
        self.ensure_one()
        to_bill = self.treatment_ids.filtered(lambda t: t.state == 'done' and not t.is_billed)
        if not to_bill:
            raise UserError(_('No completed treatment is waiting to be billed.'))
        bill = self.env['hms.bill'].create({
            'bill_type': 'dental',
            'patient_id': self.patient_id.id,
            'doctor_id': self.dentist_id.id,
            'department_id': self.department_id.id,
            'appointment_id': self.appointment_id.id,
            'dental_case_id': self.id,
            'corporate_id': self.patient_id.corporate_id.id,
            'line_ids': [(0, 0, t._prepare_bill_line()) for t in to_bill],
        })
        for line, treatment in zip(bill.line_ids, to_bill):
            treatment.bill_line_id = line
        self.message_post(body=_('Bill %(b)s created for %(n)s treatment(s).', b=bill.name, n=len(to_bill)))
        res = bill.action_confirm()
        if isinstance(res, dict):
            return res
        return {'type': 'ir.actions.act_window', 'res_model': 'hms.bill', 'view_mode': 'form', 'res_id': bill.id}

    def action_view_bills(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Dental Bills'), 'res_model': 'hms.bill',
                'view_mode': 'list,form', 'domain': [('dental_case_id', '=', self.id)],
                'context': {'create': False}}

    # ------------------------------------------------------------------
    # other actions
    # ------------------------------------------------------------------
    def action_prescription(self):
        self.ensure_one()
        presc = self.prescription_ids.filtered(lambda p: p.state == 'draft')[:1]
        return {'type': 'ir.actions.act_window', 'res_model': 'hms.prescription', 'view_mode': 'form',
                'res_id': presc.id or False,
                'context': {'default_dental_case_id': self.id, 'default_patient_id': self.patient_id.id,
                            'default_doctor_id': self.dentist_id.id,
                            'default_appointment_id': self.appointment_id.id,
                            'default_chief_complaint': self.chief_complaint,
                            'default_diagnosis': self.diagnosis}}

    def action_view_prescriptions(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Prescriptions'), 'res_model': 'hms.prescription',
                'view_mode': 'list,form', 'domain': [('dental_case_id', '=', self.id)],
                'context': {'default_dental_case_id': self.id, 'default_patient_id': self.patient_id.id,
                            'default_doctor_id': self.dentist_id.id}}

    def action_escalate(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Escalate Case'), 'res_model': 'hms.dental.escalate.wizard',
                'view_mode': 'form', 'target': 'new', 'context': {'default_case_id': self.id}}

    def action_print_summary(self):
        return self.env.ref('hms_dental.action_report_dental_case').report_action(self)

    def action_print_plan(self):
        return self.env.ref('hms_dental.action_report_dental_plan').report_action(self)

    # ------------------------------------------------------------------
    # tooth chart API (used by the chart widget and the treatment board)
    # ------------------------------------------------------------------
    def _chart_readonly(self):
        return self.state in ('done', 'cancelled')

    def _chart_payload(self):
        self.ensure_one()
        teeth = self.env['hms.dental.tooth'].search([])
        cur = self.currency_id
        return {
            'case': {'id': self.id, 'name': self.name, 'state': self.state, 'dentition': self.dentition,
                     'readonly': self._chart_readonly(), 'patient': self.patient_id.display_name,
                     'alerts': self.medical_alert_summary or ''},
            'teeth': [{'id': t.id, 'fdi': t.fdi_number, 'name': t.name, 'type': t.tooth_type,
                       'quadrant': t.quadrant, 'jaw': t.jaw, 'primary': t.is_primary,
                       'universal': t.universal_number or ''} for t in teeth],
            'findings': [{'id': f.id, 'tooth_id': f.tooth_id.id, 'condition_id': f.condition_id.id,
                          'name': f.condition_id.name, 'code': f.condition_id.code or '',
                          'color': f.condition_id.color or '#d9534f', 'style': f.condition_id.chart_style,
                          'pathology': f.condition_id.is_pathology, 'surfaces': f.surfaces or '',
                          'note': f.note or '', 'date': fields.Date.to_string(f.date)}
                         for f in self.finding_ids.filtered(lambda f: f.state == 'active')],
            'treatments': [{'id': t.id, 'tooth_id': t.tooth_id.id, 'procedure_id': t.procedure_id.id,
                            'name': t.procedure_id.name, 'code': t.procedure_id.code or '',
                            'color': t.procedure_id.color or '#0d6efd', 'state': t.state,
                            'surfaces': t.surfaces or '', 'price': t.price}
                           for t in self.treatment_ids.filtered(lambda t: t.state != 'cancelled')],
            'conditions': [{'id': c.id, 'name': c.name, 'code': c.code or '', 'color': c.color or '#d9534f',
                            'style': c.chart_style}
                           for c in self.env['hms.dental.condition'].search([])],
            'procedures': [{'id': p.id, 'name': p.name, 'code': p.code or '', 'color': p.color or '#0d6efd',
                            'scope': p.scope, 'price': p.price, 'category': p.category}
                           for p in self.env['hms.dental.procedure'].search([])],
            'currency': {'symbol': cur.symbol, 'position': cur.position, 'digits': cur.decimal_places},
        }

    def get_chart_data(self):
        self.ensure_one()
        return self._chart_payload()

    def _check_chart_editable(self):
        self.ensure_one()
        if self._chart_readonly():
            raise UserError(_('Case %s is closed; re-open it to change the chart.', self.name))

    @staticmethod
    def _surfaces_for(surfaces_by_tooth, tooth_id):
        surfaces_by_tooth = surfaces_by_tooth or {}
        return clean_surfaces(surfaces_by_tooth.get(str(tooth_id)) or surfaces_by_tooth.get(tooth_id))

    def chart_add_findings(self, tooth_ids, condition_id, surfaces_by_tooth=None, note=False):
        """Record a finding (caries, missing...) on each selected tooth."""
        self.ensure_one()
        self._check_chart_editable()
        if not tooth_ids:
            raise UserError(_('Select one or more teeth on the chart.'))
        condition = self.env['hms.dental.condition'].browse(condition_id).exists()
        if not condition:
            raise UserError(_('Choose a finding.'))
        vals_list = [{
            'case_id': self.id, 'tooth_id': tid, 'condition_id': condition.id,
            'surfaces': self._surfaces_for(surfaces_by_tooth, tid) if condition.chart_style == 'fill' else False,
            'note': note or False,
        } for tid in tooth_ids]
        # a double click must not record the same finding twice
        active = {(f.tooth_id.id, f.condition_id.id, f.surfaces or False)
                  for f in self.finding_ids if f.state == 'active'}
        vals_list = [v for v in vals_list if (v['tooth_id'], v['condition_id'], v['surfaces'] or False) not in active]
        self.env['hms.dental.finding'].create(vals_list)
        if self.state == 'draft':
            self.state = 'diagnosis'
        return self._chart_payload()

    def chart_add_treatments(self, tooth_ids, procedure_id, surfaces_by_tooth=None, note=False):
        """Add a planned treatment: one line per tooth, or one line for whole-mouth procedures."""
        self.ensure_one()
        self._check_chart_editable()
        procedure = self.env['hms.dental.procedure'].browse(procedure_id).exists()
        if not procedure:
            raise UserError(_('Choose a procedure.'))
        if procedure.scope == 'mouth':
            vals_list = [{'case_id': self.id, 'procedure_id': procedure.id, 'note': note or False}]
        else:
            if not tooth_ids:
                raise UserError(_('Select the teeth for %s.', procedure.name))
            vals_list = [{'case_id': self.id, 'procedure_id': procedure.id, 'tooth_id': tid,
                          'surfaces': self._surfaces_for(surfaces_by_tooth, tid) if procedure.scope == 'surface'
                          else False,
                          'note': note or False} for tid in tooth_ids]
        # skip lines already open in the plan (same tooth, procedure and surfaces)
        open_lines = {(t.tooth_id.id or False, t.procedure_id.id, t.surfaces or False)
                      for t in self.treatment_ids if t.state in ('planned', 'in_progress')}
        vals_list = [v for v in vals_list
                     if (v.get('tooth_id', False), v['procedure_id'], v.get('surfaces') or False) not in open_lines]
        self.env['hms.dental.treatment'].create(vals_list)
        if self.state == 'draft':
            self.state = 'diagnosis'
        return self._chart_payload()

    def chart_remove_finding(self, finding_id):
        self.ensure_one()
        self._check_chart_editable()
        self.finding_ids.filtered(lambda f: f.id == finding_id).unlink()
        return self._chart_payload()

    def chart_treatment_action(self, treatment_id, action):
        """start / done / cancel / delete a treatment from the chart."""
        self.ensure_one()
        self._check_chart_editable()
        treatment = self.treatment_ids.filtered(lambda t: t.id == treatment_id)
        if not treatment:
            raise UserError(_('Treatment not found on this case.'))
        if action == 'start':
            treatment.action_start()
        elif action == 'done':
            treatment.action_done()
        elif action == 'cancel':
            treatment.action_cancel()
        elif action == 'delete':
            treatment.unlink()
        else:
            raise UserError(_('Unknown action %s.', action))
        return self._chart_payload()

    def _static_chart_rows(self):
        """Tooth chart for PDF reports and the portal: rows of {fdi, color, codes, cross}."""
        self.ensure_one()
        layout = {
            'up': ([18, 17, 16, 15, 14, 13, 12, 11], [21, 22, 23, 24, 25, 26, 27, 28]),
            'upp': ([55, 54, 53, 52, 51], [61, 62, 63, 64, 65]),
            'lop': ([85, 84, 83, 82, 81], [71, 72, 73, 74, 75]),
            'lo': ([48, 47, 46, 45, 44, 43, 42, 41], [31, 32, 33, 34, 35, 36, 37, 38]),
        }
        keys = {'permanent': ['up', 'lo'], 'primary': ['upp', 'lop'], 'mixed': ['up', 'upp', 'lop', 'lo']}[self.dentition]
        findings = self.finding_ids.filtered(lambda f: f.state == 'active')
        planned = self.treatment_ids.filtered(lambda t: t.state in ('planned', 'in_progress'))
        rows = []
        for key in keys:
            row = []
            for side in layout[key]:
                cells = []
                for number in side:
                    tooth_findings = findings.filtered(lambda f: f.tooth_id.fdi_number == str(number))
                    tooth_plan = planned.filtered(lambda t: t.tooth_id.fdi_number == str(number))
                    first = tooth_findings[:1]
                    cells.append({
                        'fdi': number,
                        'color': first.condition_id.color if first else '',
                        'cross': any(f.condition_id.chart_style == 'cross' for f in tooth_findings),
                        'codes': ' '.join(filter(None, (f.condition_id.code for f in tooth_findings))),
                        'plan': ' '.join(filter(None, (t.procedure_id.code for t in tooth_plan))),
                    })
                if len(side) < 8:  # milk teeth: pad the outer side so they sit under the matching adult teeth
                    pad = [None] * (8 - len(side))
                    cells = pad + cells if side is layout[key][0] else cells + pad
                row.append(cells)
            rows.append(row)
        return rows

    # ------------------------------------------------------------------
    # treatment board (client action)
    # ------------------------------------------------------------------
    @api.model
    def get_board_data(self, search='', state='active', dentist_id=False, date_from=False, date_to=False):
        domain = []
        if state == 'active':
            domain.append(('state', 'in', ('draft', 'diagnosis', 'treatment')))
        elif state:
            domain.append(('state', '=', state))
        if search:
            domain += ['|', '|', ('name', 'ilike', search), ('patient_id.name', 'ilike', search),
                       ('patient_id.mobile', 'ilike', search)]
        if dentist_id:
            domain.append(('dentist_id', '=', int(dentist_id)))
        if date_from:
            domain.append(('date', '>=', date_from))
        if date_to:
            domain.append(('date', '<=', f'{date_to} 23:59:59'))
        cases = self.search(domain, limit=80)
        states = dict(CASE_STATES)
        Treatment = self.env['hms.dental.treatment']
        today = fields.Date.context_today(self)
        return {
            'cases': [{'id': c.id, 'name': c.name, 'patient': c.patient_id.name, 'code': c.patient_id.code or '',
                       'dentist': c.dentist_id.name, 'state': c.state, 'state_label': states[c.state],
                       'date': fields.Date.to_string(fields.Datetime.context_timestamp(c, c.date).date()),
                       'progress': round(c.treatment_progress), 'alerts': c.medical_alert_summary or ''}
                      for c in cases],
            'dentists': [{'id': d.id, 'name': d.name} for d in self.env['hms.doctor'].search(
                [('is_dentist', '=', True), ('state', '=', 'active')])],
            'kpi': {
                'active': self.search_count([('state', 'in', ('draft', 'diagnosis', 'treatment'))]),
                'planned': Treatment.search_count([('state', '=', 'planned'), ('case_id.state', '!=', 'cancelled')]),
                'in_progress': Treatment.search_count([('state', '=', 'in_progress')]),
                'done_today': Treatment.search_count([('state', '=', 'done'), ('date_done', '>=', today)]),
                'to_bill': sum(Treatment.search([('state', '=', 'done'), ('bill_line_id', '=', False)]).mapped('price')),
            },
        }


class HmsDentalFinding(models.Model):
    _name = 'hms.dental.finding'
    _description = 'Dental Chart Finding'
    _order = 'date desc, id desc'

    case_id = fields.Many2one('hms.dental.case', required=True, ondelete='cascade', index=True)
    patient_id = fields.Many2one(related='case_id.patient_id', store=True, index=True)
    tooth_id = fields.Many2one('hms.dental.tooth', required=True, index=True)
    condition_id = fields.Many2one('hms.dental.condition', string='Finding', required=True)
    surfaces = fields.Char(help='Surface codes: M mesial, O occlusal/incisal, D distal, B buccal, L lingual')
    note = fields.Char()
    date = fields.Date(default=fields.Date.context_today)
    dentist_id = fields.Many2one('hms.doctor', default=lambda self: self._default_dentist())
    state = fields.Selection([('active', 'Present'), ('resolved', 'Treated / Resolved')], default='active',
                             required=True)
    treatment_id = fields.Many2one('hms.dental.treatment', string='Result Of', ondelete='set null',
                                   help='Treatment that wrote this finding on the chart.')

    @api.model
    def _default_dentist(self):
        case = self.env['hms.dental.case'].browse(self.env.context.get('default_case_id'))
        return case.dentist_id if case.exists() else False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('surfaces'):
                vals['surfaces'] = clean_surfaces(vals['surfaces'])
            if not vals.get('dentist_id') and vals.get('case_id'):
                vals['dentist_id'] = self.env['hms.dental.case'].browse(vals['case_id']).dentist_id.id
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('surfaces'):
            vals['surfaces'] = clean_surfaces(vals['surfaces'])
        return super().write(vals)


class HmsDentalTreatment(models.Model):
    _name = 'hms.dental.treatment'
    _description = 'Dental Treatment'
    _order = 'case_id, sequence, id'

    sequence = fields.Integer(default=10, help='Order / phase of the treatment plan.')
    case_id = fields.Many2one('hms.dental.case', required=True, ondelete='cascade', index=True)
    patient_id = fields.Many2one(related='case_id.patient_id', store=True, index=True)
    dentist_id = fields.Many2one('hms.doctor', string='Dentist', domain=[('is_dentist', '=', True)],
                                 compute='_compute_dentist', store=True, readonly=False, precompute=True)
    procedure_id = fields.Many2one('hms.dental.procedure', required=True)
    category = fields.Selection(related='procedure_id.category', store=True)
    tooth_id = fields.Many2one('hms.dental.tooth', index=True)
    surfaces = fields.Char()
    note = fields.Char()
    price = fields.Monetary(compute='_compute_price', store=True, readonly=False, precompute=True)
    currency_id = fields.Many2one(related='case_id.currency_id')
    state = fields.Selection(TREATMENT_STATES, default='planned', required=True, index=True, copy=False)
    date_planned = fields.Date(string='Planned For')
    date_start = fields.Datetime(string='Started', readonly=True, copy=False)
    date_done = fields.Datetime(string='Completed', readonly=True, copy=False, index=True)
    sessions = fields.Integer(compute='_compute_sessions', store=True, readonly=False, precompute=True)
    sessions_done = fields.Integer()
    bill_line_id = fields.Many2one('hms.bill.line', string='Bill Line', readonly=True, copy=False, ondelete='set null')
    bill_id = fields.Many2one(related='bill_line_id.bill_id', string='Bill')
    is_billed = fields.Boolean(compute='_compute_is_billed', store=True)
    case_state = fields.Selection(related='case_id.state', string='Case Status')

    @api.depends('case_id')
    def _compute_dentist(self):
        for line in self:
            if not line.dentist_id:
                line.dentist_id = line.case_id.dentist_id

    @api.depends('procedure_id')
    def _compute_price(self):
        for line in self:
            line.price = line.procedure_id.price

    @api.depends('procedure_id')
    def _compute_sessions(self):
        for line in self:
            line.sessions = line.procedure_id.sessions or 1

    @api.depends('bill_line_id', 'bill_line_id.state', 'bill_line_id.bill_id.state')
    def _compute_is_billed(self):
        for line in self:
            bl = line.bill_line_id
            line.is_billed = bool(bl) and bl.state != 'cancelled' and bl.bill_id.state != 'cancelled'

    @api.depends('procedure_id', 'tooth_id', 'surfaces')
    def _compute_display_name(self):
        for line in self:
            parts = [line.procedure_id.name or '']
            if line.tooth_id:
                parts.append(_('tooth %s', line.tooth_id.fdi_number) + (f" ({line.surfaces})" if line.surfaces else ''))
            line.display_name = ' - '.join(parts)

    @api.constrains('procedure_id', 'tooth_id')
    def _check_tooth(self):
        for line in self:
            if line.procedure_id.scope != 'mouth' and not line.tooth_id:
                raise ValidationError(_('%s needs a tooth.', line.procedure_id.name))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('surfaces'):
                vals['surfaces'] = clean_surfaces(vals['surfaces'])
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('surfaces'):
            vals['surfaces'] = clean_surfaces(vals['surfaces'])
        if {'price', 'procedure_id', 'tooth_id'} & set(vals) and self.filtered('is_billed'):
            raise UserError(_('Billed treatments cannot be changed.'))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_only_planned(self):
        for line in self:
            if line.is_billed or line.state in ('in_progress', 'done'):
                raise UserError(_('Started, completed or billed treatments cannot be deleted; cancel them instead '
                                  '(%s).', line.display_name))

    def _prepare_bill_line(self):
        self.ensure_one()
        label = self.display_name
        return {
            'product_id': self.procedure_id.product_id.id,
            'name': label,
            'quantity': 1,
            'price_unit': self.price,
            'category': 'dental',
            'department_id': self.case_id.department_id.id,
            'doctor_id': self.dentist_id.id,
        }

    def action_start(self):
        for line in self:
            if line.state != 'planned':
                raise UserError(_('Only planned treatments can be started.'))
            line.write({'state': 'in_progress', 'date_start': fields.Datetime.now()})
            if line.case_id.state in ('draft', 'diagnosis'):
                line.case_id.state = 'treatment'
        return True

    def action_done(self):
        for line in self:
            if line.state not in ('planned', 'in_progress'):
                raise UserError(_('Treatment %s is already finished.', line.display_name))
            line.write({'state': 'done', 'date_done': fields.Datetime.now(),
                        'date_start': line.date_start or fields.Datetime.now(),
                        'sessions_done': max(line.sessions_done, line.sessions)})
            line._update_chart_after_treatment()
            if line.case_id.state in ('draft', 'diagnosis'):
                line.case_id.state = 'treatment'
            line.case_id.message_post(body=_('Treatment done: %s', line.display_name))
        return True

    def action_cancel(self):
        for line in self:
            if line.is_billed:
                raise UserError(_('Treatment %s is billed; cancel the bill first.', line.display_name))
            line.state = 'cancelled'
        return True

    def action_reset(self):
        self.filtered(lambda l: l.state == 'cancelled').write({'state': 'planned'})
        return True

    def _update_chart_after_treatment(self):
        """Resolve the problems on the treated tooth and write the result (filled, missing, crown...)."""
        self.ensure_one()
        if not self.tooth_id:
            return
        Finding = self.env['hms.dental.finding']
        open_problems = Finding.search([
            ('patient_id', '=', self.patient_id.id), ('tooth_id', '=', self.tooth_id.id),
            ('state', '=', 'active'), ('condition_id.is_pathology', '=', True)])
        if self.surfaces:
            open_problems = open_problems.filtered(
                lambda f: not f.surfaces or set(f.surfaces) & set(self.surfaces))
        open_problems.write({'state': 'resolved'})
        result = self.procedure_id.result_condition_id
        if result:
            if result.chart_style in ('cross', 'ring', 'whole'):
                # a new crown / extraction replaces what was drawn on the tooth before
                Finding.search([('case_id', '=', self.case_id.id), ('tooth_id', '=', self.tooth_id.id),
                                ('state', '=', 'active')]).write({'state': 'resolved'})
            Finding.create({
                'case_id': self.case_id.id, 'tooth_id': self.tooth_id.id, 'condition_id': result.id,
                'surfaces': self.surfaces if result.chart_style == 'fill' else False,
                'treatment_id': self.id, 'dentist_id': self.dentist_id.id,
            })


class HmsDentalEscalation(models.Model):
    _name = 'hms.dental.escalation'
    _description = 'Dental Case Escalation'
    _order = 'date desc, id desc'

    case_id = fields.Many2one('hms.dental.case', required=True, ondelete='cascade', index=True)
    date = fields.Datetime(default=fields.Datetime.now, required=True)
    from_dentist_id = fields.Many2one('hms.doctor', string='From', required=True)
    to_dentist_id = fields.Many2one('hms.doctor', string='Escalated To', required=True)
    reason = fields.Text(required=True)
    user_id = fields.Many2one('res.users', string='By', default=lambda self: self.env.user, required=True)


SURFACE_HELP = ', '.join(f'{code} = {label}' for code, label in SURFACES)
