from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .hms_common import PAYMENT_METHODS, period_range


class HmsPharmacyPos(models.AbstractModel):
    """Back end of the Pharmacy POS screen.

    Walk-in sales become pharmacy bills (invoice + payment + stock out);
    sales to admitted patients become admission charges (stock out now, billed on discharge).
    """
    _name = 'hms.pharmacy.pos'
    _description = 'Pharmacy POS'

    @api.model
    def _product_dict(self, p):
        return {
            'id': p.id, 'name': p.display_name, 'generic': p.generic_name or '', 'strength': p.medicine_strength or '',
            'price': p.lst_price, 'barcode': p.barcode or '', 'qty_available': p.qty_available if p.is_storable else None,
            'uom': p.uom_id.name,
        }

    @api.model
    def search_products(self, query='', limit=40):
        domain = [('sale_ok', '=', True), ('is_medicine', '=', True)]
        if query:
            domain += ['|', '|', '|', ('name', 'ilike', query), ('default_code', 'ilike', query),
                       ('barcode', '=', query), ('generic_name', 'ilike', query)]
        products = self.env['product.product'].search(domain, limit=limit, order='name')
        return [self._product_dict(p) for p in products]

    @api.model
    def search_patients(self, query, limit=10):
        if not query:
            return []
        patients = self.env['hms.patient'].search(
            ['|', '|', ('name', 'ilike', query), ('code', 'ilike', query), ('mobile', 'ilike', query)], limit=limit)
        return [self._patient_dict(p) for p in patients]

    @api.model
    def _patient_dict(self, p):
        adm = p.current_admission_id
        return {
            'id': p.id, 'name': p.name, 'code': p.code, 'mobile': p.mobile or '', 'age': p.age_display or '',
            'admission': {'id': adm.id, 'name': adm.name, 'bed': adm.current_bed_id.display_name or ''} if adm else False,
            'due': p.total_due,
        }

    @api.model
    def get_prescriptions(self, patient_id):
        prescriptions = self.env['hms.prescription'].search([('patient_id', '=', patient_id)], limit=10)
        return [{
            'id': pr.id, 'name': pr.name, 'doctor': pr.doctor_id.name,
            'date': fields.Datetime.context_timestamp(self, pr.date).strftime('%d %b %Y'),
            'lines': [dict(self._product_dict(l.product_id), qty=l.quantity or 1,
                           dosage=' '.join(filter(None, [l.dose, l.frequency_id.name,
                                                         f"{l.duration}d" if l.duration else ''])))
                      for l in pr.line_ids],
        } for pr in prescriptions]

    @api.model
    def find_prescription(self, name):
        pr = self.env['hms.prescription'].search([('name', '=', name)], limit=1)
        if not pr:
            raise UserError(_('Prescription %s not found.', name))
        return {'patient': self._patient_dict(pr.patient_id), 'prescriptions': self.get_prescriptions(pr.patient_id.id)}

    @api.model
    def _price_vals(self, line):
        # price edits on the counter are allowed only for pharmacists/managers
        if line.get('price') is None:
            return {}
        if not self.env.user.has_group('general_hospital_v_03.group_hms_pharmacist'):
            return {}
        return {'price_unit': float(line['price'])}

    @api.model
    def checkout(self, data):
        """data: {patient_id, lines:[{product_id, qty, price}], discount_percent, discount_reason,
                  mode: 'sale'|'admission', payments:[{method, amount, reference}], prescription_id}"""
        lines = [l for l in data.get('lines', []) if l.get('qty', 0) > 0]
        if not lines:
            raise UserError(_('Cart is empty.'))
        patient = self.env['hms.patient'].browse(data.get('patient_id')) if data.get('patient_id') else False
        if not patient:
            patient = self.env.ref('general_hospital_v_03.patient_walk_in', raise_if_not_found=False)
            if not patient:
                raise UserError(_('Select a patient.'))
        if data.get('mode') == 'admission':
            adm = patient.current_admission_id
            if not adm:
                raise UserError(_('%s is not admitted.', patient.name))
            charges = self.env['hms.admission.charge'].create([dict({
                'admission_id': adm.id, 'product_id': l['product_id'], 'quantity': l['qty'],
                'source': 'medicine', 'category': 'pharmacy',
            }, **self._price_vals(l)) for l in lines])
            return {'type': 'admission', 'admission': adm.name, 'total': sum(charges.mapped('amount')),
                    'charge_ids': charges.ids}
        bill = self.env['hms.bill'].create({
            'bill_type': 'pharmacy', 'patient_id': patient.id,
            'prescription_id': data.get('prescription_id') or False,
            'corporate_id': patient.corporate_id.id,
            'discount_type': 'percent', 'discount_value': data.get('discount_percent') or 0.0,
            'discount_reason': data.get('discount_reason') or (_('POS discount') if data.get('discount_percent') else False),
            'line_ids': [(0, 0, dict({'product_id': l['product_id'], 'quantity': l['qty'], 'category': 'pharmacy'},
                                     **self._price_vals(l))) for l in lines],
        })
        bill.with_context(hms_no_payment_wizard=True).action_confirm()
        if bill.state == 'to_approve':
            return {'type': 'approval', 'bill_id': bill.id, 'bill': bill.name}
        paid = 0.0
        for pay in data.get('payments', []):
            amount = min(float(pay.get('amount') or 0.0), bill.amount_due)
            if amount > 0:
                bill._register_payment(amount, pay.get('method') or 'cash', pay.get('reference'))
                paid += amount
        return {'type': 'sale', 'bill_id': bill.id, 'bill': bill.name, 'total': bill.amount_patient,
                'paid': paid, 'due': bill.amount_due}

    @api.model
    def get_admission_medicines(self, patient_id):
        patient = self.env['hms.patient'].browse(patient_id)
        adm = patient.current_admission_id
        if not adm:
            return []
        charges = adm.charge_ids.filtered(lambda c: c.state == 'active' and c.product_id.is_medicine)
        return [{'id': c.id, 'name': c.name, 'qty': c.quantity, 'price': c.price_unit,
                 'date': fields.Datetime.context_timestamp(self, c.date).strftime('%d %b %H:%M')} for c in charges]

    @api.model
    def return_admission_medicine(self, charge_id, qty, reason=False):
        charge = self.env['hms.admission.charge'].browse(charge_id)
        charge.return_quantity(float(qty), reason)
        return True

    @api.model
    def get_recent_sales(self, query=''):
        start, end, _s, _e = period_range(self.env, 'today')
        domain = [('bill_type', '=', 'pharmacy'), ('state', '=', 'confirmed')]
        if query:
            domain += ['|', ('name', 'ilike', query), ('patient_id.name', 'ilike', query)]
        else:
            domain += [('date', '>=', start)]
        bills = self.env['hms.bill'].search(domain, limit=20)
        return [{'id': b.id, 'name': b.name, 'patient': b.patient_id.name, 'total': b.amount_patient,
                 'due': b.amount_due,
                 'lines': [{'id': l.id, 'name': l.name, 'qty': l.quantity, 'state': l.state} for l in b.line_ids]}
                for b in bills]

    @api.model
    def return_sale_lines(self, bill_id, line_ids, method='cash', reason=False):
        bill = self.env['hms.bill'].browse(bill_id)
        lines = bill.line_ids.filtered(lambda l: l.id in line_ids)
        bill._cancel_lines(lines, reason or _('Pharmacy return'), refund_method=method)
        return {'refunded': bill.amount_refunded}

    @api.model
    def get_session_summary(self):
        start, end, _s, _e = period_range(self.env, 'today')
        pays = self.env['account.payment'].search([
            ('hms_bill_type', '=', 'pharmacy'), ('create_uid', '=', self.env.uid),
            ('state', 'in', ('in_process', 'paid')), ('create_date', '>=', start), ('create_date', '<', end)])
        methods = dict(PAYMENT_METHODS)
        summary = {}
        for p in pays:
            key = methods.get(p.hms_method, p.journal_id.name)
            summary[key] = summary.get(key, 0.0) + (p.amount if p.payment_type == 'inbound' else -p.amount)
        return {'total': sum(summary.values()), 'by_method': [{'label': k, 'value': v} for k, v in summary.items()],
                'count': len(pays)}
