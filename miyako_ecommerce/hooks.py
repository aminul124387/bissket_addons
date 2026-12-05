import logging

_logger = logging.getLogger(__name__)

# Optional website_sale views the theme relies on (Buy Now button, quantity selector).
VIEWS_TO_ACTIVATE = [
    'website_sale.product_buy_now',
    'website_sale.product_quantity',
]
# Menu entries removed so the site has three pages: Home, Miyako Electronics, Contact Us.
MENU_URLS_TO_REMOVE = ['/our-services', '/about-us']


def post_init_hook(env):
    View = env['ir.ui.view'].with_context(active_test=False)
    for key in VIEWS_TO_ACTIVATE:
        views = View.search([('key', '=', key)])
        views.write({'active': True})
        _logger.info("Miyako: activated %s (%s views)", key, len(views))

    # Let Odoo show its stock messages (low stock / out of stock) on the product page.
    env['ir.default'].set('product.template', 'show_availability', True)
    env['product.template'].with_context(active_test=False).search([]).write({'show_availability': True})

    for website in env['website'].search([]):
        menus = env['website.menu'].search([('website_id', '=', website.id)])
        for menu in menus:
            if menu.url == '/shop':
                menu.name = 'Miyako Electronics'
            elif menu.url in MENU_URLS_TO_REMOVE:
                _logger.info("Miyako: removing menu %r (%s) of website %s", menu.name, menu.url, website.id)
                menu.unlink()
