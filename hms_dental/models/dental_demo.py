"""Demo dental cases that go through the real workflow (chart, plan, treatment, bill, payment)."""
from datetime import timedelta

from odoo import api, fields, models

DEMO_FLAG = 'hms_dental.demo_loaded'

# patient, dentist, stage, findings (tooth, condition, surfaces), treatments (tooth, procedure, surfaces, state)
SCENARIOS = [
    ('karim', 'hasan', 'done', 30,
     [('36', 'caries', 'MO'), ('46', 'caries', 'O')],
     [('36', 'composite', 'MO', 'done'), ('46', 'composite', 'O', 'done'), (None, 'scaling', '', 'done')]),
    ('fatema', 'sultana', 'treatment', 12,
     [('26', 'abscess', ''), ('15', 'caries', 'DO'), ('37', 'missing', '')],
     [('15', 'composite', 'DO', 'done'), ('26', 'rct_molar', '', 'in_progress'), ('26', 'crown_pfm', '', 'planned')]),
    ('rakib', 'hasan', 'diagnosis', 2,
     [('17', 'caries', 'O'), ('38', 'impacted', ''), ('48', 'impacted', '')],
     [(None, 'opg', '', 'planned'), ('38', 'surgical_extraction', '', 'planned'),
      ('48', 'surgical_extraction', '', 'planned'), ('17', 'gic', 'O', 'planned')]),
    ('child', 'hasan', 'treatment', 5,
     [('74', 'caries', 'O'), ('84', 'caries', 'MO')],
     [('74', 'pulpotomy', '', 'done'), ('84', 'gic', 'MO', 'planned'), ('36', 'sealant', '', 'planned'),
      (None, 'fluoride', '', 'planned')]),
    ('arif', 'hasan', 'escalated', 1,
     [('11', 'fracture', 'OM'), ('21', 'filled_composite', 'M')],
     [('11', 'rct_anterior', '', 'planned'), ('11', 'crown_zirconia', '', 'planned')]),
    ('nusrat', 'sultana', 'draft', 0, [], []),
]


class HmsDentalDemo(models.AbstractModel):
    _name = 'hms.dental.demo'
    _description = 'Dental demo data generator'

    @api.model
    def _ref(self, xmlid):
        return self.env.ref(xmlid, raise_if_not_found=False)

    @api.model
    def create_demo(self):
        icp = self.env['ir.config_parameter'].sudo()
        if icp.get_param(DEMO_FLAG):
            return False
        admin = self.env.ref('base.user_admin')
        self = self.with_user(admin).with_company(admin.company_id)
        Case = self.env['hms.dental.case']
        Tooth = self.env['hms.dental.tooth']
        now = fields.Datetime.now()
        for patient_key, dentist_key, stage, days_ago, findings, treatments in SCENARIOS:
            patient = self._ref(f'hms_dental.demo_patient_{patient_key}') \
                or self._ref(f'general_hospital_v_03.demo_patient_{patient_key}')
            dentist = self._ref(f'hms_dental.demo_dentist_{dentist_key}')
            if not patient or not dentist:
                continue
            case = Case.create({
                'patient_id': patient.id, 'dentist_id': dentist.id, 'date': now - timedelta(days=days_ago),
                'chief_complaint': {
                    'karim': 'Food lodgement and sensitivity in lower back teeth.',
                    'fatema': 'Severe pain and swelling upper left back tooth.',
                    'rakib': 'Pain behind the last lower teeth while chewing.',
                    'child': 'Child complains of pain while eating sweets.',
                    'arif': 'Front tooth broken after a fall.',
                    'nusrat': 'Wants a check-up and cleaning.',
                }.get(patient_key),
                'oral_hygiene': 'fair' if patient_key != 'karim' else 'good',
            })
            if not findings and not treatments:
                continue
            case.action_start_diagnosis()
            for fdi, cond, surfaces in findings:
                tooth = Tooth.search([('fdi_number', '=', fdi)], limit=1)
                case.chart_add_findings(tooth.ids, self._ref(f'hms_dental.condition_{cond}').id, {str(tooth.id): surfaces})
            case.diagnosis = {
                'karim': 'Occlusal and proximal caries 36, occlusal caries 46. Generalised mild calculus.',
                'fatema': 'Acute periapical abscess 26. Proximal caries 15. 37 missing.',
                'rakib': 'Mesioangular impacted 38 and 48. Occlusal caries 17.',
                'child': 'Deep caries 74 with pulp involvement, caries 84.',
                'arif': 'Complicated crown fracture 11 (pulp exposed).',
            }.get(patient_key)
            case.action_diagnosis_done()
            for fdi, proc, surfaces, _state in treatments:
                tooth = Tooth.search([('fdi_number', '=', fdi)], limit=1) if fdi else Tooth
                case.chart_add_treatments(tooth.ids, self._ref(f'hms_dental.procedure_{proc}').id,
                                          {str(tooth.id): surfaces} if tooth else {})
            if stage in ('treatment', 'done'):
                case.action_start_treatment()
            lines = case.treatment_ids.sorted('id')
            for line, (_fdi, _proc, _surf, state) in zip(lines, treatments):
                if state == 'in_progress':
                    line.action_start()
                elif state == 'done':
                    line.action_done()
            if case.treatment_ids.filtered(lambda t: t.state == 'done' and not t.is_billed):
                case.action_bill_done_treatments()
                for bill in case.bill_ids.filtered(lambda b: b.state == 'confirmed' and b.amount_due > 0):
                    bill._register_payment(bill.amount_due if patient_key == 'karim' else round(bill.amount_due / 2),
                                           'cash')
            if stage == 'done':
                case.action_done()
            if stage == 'escalated':
                self.env['hms.dental.escalate.wizard'].create({
                    'case_id': case.id, 'to_dentist_id': self._ref('hms_dental.demo_dentist_sultana').id,
                    'reason': 'Complicated fracture with pulp exposure: root canal by the endodontist.',
                }).action_escalate()
            if stage in ('treatment', 'diagnosis'):
                case.next_visit_date = fields.Date.context_today(self) + timedelta(days=7)
        # online requests: one confirmed, two waiting for the reception
        confirmed = self._ref('hms_dental.demo_request_confirmed')
        if confirmed and confirmed.state == 'new':
            confirmed.action_confirm()
        icp.set_param(DEMO_FLAG, '1')
        return True
