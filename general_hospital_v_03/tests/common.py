from datetime import timedelta

from odoo import fields
from odoo.addons.account.tests.common import AccountTestInvoicingCommon

from ..hooks import _setup_company


class HmsCommon(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids |= cls.env.ref('general_hospital_v_03.group_hms_admin')
        cls.company = cls.env.company
        _setup_company(cls.env, cls.company)
        cls.company.write({'hms_bed_cleaning': False, 'hms_bed_grace_hours': 2})
        # keep auto-admission items out of the arithmetic unless a test wants them
        cls.env['product.template'].search([('auto_add_on_admission', '=', True)]).auto_add_on_admission = False

        Product = cls.env['product.product']
        cls.dept_med = cls.env['hms.department'].create({'name': 'Test Medicine'})
        cls.cbc = Product.create({
            'name': 'CBC', 'type': 'service', 'list_price': 500, 'is_hms_service': True, 'hms_category': 'investigation',
            'is_lab_test': True, 'lab_report_type': 'parameters', 'sample_required': True,
            'sample_type_id': cls.env['hms.sample.type'].search([], limit=1).id,
            'lab_parameter_ids': [(0, 0, {'name': 'Hemoglobin', 'unit': 'g/dL', 'low': 12, 'high': 16})],
        })
        cls.xray = Product.create({'name': 'X-Ray Chest', 'type': 'service', 'list_price': 800, 'is_hms_service': True,
                                   'hms_category': 'investigation'})
        cls.medicine = Product.create({'name': 'Napa 500', 'type': 'consu', 'is_storable': True, 'list_price': 2,
                                       'is_medicine': True, 'hms_category': 'pharmacy'})
        stock_loc = cls.company.hms_pharmacy_location_id
        cls.env['stock.quant']._update_available_quantity(cls.medicine, stock_loc, 1000)
        bed_rent = Product.create({'name': 'Bed Rent', 'type': 'service', 'list_price': 0})

        def ward(name, wtype, rate, beds=2):
            w = cls.env['hms.ward'].create({'name': name, 'ward_type': wtype})
            return cls.env['hms.bed'].create([{'name': f'{name}-{i}', 'ward_id': w.id, 'product_id': bed_rent.id,
                                               'daily_rate': rate} for i in range(1, beds + 1)])
        cls.general_beds = ward('GW', 'general', 1000)
        cls.cabins = ward('CAB', 'cabin', 3000)
        cls.icu_beds = ward('ICU', 'icu', 10000)
        cls.ccu_beds = ward('CCU', 'ccu', 8000)

        cls.doctor = cls.env['hms.doctor'].create({'name': 'Dr. Test', 'department_id': cls.dept_med.id,
                                                   'consultation_fee': 1000, 'followup_fee': 500})
        cls.ref_doctor = cls.env['hms.doctor'].create({'name': 'Dr. Referrer', 'department_id': cls.dept_med.id})
        cls.broker = cls.env['hms.broker'].create({'name': 'Broker One'})
        cls.patient = cls.env['hms.patient'].create({'name': 'Rahim Uddin', 'gender': 'male', 'mobile': '01700000000',
                                                     'age_years': 40})

    @classmethod
    def ago(cls, **kw):
        return fields.Datetime.now() - timedelta(**kw)
