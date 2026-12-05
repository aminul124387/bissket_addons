from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    # Payment journals used by the collection wizard
    hms_cash_journal_id = fields.Many2one('account.journal', string='Cash Journal', domain=[('type', '=', 'cash')])
    hms_card_journal_id = fields.Many2one('account.journal', string='Card Journal', domain=[('type', 'in', ('bank', 'cash'))])
    hms_mfs_journal_id = fields.Many2one('account.journal', string='MFS Journal (bKash/Nagad/Rocket)',
                                         domain=[('type', 'in', ('bank', 'cash'))])
    hms_bank_journal_id = fields.Many2one('account.journal', string='Bank Journal', domain=[('type', '=', 'bank')])

    # Accounting
    hms_sale_journal_id = fields.Many2one('account.journal', string='Patient Invoice Journal', domain=[('type', '=', 'sale')])
    hms_commission_journal_id = fields.Many2one('account.journal', string='Commission Bill Journal',
                                                domain=[('type', '=', 'purchase')])
    hms_commission_account_id = fields.Many2one('account.account', string='Commission Expense Account')
    hms_discount_account_id = fields.Many2one('account.account', string='Discount Allowed Account')

    # Products used automatically
    hms_consultation_product_id = fields.Many2one('product.product', string='Consultation Fee Product')
    hms_registration_product_id = fields.Many2one('product.product', string='Registration Fee Product')
    hms_registration_fee = fields.Float(string='Patient Registration Fee')

    # Rules
    hms_discount_limit = fields.Float(string='Discount Limit Without Approval (%)', default=10.0)
    hms_doctor_ref_max_discount = fields.Float(string='Max Discount on Doctor Referred Bills (%)', default=30.0)
    hms_max_discount = fields.Float(string='Absolute Max Discount (%)', default=80.0)
    hms_followup_days = fields.Integer(string='Follow-up Valid Days', default=15)
    hms_bed_grace_hours = fields.Float(string='Bed Charge Grace Hours', default=2.0,
                                       help='A started day is charged only after this many hours.')
    hms_bed_cleaning = fields.Boolean(string='Send Bed to Cleaning on Release', default=True)
    hms_block_report_on_due = fields.Boolean(string='Block Lab Report Delivery with Due', default=True)
    hms_allow_discharge_with_due = fields.Boolean(string='Managers May Discharge with Due', default=True)
    hms_pharmacy_location_id = fields.Many2one('stock.location', string='Pharmacy Stock Location')
    hms_report_footer = fields.Text(string='Hospital Report Footer')
