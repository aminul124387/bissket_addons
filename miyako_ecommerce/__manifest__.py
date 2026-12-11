{
    'name': 'Miyako Electronics eCommerce Theme',
    'version': '19.0.1.2.0',
    'category': 'Website/Website',
    'summary': 'Professional electronics shop: custom header/footer, dynamic homepage, '
               'hover-zoom product page, Buy Now + Add to Cart, stock display and WhatsApp ordering',
    'description': """
Miyako Electronics eCommerce Theme
==================================

A complete storefront for an electronics shop on Odoo 19, built on top of the
standard eCommerce (website_sale) so orders, stock, pricelists and payments keep
working the standard way.

* Professional header: top info bar, text or image logo, product search with
  autocomplete, account / wishlist / cart icons, "All Categories" menu.
* Dynamic homepage: banner slider (managed from the backend), service strip,
  category tiles, Featured / New Arrivals / Hot Deals and per-category product rows.
* Product cards: front image with back image on hover, discount badge, price,
  old price, stock badge, Add to Cart and Buy Now.
* Product page: mouse-hover image zoom, price, stock, variants, quantity,
  Add to Cart and Buy Now on the same row, WhatsApp order button, and
  Description / Specifications / Warranty tabs.
* Floating WhatsApp chat button on every page.
* Menu reduced to three pages: Home, Miyako Electronics (shop) and Contact Us.

Settings: Website > Configuration > Miyako Theme Settings.
Banners:  Website > Configuration > Homepage Banners.
    """,
    'author': 'Aminul',
    'license': 'LGPL-3',
    'depends': ['website_sale', 'website_sale_stock', 'website_sale_wishlist'],
    'data': [
        'security/ir.model.access.csv',
        'views/miyako_banner_views.xml',
        'views/website_views.xml',
        'views/product_template_views.xml',
        'views/layout_templates.xml',
        'views/home_templates.xml',
        'views/product_templates.xml',
        'views/shop_templates.xml',
        'views/erp_templates.xml',
        'data/erp_menu_data.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'miyako_ecommerce/static/src/scss/miyako.scss',
            'miyako_ecommerce/static/src/scss/miyako_erp.scss',
            'miyako_ecommerce/static/src/js/miyako_zoom.js',
            'miyako_ecommerce/static/src/js/miyako_buy_now.js',
        ],
    },
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': True,
    'auto_install': False,
}
