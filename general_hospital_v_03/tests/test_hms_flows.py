from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from .common import HmsCommon


@tagged('post_install', '-at_install', 'hms')
class TestHmsFlows(HmsCommon):

    # ------------------------------------------------------------------ OPD
    def test_01_appointment_invoice_payment_commission(self):
        self.env['hms.commission.rule'].create({
            'doctor_id': self.doctor.id, 'role': 'consultant', 'category': 'opd', 'compute_type': 'percent', 'value': 80})
        appt = self.env['hms.appointment'].create({'patient_id': self.patient.id, 'doctor_id': self.doctor.id})
        self.assertEqual(appt.fee, 1000)
        appt.action_confirm()
        self.assertEqual(appt.state, 'confirmed')
        self.assertEqual(appt.serial_no, 1)
        bill = appt.bill_id
        self.assertEqual(bill.state, 'confirmed')
        self.assertEqual(bill.move_id.state, 'posted')
        self.assertEqual(bill.move_id.amount_total, 1000)
        self.assertEqual(bill.amount_due, 1000)

        pay = bill._register_payment(1000, 'cash')
        self.assertEqual(pay.journal_id, self.company.hms_cash_journal_id)
        self.assertEqual(bill.amount_due, 0)
        self.assertEqual(bill.payment_status, 'paid')

        comm = bill.commission_ids
        self.assertEqual(len(comm), 1)
        self.assertEqual(comm.amount, 800)
        # second appointment same doctor/day gets serial 2 and is a follow-up at the reduced fee
        appt2 = self.env['hms.appointment'].create({'patient_id': self.patient.id, 'doctor_id': self.doctor.id})
        self.assertEqual(appt2.visit_type, 'follow_up')
        self.assertEqual(appt2.fee, 500)
        appt2.action_confirm()
        self.assertEqual(appt2.serial_no, 2)

        # commission payout creates a vendor bill and marks commission billed
        comm.action_create_vendor_bill()
        self.assertEqual(comm.state, 'billed')
        self.assertEqual(comm.move_id.move_type, 'in_invoice')
        self.assertEqual(comm.move_id.amount_total, 800)

    # ------------------------------------------------------------ investigation
    def _investigation_bill(self, **kw):
        vals = {'bill_type': 'investigation', 'patient_id': self.patient.id,
                'line_ids': [(0, 0, {'product_id': self.cbc.id}), (0, 0, {'product_id': self.xray.id})]}
        vals.update(kw)
        return self.env['hms.bill'].create(vals)

    def test_02_investigation_discount_broker_lab(self):
        self.env['hms.commission.rule'].create([
            {'broker_id': self.broker.id, 'category': 'investigation', 'compute_type': 'percent', 'value': 20},
            {'doctor_id': self.ref_doctor.id, 'role': 'referral', 'category': 'investigation',
             'compute_type': 'percent', 'value': 30},
        ])
        bill = self._investigation_bill(broker_id=self.broker.id, referred_by_id=self.ref_doctor.id,
                                        discount_type='percent', discount_value=10, discount_reason='Poor patient')
        self.assertEqual(bill.amount_gross, 1300)
        self.assertEqual(bill.amount_discount, 130)
        self.assertEqual(bill.amount_patient, 1170)
        bill.with_context(hms_no_payment_wizard=True).action_confirm()   # admin: auto-approved
        self.assertEqual(bill.state, 'confirmed')
        self.assertEqual(bill.move_id.amount_total, 1170)
        # commission on net (after discount): broker 20%, referrer 30% of 1170
        by_type = {c.beneficiary_type: sum(bill.commission_ids.filtered(lambda x: x.beneficiary_type == c.beneficiary_type).mapped('amount'))
                   for c in bill.commission_ids}
        self.assertAlmostEqual(by_type['broker'], 234)
        self.assertAlmostEqual(by_type['doctor'], 351)

        # only the CBC is a lab test with sample; it goes through the digital lab
        test = bill.lab_test_ids
        self.assertEqual(len(test), 1)
        self.assertEqual(test.state, 'requested')
        wiz = self.env['hms.sample.collect.wizard'].create({'test_ids': [(6, 0, test.ids)], 'print_labels': False})
        wiz.action_collect()
        self.assertEqual(test.state, 'collected')
        self.assertTrue(test.sample_id.barcode)
        test.action_receive()
        test.result_ids.filtered(lambda r: r.name == 'Hemoglobin').value = '10.5'
        test.action_submit_result()
        self.assertEqual(test.result_ids[:1].flag, 'low')
        test.action_verify()
        self.assertEqual(test.state, 'verified')
        # report delivery blocked while bill is due
        self.company.hms_block_report_on_due = True
        with self.assertRaises(UserError):
            test.action_deliver()
        bill._register_payment(bill.amount_due, 'mfs', reference='TRX123')
        test.action_deliver()
        self.assertEqual(test.state, 'delivered')
        # the PDF renders
        pdf, _fmt = self.env['ir.actions.report']._render_qweb_pdf('general_hospital_v_03.action_report_lab_result', test.ids)
        self.assertTrue(pdf)

    def test_03_discount_approval_and_limits(self):
        user = self.env['res.users'].create({
            'name': 'Reception', 'login': 'reception_t', 'email': 'r@example.com',
            'group_ids': [(6, 0, [self.env.ref('general_hospital_v_03.group_hms_user').id])]})
        bill = self._investigation_bill(discount_type='percent', discount_value=25, discount_reason='Staff relative')
        bill.with_user(user).with_context(hms_no_payment_wizard=True).action_confirm()
        self.assertEqual(bill.state, 'to_approve')
        self.assertFalse(bill.move_id)
        bill.action_approve_discount()
        self.assertEqual(bill.state, 'confirmed')
        self.assertEqual(bill.move_id.amount_total, 975)
        over = self._investigation_bill(discount_type='percent', discount_value=90, discount_reason='x')
        with self.assertRaises(UserError):
            over.action_confirm()

    def test_04_cancel_line_refund(self):
        bill = self._investigation_bill()
        bill.with_context(hms_no_payment_wizard=True).action_confirm()
        bill._register_payment(1300, 'cash')
        xray_line = bill.line_ids.filtered(lambda l: l.product_id == self.xray)
        bill._cancel_lines(xray_line, 'Not required', refund_method='cash', refund_amount=800)
        self.assertEqual(xray_line.state, 'cancelled')
        self.assertTrue(bill.refund_move_ids)
        self.assertEqual(bill.refund_move_ids[:1].amount_total, 800)
        self.assertAlmostEqual(bill.amount_refunded, 800)
        self.assertAlmostEqual(bill.amount_due, 0)

    # ---------------------------------------------------------------- IPD
    def test_05_admission_transfers_charges_discharge(self):
        self.env['hms.commission.rule'].create([
            {'broker_id': self.broker.id, 'category': 'icu', 'compute_type': 'percent', 'value': 5},
            {'broker_id': self.broker.id, 'category': 'admission', 'compute_type': 'percent', 'value': 10},
        ])
        start = self.ago(days=6)
        adm = self.env['hms.admission'].create({
            'patient_id': self.patient.id, 'doctor_id': self.doctor.id, 'broker_id': self.broker.id,
            'bed_id': self.general_beds[0].id, 'admission_datetime': start})
        adm.action_admit()
        self.assertEqual(adm.state, 'admitted')
        self.assertEqual(self.general_beds[0].state, 'occupied')
        self.assertTrue(self.patient.is_admitted)

        # ward -> cabin (1 day) -> ICU (2 days) -> CCU (1 day) -> cabin (rest)
        adm.transfer_bed(self.cabins[0], when=self.ago(days=5), reason='Patient request')
        self.assertEqual(self.general_beds[0].state, 'available')
        adm.transfer_bed(self.icu_beds[0], when=self.ago(days=4), reason='Deteriorated')
        adm.transfer_bed(self.ccu_beds[0], when=self.ago(days=2), reason='Cardiac')
        with self.assertRaises(UserError):
            adm.transfer_bed(self.ccu_beds[0], reason='same bed')
        wiz = self.env['hms.bed.transfer.wizard'].create({
            'admission_id': adm.id, 'new_bed_id': self.cabins[1].id, 'transfer_datetime': self.ago(days=1),
            'reason': 'Stable'})
        wiz.action_transfer()
        self.assertEqual(adm.current_bed_id, self.cabins[1])
        self.assertEqual(len(adm.allocation_ids), 5)
        self.assertEqual(adm.icu_days, 2)
        self.assertEqual(adm.ccu_days, 1)

        # medicine add/remove on the admission bill
        charge = self.env['hms.admission.charge'].create({
            'admission_id': adm.id, 'product_id': self.medicine.id, 'quantity': 20, 'source': 'medicine'})
        self.assertEqual(self.medicine.with_context(location=self.company.hms_pharmacy_location_id.id).qty_available, 980)
        charge.return_quantity(5, 'unused')
        self.assertEqual(charge._billable_qty(), 15)
        self.assertEqual(self.medicine.with_context(location=self.company.hms_pharmacy_location_id.id).qty_available, 985)

        # investigation inside admission (on the admission bill) and a separate one paid now
        self.env['hms.investigation.order.wizard'].create({
            'admission_id': adm.id, 'product_ids': [(6, 0, self.cbc.ids)], 'billing_mode': 'admission'}).action_order()
        self.assertEqual(len(adm.lab_test_ids), 1)
        self.env['hms.investigation.order.wizard'].create({
            'admission_id': adm.id, 'product_ids': [(6, 0, self.xray.ids)], 'billing_mode': 'separate'}).action_order()
        sep = self.env['hms.bill'].search([('admission_id', '=', adm.id), ('bill_type', '=', 'investigation')])
        self.assertEqual(sep.state, 'draft')
        sep.with_context(hms_no_payment_wizard=True).action_confirm()
        sep._register_payment(800, 'card', reference='1234')
        self.assertEqual(sep.state, 'confirmed')
        self.assertEqual(sep.amount_patient, 800)

        # advance
        adm._register_advance(50000, 'cash')
        self.assertEqual(adm.amount_advance, 50000)

        adm.discharge_datetime = fields.Datetime.now()
        adm.action_prepare_bill()
        bill = adm.bill_id
        bed_lines = bill.line_ids.filtered('bed_allocation_id')
        expected = {'general': 1000, 'cabin': 3000 + 3000, 'icu': 2 * 10000, 'ccu': 8000}
        got = {}
        for l in bed_lines:
            got[l.bed_allocation_id.ward_type] = got.get(l.bed_allocation_id.ward_type, 0) + l.amount_gross
        self.assertEqual(got, expected)
        self.assertIn('icu', bed_lines.mapped('category'))
        self.assertIn('ccu', bed_lines.mapped('category'))
        total = sum(expected.values()) + 15 * 2 + 500   # bed + medicine + CBC
        self.assertEqual(bill.amount_gross, total)
        bill.with_context(hms_no_payment_wizard=True).action_confirm()
        self.assertEqual(bill.state, 'confirmed')
        # advance reconciled with the final invoice
        self.assertAlmostEqual(bill.amount_advance, total)
        self.assertAlmostEqual(bill.amount_due, 0)
        # no duplicate lab test for the CBC already ordered in admission
        self.assertEqual(len(adm.lab_test_ids), 1)
        # broker commissions on ICU and on cabin/general (admission category)
        icu_comm = bill.commission_ids.filtered(lambda c: c.category == 'icu')
        self.assertAlmostEqual(sum(icu_comm.mapped('amount')), 1000)

        with self.assertRaises(UserError):
            adm.action_discharge()     # unused advance must be refunded first
        excess = adm._unapplied_advance()
        self.assertAlmostEqual(excess, 50000 - total)
        adm._refund_advance(excess, 'cash')
        adm.action_discharge()
        self.assertEqual(adm.state, 'discharged')
        self.assertEqual(self.cabins[1].state, 'available')
        for report in ('action_report_discharge_summary', 'action_report_admission_form'):
            self.env['ir.actions.report']._render_qweb_pdf(f'general_hospital_v_03.{report}', adm.ids)

    def test_06_bed_day_rules(self):
        Alloc = self.env['hms.bed.allocation']
        now = fields.Datetime.now()
        from datetime import timedelta
        self.assertEqual(Alloc._days_between(now - timedelta(hours=1), now, 2, transferred_out=True), 0)
        self.assertEqual(Alloc._days_between(now - timedelta(hours=1), now, 2), 1)
        self.assertEqual(Alloc._days_between(now - timedelta(hours=25), now, 2), 1)
        self.assertEqual(Alloc._days_between(now - timedelta(hours=27), now, 2), 2)

    # --------------------------------------------------------------- pharmacy
    def test_07_pharmacy_pos(self):
        Pos = self.env['hms.pharmacy.pos']
        found = Pos.search_products('Napa')
        self.assertEqual(found[0]['id'], self.medicine.id)
        res = Pos.checkout({'patient_id': self.patient.id, 'mode': 'sale', 'discount_percent': 0,
                            'lines': [{'product_id': self.medicine.id, 'qty': 10, 'price': 2}],
                            'payments': [{'method': 'cash', 'amount': 20}]})
        self.assertEqual(res['type'], 'sale')
        bill = self.env['hms.bill'].browse(res['bill_id'])
        self.assertEqual(bill.amount_due, 0)
        self.assertEqual(self.medicine.with_context(location=self.company.hms_pharmacy_location_id.id).qty_available, 990)
        Pos.return_sale_lines(bill.id, bill.line_ids.ids, 'cash')
        self.assertEqual(self.medicine.with_context(location=self.company.hms_pharmacy_location_id.id).qty_available, 1000)
        self.assertAlmostEqual(bill.amount_refunded, 20)
        # walk-in sale with no patient
        res = Pos.checkout({'mode': 'sale', 'lines': [{'product_id': self.medicine.id, 'qty': 1}],
                            'payments': [{'method': 'card', 'amount': 2, 'reference': '4242'}]})
        self.assertEqual(self.env['hms.bill'].browse(res['bill_id']).patient_id,
                         self.env.ref('general_hospital_v_03.patient_walk_in'))
        # charge to admission and prescription lookup
        adm = self.env['hms.admission'].create({'patient_id': self.patient.id, 'doctor_id': self.doctor.id,
                                                'bed_id': self.general_beds[1].id})
        adm.action_admit()
        presc = self.env['hms.prescription'].create({'patient_id': self.patient.id, 'doctor_id': self.doctor.id,
                                                     'line_ids': [(0, 0, {'product_id': self.medicine.id, 'quantity': 6})]})
        found = Pos.find_prescription(presc.name)
        self.assertEqual(found['patient']['admission']['id'], adm.id)
        self.assertEqual(found['prescriptions'][0]['lines'][0]['qty'], 6)
        res = Pos.checkout({'patient_id': self.patient.id, 'mode': 'admission', 'prescription_id': presc.id,
                            'lines': [{'product_id': self.medicine.id, 'qty': 6}]})
        self.assertEqual(res['type'], 'admission')
        meds = Pos.get_admission_medicines(self.patient.id)
        self.assertEqual(meds[0]['qty'], 6)
        Pos.return_admission_medicine(meds[0]['id'], 2)
        self.assertEqual(adm.charge_ids.filtered(lambda c: c.product_id == self.medicine)._billable_qty(), 4)
        self.assertTrue(Pos.get_session_summary()['count'] >= 1)

    # ------------------------------------------------------------- blood bank
    def test_08_blood_bank(self):
        donor = self.env['hms.blood.donor'].create({'name': 'Donor A', 'blood_group': 'o+'})
        donation = self.env['hms.blood.donation'].create({
            'donor_id': donor.id, 'weight': 60, 'hemoglobin': 13.5, 'screening_ok': True, 'bag_no': 'BB-0001',
            'test_hiv': 'neg', 'test_hbsag': 'neg', 'test_hcv': 'neg', 'test_vdrl': 'neg', 'test_malaria': 'neg'})
        donation.action_screen()
        donation.action_collect()
        donation.action_record_tests()
        donation.action_stock()
        bags = self.env['hms.blood.bag'].search([('donation_id', '=', donation.id)])
        self.assertTrue(bags)
        req = self.env['hms.blood.request'].create({'patient_id': self.patient.id, 'blood_group': 'o+', 'units': 1,
                                                    'component': bags[0].component})
        with self.assertRaises(UserError):
            req.action_reserve()
        req.crossmatch_ok = True
        req.action_reserve()
        req.action_issue()
        self.assertEqual(req.state, 'issued')
        self.assertTrue(req.bill_id or req.admission_charge_ids)

    # -------------------------------------------------------- purchase approval
    def test_09_purchase_approval(self):
        self.company.write({'hms_purchase_approval': True, 'hms_purchase_approval_amount': 100})
        user = self.env['res.users'].create({
            'name': 'Store', 'login': 'store_t', 'email': 's@example.com',
            'group_ids': [(6, 0, [self.env.ref('purchase.group_purchase_user').id,
                                  self.env.ref('general_hospital_v_03.group_hms_user').id])]})
        po = self.env['purchase.order'].with_user(user).create({
            'partner_id': self.partner_a.id,
            'order_line': [(0, 0, {'product_id': self.medicine.id, 'product_qty': 100, 'price_unit': 1.5})]})
        po.with_user(user).button_confirm()
        self.assertEqual(po.state, 'to approve')
        with self.assertRaises(UserError):
            po.with_user(user).button_approve()
        po = po.with_user(self.env.user)
        po.button_approve()
        self.assertEqual(po.state, 'purchase')
        self.assertEqual(po.hms_approved_by, self.env.user)

    # ------------------------------------------------- dashboard and reports
    def test_10_dashboard_reports(self):
        appt = self.env['hms.appointment'].create({'patient_id': self.patient.id, 'doctor_id': self.doctor.id})
        appt.action_confirm()
        appt.bill_id._register_payment(1000, 'cash')
        for period in ('today', 'week', 'month', 'year'):
            data = self.env['hms.dashboard'].get_data(period=period)
            self.assertGreaterEqual(data['kpi']['income_today'], 1000)
            self.assertGreaterEqual(data['kpi']['opd_count'], 1)
        data = self.env['hms.dashboard'].get_data(period='today', department_id=self.dept_med.id)
        self.assertGreaterEqual(data['kpi']['opd_count'], 1)

        wiz = self.env['hms.collection.report.wizard'].create({'report_for': 'doctor', 'period': 'daily',
                                                                'doctor_ids': [(6, 0, self.doctor.ids)]})
        action = wiz.action_view()
        lines = self.env['hms.collection.report.line'].search(action.get('domain', []))
        self.assertTrue(lines)
        self.assertEqual(sum(lines.mapped('net')), 1000)
        Report = self.env['ir.actions.report']
        Report._render_qweb_pdf('general_hospital_v_03.action_report_collection', wiz.ids)
        Report._render_qweb_pdf('general_hospital_v_03.action_report_patient_history', self.patient.ids)
        Report._render_qweb_pdf('general_hospital_v_03.action_report_patient_card', self.patient.ids)
        Report._render_qweb_pdf('general_hospital_v_03.action_report_hms_bill', appt.bill_id.ids)
        Report._render_qweb_pdf('general_hospital_v_03.action_report_appointment_slip', appt.ids)
        Report._render_qweb_pdf('general_hospital_v_03.action_report_money_receipt', appt.bill_id.payment_ids.ids)
        cash = self.env['hms.cash.collection.wizard'].create({})
        Report._render_qweb_pdf('general_hospital_v_03.action_report_cash_collection', cash.ids)
        self.assertEqual(self.patient.total_paid, 1000)

    def test_11_user_access(self):
        def mk(login, group):
            return self.env['res.users'].create({'name': login, 'login': login, 'email': f'{login}@example.com',
                                                 'group_ids': [(6, 0, [self.env.ref(group).id])]})
        doctor_user = mk('doc_t', 'general_hospital_v_03.group_hms_doctor')
        self.doctor.user_id = doctor_user
        self.assertTrue(self.env['hms.patient'].with_user(doctor_user).search_count([]) >= 1)
        self.patient.action_grant_portal()
        portal = self.patient.portal_user_id
        self.assertTrue(portal.has_group('general_hospital_v_03.group_hms_patient'))
        other = self.env['hms.patient'].create({'name': 'Other Patient'})
        visible = self.env['hms.patient'].with_user(portal).search([])
        self.assertEqual(visible, self.patient)
        self.assertNotIn(other, visible)

    def test_12_ambulance_driver_tracking(self):
        Driver = self.env['hms.ambulance.driver']
        driver = Driver.create({'name': 'Driver One', 'phone': '01700000001', 'license_no': 'LIC-1',
                                'license_expiry': fields.Date.add(fields.Date.today(), years=1)})
        expired = Driver.create({'name': 'Driver Old', 'phone': '01700000002', 'license_no': 'LIC-2',
                                 'license_expiry': fields.Date.subtract(fields.Date.today(), days=1)})
        self.assertTrue(expired.license_expired)
        service = self.env['product.product'].create({'name': 'Ambulance', 'type': 'service', 'taxes_id': [(6, 0, [])]})
        amb = self.env['hms.ambulance'].create({'name': 'Amb 1', 'vehicle_no': 'DM-1', 'product_id': service.id,
                                                'driver_id': driver.id, 'base_fare': 500, 'per_km_rate': 20,
                                                'odometer': 1000})
        trip = self.env['hms.ambulance.trip'].create({'ambulance_id': amb.id, 'patient_id': self.patient.id,
                                                      'pickup': 'Mirpur 10', 'destination': 'Hospital'})
        self.assertEqual(trip.driver_id, driver, 'driver comes from the ambulance')
        self.assertIn('google.com/maps/dir', trip.route_url)

        # an expired license blocks dispatch
        trip.driver_id = expired
        with self.assertRaises(UserError):
            trip.action_start()
        trip.driver_id = driver

        trip.action_start()
        self.assertEqual((trip.state, amb.state, driver.state), ('dispatched', 'on_trip', 'on_trip'))
        self.assertEqual(trip.odometer_start, 1000)
        self.assertEqual(amb.current_trip_id, trip)
        self.assertEqual(driver.current_trip_id, trip)
        # the same driver cannot take a second trip
        amb2 = amb.copy({'name': 'Amb 2', 'driver_id': driver.id})
        trip2 = self.env['hms.ambulance.trip'].create({'ambulance_id': amb2.id, 'patient_id': self.patient.id,
                                                       'pickup': 'A', 'destination': 'B'})
        with self.assertRaises(UserError):
            trip2.action_start()
        # steps must follow the order
        with self.assertRaises(UserError):
            trip.action_reach_destination()

        wiz = self.env['hms.ambulance.location.wizard'].create({
            'trip_id': trip.id, 'location': 'Shyamoli', 'latitude': 23.77, 'longitude': 90.36, 'note': 'traffic'})
        wiz.action_confirm()
        self.assertEqual(trip.current_location, 'Shyamoli')
        self.assertIn('23.77', trip.location_url)
        self.assertEqual(amb.current_location, 'Shyamoli')

        trip.action_reach_pickup()
        trip.action_patient_on_board()
        trip.action_reach_destination()
        self.assertEqual(trip.current_location, 'Hospital')
        trip.odometer_end = 1012
        self.assertEqual(trip.distance_km, 12)
        self.assertEqual(trip.charge, 500 + 20 * 12)
        trip.action_complete()
        self.assertEqual((trip.state, amb.state, driver.state), ('done', 'available', 'available'))
        self.assertEqual(amb.odometer, 1012)
        self.assertTrue(trip.pickup_datetime and trip.onboard_datetime and trip.destination_datetime and trip.end_datetime)
        self.assertEqual(trip.bill_id.amount_net, 740)
        statuses = trip.log_ids.mapped('status')
        for s in ('draft', 'dispatched', 'location', 'at_pickup', 'on_board', 'at_destination', 'done'):
            self.assertIn(s, statuses)
        self.assertEqual(driver.total_km, 12)
        # location updates are refused once the trip is over
        with self.assertRaises(UserError):
            self.env['hms.ambulance.location.wizard'].create({'trip_id': trip.id, 'location': 'X'}).action_confirm()
        pdf, _fmt = self.env['ir.actions.report']._render_qweb_pdf(
            'general_hospital_v_03.action_report_hms_ambulance_trip', trip.ids)
        self.assertIn(b'Ambulance Trip Sheet', pdf)
