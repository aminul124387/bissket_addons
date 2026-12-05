"""Demo data that has to go through the real workflow (bills -> payments -> lab orders -> results).

Only called from demo/hms_demo_lab.xml, so it runs on demo databases (or when loaded by hand).
Everything is created with the normal business methods, so bills, journal entries, commissions,
samples and lab orders are consistent with each other.
"""
from datetime import timedelta

from odoo import api, fields, models

DEMO_FLAG = 'general_hospital_v_03.demo_lab_loaded'
DEMO_ADMISSION_FLAG = 'general_hospital_v_03.demo_admission_loaded'

# patient, referring doctor, tests, where the lab work stops, payment
LAB_SCENARIOS = [
    # waiting for sample collection
    ('karim', 'rahman', ['cbc', 'rbs', 'creatinine'], 'requested', ('cash', 1.0)),
    ('fatema', 'akter', ['tsh', 'hba1c'], 'requested', ('card', 1.0)),
    ('rina', 'sultana', ['urine_re', 'stool_re'], 'requested', ('cash', 0.5)),
    # sample collected, not yet received in the lab
    ('rakib', 'hossain', ['cbc', 'sgpt', 'hbsag'], 'collected', ('mfs', 1.0)),
    ('nusrat', 'begum', ['fbs', 'lipid'], 'collected', ('cash', 1.0)),
    # received in the lab, results pending (one sample was rejected and collected again)
    ('arif', 'chowdhury', ['electrolytes', 'creatinine'], 'in_lab', ('cash', 1.0)),
    ('sufia', 'islam', ['troponin', 'ecg'], 'in_lab_rejected', ('card', 1.0)),
    ('tanvir', 'ahmed', ['xray_chest', 'cbc'], 'in_lab', ('mfs', 1.0)),
    # results entered, waiting for the pathologist
    ('sabina', 'akter', ['cbc', 'hba1c', 'lipid'], 'result', ('cash', 1.0)),
    ('jamal', 'karim', ['usg_abdomen', 'sgpt'], 'result', ('cash', 1.0)),
    ('habib', 'alam', ['rbs', 'urine_re'], 'result', ('card', 1.0)),
    # verified, ready for delivery (one still has money due, so delivery is blocked until paid)
    ('maliha', 'sultana', ['tsh', 'cbc'], 'verified', ('cash', 1.0)),
    ('karim', 'hossain', ['ct_brain'], 'verified', ('cash', 0.6)),
    ('rakib', 'rahman', ['echo', 'troponin'], 'verified', ('mfs', 1.0)),
    # delivered to the patient
    ('fatema', 'begum', ['cbc', 'fbs', 'creatinine'], 'delivered', ('cash', 1.0)),
    ('arif', 'islam', ['lipid', 'hba1c'], 'delivered', ('card', 1.0)),
    ('nusrat', 'ahmed', ['xray_chest'], 'delivered', ('cash', 1.0)),
    ('habib', 'chowdhury', ['electrolytes', 'ecg'], 'delivered', ('mfs', 1.0)),
    # cancelled before the sample was taken
    ('tanvir', 'karim', ['hbsag'], 'cancelled', ('cash', 1.0)),
]

ORDER = ['requested', 'collected', 'in_lab', 'result', 'verified', 'delivered']


