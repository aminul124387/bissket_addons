from odoo.tests import TransactionCase, tagged

from odoo.addons.general_hospital_v_03.hooks import _setup_company


@tagged('post_install', '-at_install')
class TestHmsCompanySetup(TransactionCase):

    def test_cash_journal_created_when_missing(self):
        """A company whose chart has no cash journal gets one, so reception can take cash."""
        company = self.env.company
        cash_journals = self.env['account.journal'].search([('type', '=', 'cash'), ('company_id', '=', company.id)])
        if not company.chart_template:
            self.skipTest('No chart of accounts on this database')
        company.hms_cash_journal_id = False
        cash_journals.active = False
        _setup_company(self.env, company)
        journal = company.hms_cash_journal_id
        self.assertTrue(journal)
        self.assertEqual(journal.type, 'cash')
        self.assertEqual(self.env['hms.payment.wizard']._journal_for_method('cash', company), journal)
        # running it again does not create a second one
        _setup_company(self.env, company)
        self.assertEqual(self.env['account.journal'].search_count(
            [('type', '=', 'cash'), ('company_id', '=', company.id)]), 1)
