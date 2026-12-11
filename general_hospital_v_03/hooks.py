def _setup_company(env, company):
    """Fill hospital settings that can be guessed; managers can change them in Settings > Hospital."""
    Journal = env['account.journal'].with_company(company)
    vals = {}
    if not company.hms_consultation_product_id:
        vals['hms_consultation_product_id'] = env.ref('general_hospital_v_03.product_consultation').id
    if not company.hms_registration_product_id:
        vals['hms_registration_product_id'] = env.ref('general_hospital_v_03.product_registration').id
    cash = Journal.search([('type', '=', 'cash'), ('company_id', '=', company.id)], limit=1)
    if not cash and company.chart_template and not company.hms_cash_journal_id:
        # Reception takes cash every day: a company whose chart has no cash journal gets one.
        code = 'CSH1'
        while Journal.with_context(active_test=False).search_count([('code', '=', code), ('company_id', '=', company.id)]):
            code = 'CSH%d' % (int(code[3:]) + 1)
        cash = Journal.create({'name': 'Cash', 'code': code, 'type': 'cash', 'company_id': company.id})
    bank = Journal.search([('type', '=', 'bank'), ('company_id', '=', company.id)], limit=1)
    for field, journal in (('hms_cash_journal_id', cash), ('hms_card_journal_id', bank),
                           ('hms_mfs_journal_id', bank), ('hms_bank_journal_id', bank)):
        if not company[field] and journal:
            vals[field] = journal.id
    if not company.hms_sale_journal_id:
        sale = Journal.search([('type', '=', 'sale'), ('company_id', '=', company.id)], limit=1)
        if sale:
            vals['hms_sale_journal_id'] = sale.id
    if not company.hms_commission_journal_id:
        purchase = Journal.search([('type', '=', 'purchase'), ('company_id', '=', company.id)], limit=1)
        if purchase:
            vals['hms_commission_journal_id'] = purchase.id
    Account = env['account.account'].with_company(company)
    if not company.hms_commission_account_id:
        acc = Account.search([('account_type', '=', 'expense'), ('company_ids', 'in', company.id)], limit=1)
        if acc:
            vals['hms_commission_account_id'] = acc.id
    if not company.hms_pharmacy_location_id:
        wh = env['stock.warehouse'].search([('company_id', '=', company.id)], limit=1)
        if wh:
            vals['hms_pharmacy_location_id'] = wh.lot_stock_id.id
    if vals:
        company.write(vals)


def post_init_hook(env):
    for company in env['res.company'].search([]):
        _setup_company(env, company)
