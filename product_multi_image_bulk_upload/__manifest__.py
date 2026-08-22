{
    'name': 'Website Product Bulk/Multi Image Upload',
    'version': '19.0.1.0.0',
    'category': 'Website/Website',
    'summary': 'Bulk / dynamic upload of multiple extra images on Product Template for the eCommerce website gallery',
    'description': """
Website Product Bulk Multi Image Upload
========================================

Odoo already natively supports multiple "Extra Product Media" images per
product (the ``product.image`` model), automatically shown as an image
gallery / carousel on the eCommerce product page. That part needs no
custom code.

What this module adds is a **dynamic, bulk way to create those images**
straight from the Product Template form, instead of adding them one by
one:

* A "Bulk Add Images" smart button on the Product Template form.
* A wizard where you select several image files at once
  (multi-file picker).
* On confirm, one ``product.image`` (Extra Product Media) record is
  created per selected file, automatically sequenced and linked to the
  product template.
* Images show up immediately in the native website product image
  gallery/carousel - no template overrides, so it keeps working across
  future Odoo upgrades.

    """,
    'author': 'Aminul',
    'license': 'LGPL-3',
    'depends': ['website_sale'],
    'data': [
        'security/ir.model.access.csv',
        'wizard/product_multi_image_wizard_views.xml',
        'views/product_template_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