class HmsDemoData(models.AbstractModel):
    _name = 'hms.demo.data'
    _description = 'Hospital demo data generator'

    @api.model
    def _ref(self, name):
        return self.env.ref(f'general_hospital_v_03.{name}', raise_if_not_found=False)

    @api.model
    def _demo_value(self, result, index, abnormal):
        """A plausible value for one parameter: inside the range, or just outside it for abnormal reports."""
        param = result.parameter_id
        low, high = param.low, param.high
        if result.test_id.patient_gender == 'female' and (param.low_female or param.high_female):
            low, high = param.low_female, param.high_female
        if not high:
            return param.default_value or result.value or 'Negative'
        if abnormal and index % 2 == 0:
            value = high * 1.18 if index % 4 == 0 else low * 0.85
        else:
            value = low + (high - low) * (0.35 + 0.1 * (index % 4))
        digits = 0 if high >= 100 else 1 if high >= 10 else 2 if high >= 1 else 3
        return f'{value:.{digits}f}'

    @api.model
    def _fill_results(self, test, abnormal):
        for i, res in enumerate(test.result_ids.filtered(lambda r: not r.is_heading)):
            res.value = self._demo_value(res, i, abnormal)
        if test.report_type == 'text' and not test.report_html:
            test.report_html = '<p>Study done. Findings within normal limits.</p>'
        test.impression = 'Values outside the reference range are flagged; please correlate clinically.' \
            if abnormal else False

    @api.model
    def create_lab_demo(self):
        icp = self.env['ir.config_parameter'].sudo()
        if icp.get_param(DEMO_FLAG):
            return False
        admin = self.env.ref('base.user_admin')
        self = self.with_user(admin).with_company(admin.company_id)
        Bill = self.env['hms.bill'].with_context(hms_no_payment_wizard=True)
        Wizard = self.env['hms.sample.collect.wizard']
        now = fields.Datetime.now()
        for n, (patient, doctor, tests, stop, (method, paid_share)) in enumerate(LAB_SCENARIOS):
            patient_rec = self._ref(f'demo_patient_{patient}')
            products = [self._ref(f'demo_test_{t}') for t in tests]
            if not patient_rec or not all(products):
                continue
            bill = Bill.create({
                'bill_type': 'investigation', 'patient_id': patient_rec.id,
                'referred_by_id': self._ref(f'demo_doctor_{doctor}').id,
                'line_ids': [(0, 0, {'product_id': p.id}) for p in products],
            })
            bill.action_confirm()
            if bill.amount_due:
                bill._register_payment(round(bill.amount_due * paid_share), method,
                                       reference=False if method == 'cash' else f'DEMO{n:04d}')
            lab_tests = bill.lab_test_ids
            started = now - timedelta(hours=(len(LAB_SCENARIOS) - n) * 2)
            lab_tests.write({'request_datetime': started, 'is_urgent': n % 5 == 0})
            if stop == 'cancelled':
                lab_tests.action_cancel()
                continue
            target = 'in_lab' if stop == 'in_lab_rejected' else stop
            level = ORDER.index(target)
            # sample collection (only tests that need a sample are waiting for it)
            waiting = lab_tests.filtered(lambda t: t.state == 'requested')
            if level >= 1 and waiting:
                Wizard.create({'test_ids': [(6, 0, waiting.ids)], 'print_labels': False,
                               'collection_site': 'ward' if n % 4 == 0 else 'opd',
                               'fasting': any(t in ('fbs', 'lipid') for t in tests)}).action_collect()
            if stop == 'in_lab_rejected':
                first = lab_tests.sample_id[:1]
                first.rejection_reason = 'Haemolysed sample'
                first.action_reject()
                Wizard.create({'test_ids': [(6, 0, lab_tests.filtered(lambda t: t.state == 'requested').ids)],
                               'print_labels': False, 'note': 'Recollected after haemolysis'}).action_collect()
            if level >= 2:
                lab_tests.sample_id.filtered(lambda s: s.state == 'collected').action_receive()
                lab_tests.filtered(lambda t: t.state == 'collected').action_receive()
            if level >= 3:
                for i, test in enumerate(lab_tests):
                    self._fill_results(test, abnormal=(n + i) % 3 == 0)
                lab_tests.action_submit_result()
            if level >= 4:
                lab_tests.action_verify()
            if level >= 5:
                lab_tests.write({'delivered_to': 'Self'})
                lab_tests.action_deliver()
        icp.set_param(DEMO_FLAG, '1')
        return True

    # ------------------------------------------------------------------
    # admissions (IPD) + revised / cancelled investigations
    # ------------------------------------------------------------------
    @api.model
    def _reason(self, name):
        return self._ref(f'cancel_reason_{name}') or self.env['hms.cancel.reason']

    @api.model
    def _add_charges(self, adm, items, when):
        """items: (product xml id, quantity, source)."""
        Charge = self.env['hms.admission.charge']
        for xmlid, qty, source in items:
            product = self._ref(xmlid)
            if product:
                Charge.create({'admission_id': adm.id, 'product_id': product.id, 'quantity': qty, 'source': source,
                               'date': when, 'doctor_id': adm.doctor_id.id})

    @api.model
    def _admit(self, patient, doctor, bed, days_ago, adm_type='general', package=False, complaint=False,
               diagnosis=False, attendant=False):
        now = fields.Datetime.now()
        patient_rec, bed_rec = self._ref(f'demo_patient_{patient}'), self._ref(f'demo_bed_{bed}')
        doctor_rec = self._ref(f'demo_doctor_{doctor}')
        if not (patient_rec and bed_rec and doctor_rec) or bed_rec.state != 'available':
            return self.env['hms.admission']
        attendant = attendant or ('Spouse', '01710000000')
        adm = self.env['hms.admission'].create({
            'patient_id': patient_rec.id, 'doctor_id': doctor_rec.id, 'department_id': doctor_rec.department_id.id,
            'bed_id': bed_rec.id, 'admission_type': adm_type, 'admission_datetime': now - timedelta(days=days_ago),
            'package_id': self._ref(package).id if package else False,
            'chief_complaint': complaint, 'provisional_diagnosis': diagnosis,
            'attendant_name': f'{attendant[0]} of {patient_rec.name}', 'attendant_relation': attendant[0],
            'attendant_phone': attendant[1],
        })
        return adm

    @api.model
    def _discharge(self, adm, days_ago, method='cash', diagnosis=False, refund_excess=True):
        adm.write({'discharge_datetime': fields.Datetime.now() - timedelta(days=days_ago),
                   'final_diagnosis': diagnosis or adm.provisional_diagnosis, 'condition_on_discharge': 'Improved',
                   'discharge_advice': '<p>Continue medicines as advised. Review in OPD after 7 days.</p>',
                   'follow_up_date': fields.Date.context_today(self) + timedelta(days=5)})
        adm.action_prepare_bill()
        bill = adm.bill_id.with_context(hms_no_payment_wizard=True)
        bill.action_confirm()
        if bill.state != 'confirmed':
            return
        if bill.amount_due > 0:
            bill._register_payment(bill.amount_due, method)
        if refund_excess and adm._unapplied_advance() > 0:
            adm._refund_advance(adm._unapplied_advance(), 'cash', 'Excess advance returned at discharge')
        adm.action_discharge()

    @api.model
    def create_admission_demo(self):
        icp = self.env['ir.config_parameter'].sudo()
        if icp.get_param(DEMO_ADMISSION_FLAG):
            return False
        admin = self.env.ref('base.user_admin')
        self = self.with_user(admin).with_company(admin.company_id)
        now = fields.Datetime.now()
        Wizard = self.env['hms.sample.collect.wizard']
        Bill = self.env['hms.bill'].with_context(hms_no_payment_wizard=True)

        # 1. medicine ward: running charges, ward investigations collected at bedside, advance
        adm = self._admit('karim', 'rahman', 'gw_male_1', 3, complaint='Fever and cough for 5 days',
                          diagnosis='Community acquired pneumonia', attendant=('Son', '01711000001'))
        if adm:
            adm.action_admit()
            adm._register_advance(5000, 'cash', date=(now - timedelta(days=3)).date())
            self._add_charges(adm, [('product_doctor_visit', 3, 'doctor_visit'), ('demo_med_ceftriaxone', 6, 'medicine'),
                                    ('demo_med_napa', 10, 'medicine'), ('demo_svc_nebulization', 4, 'service'),
                                    ('demo_test_cbc', 1, 'investigation'), ('demo_test_creatinine', 1, 'investigation'),
                                    ('demo_test_xray_chest', 1, 'investigation')], now - timedelta(days=2))
            waiting = adm.lab_test_ids.filtered(lambda t: t.state == 'requested' and t.sample_required)
            if waiting:
                Wizard.create({'test_ids': [(6, 0, waiting.ids)], 'print_labels': False,
                               'collection_site': 'ward'}).action_collect()

        # 2. maternity with a package (cabin days included)
        adm = self._admit('fatema', 'akter', 'cabin_ac_1', 1, adm_type='maternity', package='demo_pkg_nvd',
                          complaint='Labour pain, 39 weeks', diagnosis='Term pregnancy in labour',
                          attendant=('Husband', '01711000002'))
        if adm:
            adm.action_admit()
            adm._register_advance(25000, 'card', reference='DEMO-ADV-02', date=(now - timedelta(days=1)).date())
            self._add_charges(adm, [('product_doctor_visit', 1, 'doctor_visit'), ('demo_test_cbc', 1, 'investigation')],
                              now - timedelta(hours=20))

        # 3. emergency to ICU, then shifted to a cabin
        adm = self._admit('rakib', 'alam', 'icu_1', 4, adm_type='emergency', complaint='Road traffic accident',
                          diagnosis='Head injury, observation', attendant=('Brother', '01711000003'))
        if adm:
            adm.action_admit()
            adm._register_advance(30000, 'mfs', reference='DEMO-BKASH-03', date=(now - timedelta(days=4)).date())
            self._add_charges(adm, [('demo_svc_oxygen', 24, 'service'), ('demo_svc_monitor', 1, 'service'),
                                    ('demo_test_ct_brain', 1, 'investigation'), ('demo_test_electrolytes', 1, 'investigation')],
                              now - timedelta(days=4))
            cabin = self._ref('demo_bed_cabin_nonac_1')
            if cabin and cabin.state == 'available':
                adm.transfer_bed(cabin, now - timedelta(days=2), 'Stable for 48 hours, shifted out of ICU')
            self._add_charges(adm, [('product_doctor_visit', 2, 'doctor_visit'), ('demo_svc_dressing', 2, 'procedure')],
                              now - timedelta(days=1))

        # 4. cardiac patient in CCU
        adm = self._admit('sufia', 'islam', 'ccu_1', 2, adm_type='emergency', complaint='Chest pain',
                          diagnosis='Acute coronary syndrome', attendant=('Daughter', '01711000004'))
        if adm:
            adm.action_admit()
            adm._register_advance(20000, 'cash', date=(now - timedelta(days=2)).date())
            self._add_charges(adm, [('demo_svc_monitor', 1, 'service'), ('demo_med_ecosprin', 2, 'medicine'),
                                    ('demo_med_clopid', 2, 'medicine'), ('demo_test_troponin', 1, 'investigation'),
                                    ('demo_test_ecg', 1, 'investigation')], now - timedelta(days=2))

        # 5. surgery package, discharged (advance used, rest paid)
        adm = self._admit('arif', 'hossain', 'gw_male_2', 5, adm_type='surgery', package='demo_pkg_appendix',
                          complaint='Right lower abdominal pain', diagnosis='Acute appendicitis',
                          attendant=('Wife', '01711000005'))
        if adm:
            adm.write({'operation_date': (now - timedelta(days=4)).date(), 'operation_name': 'Laparoscopic appendectomy',
                       'treatment': '<p>Laparoscopic appendectomy done under GA. Uneventful recovery.</p>'})
            adm.action_admit()
            adm._register_advance(40000, 'cash', date=(now - timedelta(days=5)).date())
            self._add_charges(adm, [('demo_svc_ot_charge', 1, 'procedure'), ('demo_svc_surgeon_fee', 1, 'procedure'),
                                    ('demo_svc_anaesthesia', 1, 'procedure'), ('demo_svc_dressing', 2, 'procedure'),
                                    ('demo_med_ceftriaxone', 4, 'medicine')],
                              now - timedelta(days=4))
            self._discharge(adm, 2, diagnosis='Acute appendicitis - operated')

        # 6. discharged with excess advance refunded
        adm = self._admit('nusrat', 'rahman', 'gw_female_1', 6, complaint='Vomiting and loose motion',
                          diagnosis='Acute gastroenteritis', attendant=('Mother', '01711000006'))
        if adm:
            adm.action_admit()
            adm._register_advance(20000, 'cash', date=(now - timedelta(days=6)).date())
            self._add_charges(adm, [('demo_med_ns', 4, 'medicine'), ('demo_med_ondansetron', 3, 'medicine'),
                                    ('product_doctor_visit', 2, 'doctor_visit')], now - timedelta(days=5))
            self._discharge(adm, 4, diagnosis='Acute gastroenteritis with dehydration')

        # 7. final bill prepared, waiting for payment
        adm = self._admit('jamal', 'karim', 'gw_male_3', 2, complaint='Fall from height, wrist pain',
                          diagnosis='Fracture distal radius', attendant=('Son', '01711000007'))
        if adm:
            adm.action_admit()
            self._add_charges(adm, [('demo_svc_ot_charge', 1, 'procedure'), ('demo_svc_dressing', 1, 'procedure'),
                                    ('demo_test_xray_chest', 1, 'investigation')], now - timedelta(days=1))
            adm.discharge_datetime = now
            adm.action_prepare_bill()

        # 8. booked, not yet admitted
        self._admit('habib', 'rahman', 'gw_male_4', 0, complaint='Planned admission for diabetic control',
                    diagnosis='Uncontrolled type 2 diabetes', attendant=('Wife', '01711000008'))

        # 9. cancelled admission with reason and remarks
        adm = self._admit('tanvir', 'alam', 'gw_male_5', 0, adm_type='emergency', complaint='Severe headache',
                          attendant=('Father', '01711000009'))
        if adm:
            adm.admission_datetime = now - timedelta(hours=6)
            adm.action_admit()
            adm.action_cancel(remarks='Attendant took the patient to a neuro-specialised hospital before the work-up. '
                                      'No advance was taken; bed released.', reason=self._reason('referred'))

        # 10. revised admission (consultant / department / type corrected)
        adm = self._admit('sabina', 'rahman', 'gw_female_2', 2, complaint='Palpitation and breathlessness',
                          diagnosis='Hypertension', attendant=('Husband', '01711000010'))
        if adm:
            adm.action_admit()
            adm._register_advance(10000, 'cash', date=(now - timedelta(days=2)).date())
            cardio = self._ref('demo_doctor_islam')
            adm._revise({'doctor_id': cardio.id, 'department_id': cardio.department_id.id,
                         'admission_type': 'emergency', 'provisional_diagnosis': 'Atrial fibrillation'},
                        'Patient was admitted under Medicine by mistake at night; transferred to Cardiology unit '
                        'as advised by the duty doctor.', self._reason('ward_change'))

        # 11. admitted patient with a separate investigation bill and a cancelled ward test
        adm = self._admit('maliha', 'ahmed', 'cabin_vip_1', 1, complaint='Sudden weakness of left side',
                          diagnosis='Suspected stroke', attendant=('Brother', '01711000011'))
        if adm:
            adm.action_admit()
            adm._register_advance(30000, 'card', reference='DEMO-ADV-11', date=(now - timedelta(days=1)).date())
            order = self.env['hms.investigation.order.wizard'].create({
                'admission_id': adm.id, 'billing_mode': 'separate', 'is_urgent': True,
                'product_ids': [(6, 0, [p.id for p in (self._ref('demo_test_ct_brain'), self._ref('demo_test_electrolytes')) if p])],
            })
            bill = Bill.browse(order.action_order()['res_id'])
            bill.action_confirm()
            if bill.amount_due:
                bill._register_payment(bill.amount_due, 'card', reference='DEMO-INV-11')
            self._add_charges(adm, [('demo_test_lipid', 1, 'investigation'), ('demo_test_hba1c', 1, 'investigation')],
                              now - timedelta(hours=12))
            lipid = adm.lab_test_ids.filtered(lambda t: t.product_id == self._ref('demo_test_lipid'))
            lipid._cancel_with_remarks('Patient was not fasting; doctor will re-order the lipid profile after '
                                       'overnight fasting.', self._reason('sample'))

        # 12. investigation bill revised: stool R/E removed, HbA1c added (paid, samples already collected)
        rina, products = self._ref('demo_patient_rina'), [self._ref(f'demo_test_{t}') for t in ('cbc', 'tsh', 'stool_re')]
        if rina and all(products):
            bill = Bill.create({'bill_type': 'investigation', 'patient_id': rina.id,
                                'referred_by_id': self._ref('demo_doctor_sultana').id,
                                'line_ids': [(0, 0, {'product_id': p.id}) for p in products]})
            bill.action_confirm()
            bill._register_payment(bill.amount_due, 'cash')
            Wizard.create({'test_ids': [(6, 0, bill.lab_test_ids.filtered(lambda t: t.state == 'requested').ids)],
                           'print_labels': False}).action_collect()
            stool = bill.line_ids.filtered(lambda l: l.product_id == products[2])
            bill._revise(stool, self._ref('demo_test_hba1c'),
                         'Doctor reviewed the history by phone: stool test not needed, HbA1c added for diabetes '
                         'screening. Patient agreed to pay the difference.', self._reason('doctor_advice'))
            new = bill.revision_ids[:1]
            if new and new.amount_due:
                new._register_payment(new.amount_due, 'cash')

        # 13. one item cancelled (ECG machine down), money for it refunded
        habib, products = self._ref('demo_patient_habib'), [self._ref(f'demo_test_{t}') for t in ('fbs', 'lipid', 'ecg')]
        if habib and all(products):
            bill = Bill.create({'bill_type': 'investigation', 'patient_id': habib.id,
                                'referred_by_id': self._ref('demo_doctor_rahman').id,
                                'line_ids': [(0, 0, {'product_id': p.id}) for p in products]})
            bill.action_confirm()
            bill._register_payment(bill.amount_due, 'cash')
            self.env['hms.bill.cancel.wizard'].create({
                'bill_id': bill.id, 'mode': 'lines',
                'line_ids': [(6, 0, bill.line_ids.filtered(lambda l: l.product_id == products[2]).ids)],
                'reason_id': self._reason('test_unavailable').id, 'refund_method': 'cash',
                'reason': 'ECG machine under service today; ECG money returned, patient will come tomorrow.',
            }).action_confirm()

        # 14. whole investigation bill cancelled and refunded
        jamal, product = self._ref('demo_patient_jamal'), self._ref('demo_test_usg_abdomen')
        if jamal and product:
            bill = Bill.create({'bill_type': 'investigation', 'patient_id': jamal.id,
                                'referred_by_id': self._ref('demo_doctor_karim').id,
                                'line_ids': [(0, 0, {'product_id': product.id})]})
            bill.action_confirm()
            bill._register_payment(bill.amount_due, 'mfs', reference='DEMO-NAGAD-14')
            self.env['hms.bill.cancel.wizard'].create({
                'bill_id': bill.id, 'mode': 'full', 'reason_id': self._reason('patient_request').id,
                'refund_method': 'cash', 'approved_by': 'Duty Manager',
                'reason': 'Patient decided to do the ultrasound after admission instead; full refund given in cash.',
            }).action_confirm()
        icp.set_param(DEMO_ADMISSION_FLAG, '1')
        return True
