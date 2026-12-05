from collections import OrderedDict
from datetime import timedelta

from odoo import _, api, fields, models

from .hms_common import BILL_TYPES, SERVICE_CATEGORIES, WARD_TYPES, period_range


class HmsDashboard(models.AbstractModel):
    _name = 'hms.dashboard'
    _description = 'Hospital Dashboard'

    @api.model
    def get_data(self, period='today', department_id=False, date_from=False, date_to=False):
        start, end, d_from, d_to = period_range(self.env, period, date_from, date_to)
        today_start, today_end, _a, _b = period_range(self.env, 'today')
        dept = int(department_id) if department_id else False
        company = self.env.company
        cur = company.currency_id

        Bill = self.env['hms.bill']
        Line = self.env['hms.bill.line']
        Pay = self.env['account.payment']
        Appt = self.env['hms.appointment']
        Adm = self.env['hms.admission']
        Lab = self.env['hms.lab.test']
        Bed = self.env['hms.bed']

        line_dom = [('bill_state', '=', 'confirmed'), ('date', '>=', start), ('date', '<', end)]
        if dept:
            line_dom.append(('department_id', '=', dept))

        def pay_domain(s, e):
            dom = [('state', 'in', ('in_process', 'paid')), ('date', '>=', fields.Date.context_today(self, s)),
                   ('date', '<=', fields.Date.context_today(self, e - timedelta(seconds=1))),
                   '|', '|', ('hms_bill_id', '!=', False), ('hms_admission_id', '!=', False),
                   ('hms_patient_id', '!=', False)]
            if dept:
                dom.append(('hms_department_id', '=', dept))
            return dom

        def collected(s, e):
            groups = Pay._read_group(pay_domain(s, e), ['payment_type'], ['amount:sum'])
            amounts = {ptype: amt for ptype, amt in groups}
            return amounts.get('inbound', 0.0) - amounts.get('outbound', 0.0)

        # billed income per bill type
        by_type = dict(Line._read_group(line_dom, ['bill_type'], ['amount_net:sum']))
        by_cat = dict(Line._read_group(line_dom, ['category'], ['amount_net:sum']))
        billed_total = sum(by_type.values())

        appt_dom = [('appointment_datetime', '>=', start), ('appointment_datetime', '<', end),
                    ('state', 'not in', ('draft', 'cancelled'))]
        adm_dom = [('admission_datetime', '>=', start), ('admission_datetime', '<', end),
                   ('state', 'not in', ('draft', 'cancelled'))]
        lab_dom = [('request_datetime', '>=', start), ('request_datetime', '<', end), ('state', '!=', 'cancelled')]
        ipd_dom = [('state', 'in', ('admitted', 'billing'))]
        if dept:
            appt_dom.append(('department_id', '=', dept))
            adm_dom.append(('department_id', '=', dept))
            lab_dom.append(('department_id', '=', dept))
            ipd_dom.append(('department_id', '=', dept))

        def ward_stat(types):
            beds = Bed.search([('ward_type', 'in', types), ('active', '=', True)])
            occupied = len(beds.filtered(lambda b: b.state == 'occupied'))
            return {'total': len(beds), 'occupied': occupied, 'available': len(beds.filtered(lambda b: b.state == 'available')),
                    'rate': round(occupied * 100.0 / len(beds), 1) if beds else 0.0}

        icu = ward_stat(['icu', 'nicu', 'picu', 'hdu'])
        ccu = ward_stat(['ccu'])
        all_beds = ward_stat([w[0] for w in WARD_TYPES])
        cabin = ward_stat(['cabin'])

        current_ipd = Adm.search(ipd_dom)
        lab_states = dict(Lab._read_group([('state', 'in', ('requested', 'collected', 'in_lab', 'result'))]
                                          + ([('department_id', '=', dept)] if dept else []),
                                          ['state'], ['__count']))

        # trend: income per day (or month for year view)
        trend = self._trend(line_dom, d_from, d_to, period)

        # department-wise income
        dept_rows = Line._read_group(line_dom, ['department_id'], ['amount_net:sum'], order='amount_net:sum desc',
                                     limit=8)
        top_doctors = Appt._read_group(appt_dom, ['doctor_id'], ['__count'], order='__count desc', limit=6)
        recent_adm = Adm.search_read(ipd_dom, ['name', 'patient_id', 'current_bed_id', 'current_ward_type',
                                               'doctor_id', 'admission_datetime'],
                                     order='admission_datetime desc', limit=8)
        for r in recent_adm:
            r['admission_datetime'] = fields.Datetime.context_timestamp(
                self, r['admission_datetime']).strftime('%d %b %H:%M') if r['admission_datetime'] else ''

        type_labels = dict(BILL_TYPES)
        cat_labels = dict(SERVICE_CATEGORIES)
        return {
            'currency': {'symbol': cur.symbol, 'position': cur.position, 'digits': cur.decimal_places},
            'period': {'from': fields.Date.to_string(d_from), 'to': fields.Date.to_string(d_to)},
            'kpi': {
                'patients_total': self.env['hms.patient'].search_count([]),
                'patients_new': self.env['hms.patient'].search_count([('create_date', '>=', start),
                                                                      ('create_date', '<', end)]),
                'doctors': self.env['hms.doctor'].search_count([('state', '=', 'active')]),
                'income_today': collected(today_start, today_end),
                'income_period': collected(start, end),
                'billed_period': billed_total,
                'due_total': sum(Bill.search([('state', '=', 'confirmed'), ('amount_due', '>', 0)]
                                             + ([('department_id', '=', dept)] if dept else [])).mapped('amount_due')),
                'opd_count': Appt.search_count(appt_dom),
                'opd_income': by_type.get('opd', 0.0) + by_type.get('opd_service', 0.0),
                'ipd_current': len(current_ipd),
                'admissions': Adm.search_count(adm_dom),
                'discharges': Adm.search_count([('discharge_datetime', '>=', start), ('discharge_datetime', '<', end),
                                                ('state', '=', 'discharged')] + ([('department_id', '=', dept)] if dept else [])),
                'admission_income': by_type.get('admission', 0.0),
                'investigation_count': Lab.search_count(lab_dom),
                'investigation_income': by_cat.get('investigation', 0.0),
                'pharmacy_income': by_cat.get('pharmacy', 0.0),
                'icu_income': by_cat.get('icu', 0.0),
                'ccu_income': by_cat.get('ccu', 0.0),
                'commission_payable': sum(self.env['hms.commission'].search(
                    [('state', '=', 'confirmed')]).mapped('amount')),
            },
            'icu': icu, 'ccu': ccu, 'cabin': cabin, 'beds': all_beds,
            'lab_pipeline': {
                'requested': lab_states.get('requested', 0), 'collected': lab_states.get('collected', 0),
                'in_lab': lab_states.get('in_lab', 0), 'result': lab_states.get('result', 0),
            },
            'income_by_type': [{'label': type_labels.get(k, k), 'value': v} for k, v in by_type.items() if v],
            'income_by_category': [{'label': cat_labels.get(k, k), 'key': k, 'value': v}
                                   for k, v in sorted(by_cat.items(), key=lambda kv: -kv[1]) if v],
            'trend': trend,
            'departments': [{'id': d.id, 'label': d.name or _('No Department'), 'value': v} for d, v in dept_rows],
            'top_doctors': [{'id': d.id, 'label': d.name, 'value': c} for d, c in top_doctors if d],
            'recent_admissions': recent_adm,
            'department_options': self.env['hms.department'].search_read([], ['name']),
        }

    @api.model
    def _trend(self, line_dom, d_from, d_to, period):
        Line = self.env['hms.bill.line']
        monthly = period == 'year' or (d_to - d_from).days > 62
        gran = 'date:month' if monthly else 'date:day'
        rows = Line._read_group(line_dom, [gran], ['amount_net:sum'])
        values = {}
        for dt, amount in rows:
            key = dt.strftime('%Y-%m') if monthly else dt.strftime('%Y-%m-%d')
            values[key] = amount
        series = OrderedDict()
        cursor = d_from
        while cursor <= d_to:
            if monthly:
                key = cursor.strftime('%Y-%m')
                series.setdefault(key, (cursor.strftime('%b %Y'), values.get(key, 0.0)))
                cursor = (cursor.replace(day=1) + timedelta(days=32)).replace(day=1)
            else:
                key = cursor.strftime('%Y-%m-%d')
                series[key] = (cursor.strftime('%d %b'), values.get(key, 0.0))
                cursor += timedelta(days=1)
        return [{'label': label, 'value': val} for label, val in series.values()]
