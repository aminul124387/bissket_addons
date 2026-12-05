"""Barcode stickers: give existing orders their tracking barcodes."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    tests = env['hms.lab.test'].with_context(active_test=False).search([('barcode', '=', False)])
    for test in tests:
        test.barcode = ''.join(ch for ch in (test.name or '') if ch.isalnum()) or False
    # orders still waiting for collection get a 'To Collect' sample (barcode on the invoice and sticker)
    env['hms.lab.test'].search([('state', '=', 'requested'), ('sample_id', '=', False)])._assign_pending_samples()
