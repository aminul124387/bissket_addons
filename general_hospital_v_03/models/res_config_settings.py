from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    hms_cash_journal_id = fields.Many2one(related='company_id.hms_cash_journal_id', readonly=False)
    hms_card_journal_id = fields.Many2one(related='company_id.hms_card_journal_id', readonly=False)
    hms_mfs_journal_id = fields.Many2one(related='company_id.hms_mfs_journal_id', readonly=False)
    hms_bank_journal_id = fields.Many2one(related='company_id.hms_bank_journal_id', readonly=False)
    hms_sale_journal_id = fields.Many2one(related='company_id.hms_sale_journal_id', readonly=False)
    hms_commission_journal_id = fields.Many2one(related='company_id.hms_commission_journal_id', readonly=False)
    hms_commission_account_id = fields.Many2one(related='company_id.hms_commission_account_id', readonly=False)
    hms_discount_account_id = fields.Many2one(related='company_id.hms_discount_account_id', readonly=False)
    hms_consultation_product_id = fields.Many2one(related='company_id.hms_consultation_product_id', readonly=False)
    hms_registration_product_id = fields.Many2one(related='company_id.hms_registration_product_id', readonly=False)
    hms_registration_fee = fields.Float(related='company_id.hms_registration_fee', readonly=False)
    hms_discount_limit = fields.Float(related='company_id.hms_discount_limit', readonly=False)
    hms_doctor_ref_max_discount = fields.Float(related='company_id.hms_doctor_ref_max_discount', readonly=False)
    hms_max_discount = fields.Float(related='company_id.hms_max_discount', readonly=False)
    hms_followup_days = fields.Integer(related='company_id.hms_followup_days', readonly=False)
    hms_bed_grace_hours = fields.Float(related='company_id.hms_bed_grace_hours', readonly=False)
    hms_bed_cleaning = fields.Boolean(related='company_id.hms_bed_cleaning', readonly=False)
    hms_block_report_on_due = fields.Boolean(related='company_id.hms_block_report_on_due', readonly=False)
    hms_allow_discharge_with_due = fields.Boolean(related='company_id.hms_allow_discharge_with_due', readonly=False)
    hms_pharmacy_location_id = fields.Many2one(related='company_id.hms_pharmacy_location_id', readonly=False)
    hms_report_footer = fields.Text(related='company_id.hms_report_footer', readonly=False)
