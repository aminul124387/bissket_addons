{
    'name': 'Website Dynamic Banner Carousel',
    'version': '19.0.1.0.0',
    'category': 'Website/Website',
    'summary': 'Drag-and-drop banner carousel snippet backed by a manageable list of slides',
    'description': """
Website Dynamic Banner Carousel
================================

Odoo's built-in "Carousel" snippet (Structure block) already covers a
*standard* static slideshow that you edit directly on the page.

This module adds a *dynamic* version for the eCommerce homepage / any
page: a "Dynamic Banner Carousel" snippet you drag onto a page once,
which then automatically displays whichever slides are configured in
Website > Configuration > Banner Slides - image, title, subtitle,
button label/link, publish flag, optional start/end dates and
per-website scoping.

Add, reorder, publish/unpublish or schedule slides from one place and
every page using the snippet updates automatically - no need to edit
each page's carousel content by hand.
    """,
    'author': 'Aminul',
    'license': 'LGPL-3',
    'depends': ['website'],
    'data': [
        'security/ir.model.access.csv',
        'views/website_banner_slide_views.xml',
        'views/snippets/s_dynamic_banner_carousel.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'website_dynamic_banner_carousel/static/src/scss/dynamic_banner_carousel.scss',
        ],
    },
    'installable': True,
    'application': False,
    'auto_install': False,
}
