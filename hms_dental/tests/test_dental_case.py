from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import DentalCommon


@tagged('post_install', '-at_install', 'hms_dental')
class TestDentalCase(DentalCommon):

    def test_teeth_and_dentition(self):
        self.assertEqual(self.Tooth.search_count([('is_primary', '=', False)]), 32)
        self.assertEqual(self.Tooth.search_count([('is_primary', '=', True)]), 20)
        self.assertEqual(self.t36.universal_number, '19')
        case = self._case()
        self.assertEqual(case.dentition, 'permanent')
        self.assertIn('Diabetes', case.medical_alert_summary)
        payload = case.get_chart_data()
        self.assertEqual(len(payload['teeth']), 52, 'all teeth sent; the widget picks rows by dentition')
        self.assertEqual(payload['case']['dentition'], 'permanent')
        self.patient.age_years = 8
        self.assertEqual(self._case().dentition, 'mixed')

    def test_chart_findings_and_plan(self):
        case = self._case()
        case.action_start_diagnosis()
        case.chart_add_findings([self.t36.id, self.t46.id], self.caries.id,
                                {str(self.t36.id): 'OM', str(self.t46.id): 'xx'}, 'deep')
        self.assertEqual(len(case.finding_ids), 2)
        self.assertEqual(case.finding_ids.filtered(lambda f: f.tooth_id == self.t36).surfaces, 'MO')
        self.assertFalse(case.finding_ids.filtered(lambda f: f.tooth_id == self.t46).surfaces)
        case.chart_add_treatments([self.t36.id, self.t46.id], self.composite.id, {str(self.t36.id): 'MO'})
        case.chart_add_treatments([self.t36.id, self.t46.id], self.scaling.id, {})
        self.assertEqual(len(case.treatment_ids), 3, 'two tooth lines + one whole-mouth line')
        self.assertFalse(case.treatment_ids.filtered(lambda t: t.procedure_id == self.scaling).tooth_id)
        self.assertEqual(case.amount_planned, self.composite.price * 2 + self.scaling.price)
        with self.assertRaises(ValidationError):
            self.env['hms.dental.treatment'].create({'case_id': case.id, 'procedure_id': self.composite.id})

    def test_done_treatment_updates_chart_and_bills(self):
        case = self._case()
        case.chart_add_findings([self.t36.id], self.caries.id, {str(self.t36.id): 'MO'})
        case.chart_add_treatments([self.t36.id], self.composite.id, {str(self.t36.id): 'MO'})
        case.chart_add_treatments([self.t46.id], self.extraction.id, {})
        case.action_start_treatment()
        filling = case.treatment_ids.filtered(lambda t: t.procedure_id == self.composite)
        case.chart_treatment_action(filling.id, 'done')
        self.assertEqual(filling.state, 'done')
        caries = case.finding_ids.filtered(lambda f: f.condition_id == self.caries)
        self.assertEqual(caries.state, 'resolved')
        result = case.finding_ids.filtered(lambda f: f.condition_id == self.composite.result_condition_id)
        self.assertEqual(result.state, 'active')
        self.assertEqual(result.surfaces, 'MO')
        with self.assertRaises(UserError):
            case.action_done()  # extraction still planned
        # bill the completed filling
        self.assertEqual(case.amount_to_bill, self.composite.price)
        case.action_bill_done_treatments()
        self.assertEqual(len(case.bill_ids), 1)
        bill = case.bill_ids
        self.assertEqual(bill.bill_type, 'dental')
        self.assertEqual(bill.state, 'confirmed')
        self.assertTrue(filling.is_billed)
        self.assertEqual(case.amount_to_bill, 0)
        with self.assertRaises(UserError):
            filling.write({'price': 1})
        # extraction done -> tooth extracted (cross) -> closing the case bills it
        extraction = case.treatment_ids - filling
        extraction.action_done()
        case.action_done()
        self.assertEqual(case.state, 'done')
        self.assertEqual(len(case.bill_ids), 2)
        self.assertTrue(extraction.is_billed)
        self.assertEqual(case.amount_billed, self.composite.price + self.extraction.price)
        self.assertIn('dental', bill.line_ids.mapped('category'))

    def test_delete_rules_and_escalation(self):
        case = self._case()
        case.chart_add_treatments([self.t36.id], self.composite.id, {})
        line = case.treatment_ids
        line.action_start()
        with self.assertRaises(UserError):
            line.unlink()
        case.chart_treatment_action(line.id, 'cancel')
        self.assertEqual(line.state, 'cancelled')
        case.chart_treatment_action(line.id, 'delete')
        self.assertFalse(line.exists())
        case.chart_add_treatments([self.t36.id], self.composite.id, {})
        wiz = self.env['hms.dental.escalate.wizard'].create({
            'case_id': case.id, 'to_dentist_id': self.dentist2.id, 'reason': 'Root canal needed',
            'move_open_treatments': True,
        })
        wiz.action_escalate()
        self.assertEqual(case.dentist_id, self.dentist2)
        self.assertEqual(case.escalation_ids.from_dentist_id, self.dentist)
        self.assertEqual(case.treatment_ids.dentist_id, self.dentist2)

    def test_appointment_and_prescription(self):
        appt = self.env['hms.appointment'].create({
            'patient_id': self.patient.id, 'doctor_id': self.dentist.id,
        })
        self.assertTrue(appt.is_dental)
        appt.action_confirm()
        action = appt.action_dental_case()
        case = self.env['hms.dental.case'].browse(action['res_id'])
        self.assertEqual(case.appointment_id, appt)
        self.assertEqual(appt.action_dental_case()['res_id'], case.id, 'reuses the open case')
        presc_action = case.action_prescription()
        self.assertEqual(presc_action['res_model'], 'hms.prescription')

    def test_reports_render(self):
        case = self._case()
        case.chart_add_findings([self.t36.id], self.caries.id, {})
        case.chart_add_treatments([self.t36.id], self.composite.id, {})
        for ref in ('hms_dental.action_report_dental_case', 'hms_dental.action_report_dental_plan'):
            html, _fmt = self.env['ir.actions.report']._render_qweb_html(ref, case.ids)
            self.assertIn(b'36', html)
            self.assertIn(case.name.encode(), html)

    def test_board_data(self):
        case = self._case()
        case.chart_add_treatments([self.t36.id], self.composite.id, {})
        data = self.env['hms.dental.case'].get_board_data(search='Test Dental', state='active')
        self.assertIn(case.id, [c['id'] for c in data['cases']])
        self.assertGreaterEqual(data['kpi']['planned'], 1)

    def test_no_duplicate_on_double_click(self):
        case = self._case()
        for _i in range(2):
            case.chart_add_findings([self.t36.id], self.caries.id, {str(self.t36.id): 'MO'})
            case.chart_add_treatments([self.t36.id], self.composite.id, {str(self.t36.id): 'MO'})
            case.chart_add_treatments([], self.scaling.id, {})
        self.assertEqual(len(case.finding_ids), 1)
        self.assertEqual(len(case.treatment_ids), 2)
        # a different surface is a new line
        case.chart_add_treatments([self.t36.id], self.composite.id, {str(self.t36.id): 'B'})
        self.assertEqual(len(case.treatment_ids), 3)
