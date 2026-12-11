import re
from urllib.parse import quote

from odoo import api, fields, models
from odoo.fields import Domain


class Website(models.Model):
    _inherit = 'website'

    miyako_use_custom_home = fields.Boolean(
        'Use Miyako Homepage', default=True,
        help="Show the Miyako electronics homepage at '/'. Untick to use the normal editable Odoo homepage.")
    miyako_brand_name = fields.Char('Brand Name', default='MIYAKO', translate=True)
    miyako_brand_tagline = fields.Char('Brand Tagline', default='Electronics', translate=True)
    miyako_brand_mark = fields.Image(
        'Logo Emblem', max_width=256, max_height=256,
        help="Square emblem shown left of the brand name in the header and footer (PNG, at least 128x128).")
    miyako_use_text_logo = fields.Boolean(
        'Use Text Logo', default=True,
        help="Show the brand name as a styled text logo. Untick to show the website logo image instead.")
    miyako_top_notice = fields.Char(
        'Top Bar Message', translate=True,
        default='Genuine products with official warranty - Cash on delivery available')
    miyako_hotline = fields.Char('Hotline Number')
    miyako_support_email = fields.Char('Support Email')
    miyako_address = fields.Char('Shop Address', translate=True)
    miyako_opening_hours = fields.Char('Opening Hours', translate=True, default='Sat - Thu: 10:00 AM - 9:00 PM')
    miyako_whatsapp_number = fields.Char(
        'WhatsApp Number',
        help="Full international number, e.g. +8801712345678. Leave empty to hide all WhatsApp buttons.")
    miyako_whatsapp_message = fields.Char(
        'WhatsApp Greeting', translate=True, default="Hello! I'd like to know more about your products.")
    miyako_facebook_url = fields.Char('Facebook Page URL')
    miyako_youtube_url = fields.Char('YouTube Channel URL')
    miyako_instagram_url = fields.Char('Instagram URL')
    miyako_home_product_limit = fields.Integer('Products per Homepage Row', default=10)
    miyako_home_category_rows = fields.Integer(
        'Category Rows on Homepage', default=4,
        help="How many top-level categories get their own product row on the homepage.")

    # ------------------------------------------------------------------
    # WhatsApp helpers (used from QWeb)
    # ------------------------------------------------------------------
    def miyako_whatsapp_digits(self):
        self.ensure_one()
        return re.sub(r'\D', '', self.miyako_whatsapp_number or '')

    def miyako_whatsapp_url(self, message=None):
        """wa.me click-to-chat link, or False when no number is configured."""
        self.ensure_one()
        digits = self.miyako_whatsapp_digits()
        if not digits:
            return False
        text = message if message is not None else (self.miyako_whatsapp_message or '')
        url = 'https://wa.me/%s' % digits
        return '%s?text=%s' % (url, quote(text)) if text else url

    def miyako_product_whatsapp_url(self, product, price=None):
        self.ensure_one()
        lines = ["Hello! I want to order this product:", product.display_name]
        if price:
            lines.append("Price: %s" % price)
        lines.append(self.get_base_url() + product.website_url)
        return self.miyako_whatsapp_url('\n'.join(lines))

    # ------------------------------------------------------------------
    # Data for header / homepage
    # ------------------------------------------------------------------
    def miyako_menu_categories(self, limit=14):
        """Top-level public categories that contain published products."""
        self.ensure_one()
        domain = Domain('parent_id', '=', False) & Domain('website_id', 'in', [False, self.id])
        domain &= Domain('has_published_products', '=', True)
        return self.env['product.public.category'].sudo().search(domain, limit=limit)

    def miyako_published_product_domain(self):
        self.ensure_one()
        return Domain.AND([self.sale_product_domain(), [('is_published', '=', True)]])

    # ---------------------------------------------------------------- ERP menu
    ERP_MENU_URL = '/erp-software'
    ERP_MENU_ITEMS = [
        ('Madrasha Management Software', '/erp-software/madrasha-management'),
        ('Hospital Management Software', '/erp-software/hospital-management'),
    ]

    @api.model
    def _miyako_ensure_erp_menu(self):
        """Add an "ERP Software" dropdown (with its two products) to every website's top menu,
        just before "Contact us". Safe to run on every module update."""
        Menu = self.env['website.menu'].sudo()
        for website in self.sudo().search([]):
            root = website.menu_id
            if not root:
                continue
            # Odoo stores a dropdown parent's url as '#', so find it through its items or its name.
            parent = Menu.search([('url', 'in', [u for _n, u in self.ERP_MENU_ITEMS]),
                                  ('website_id', '=', website.id)], limit=1).parent_id
            if not parent or parent == root:
                parent = Menu.search([('parent_id', '=', root.id), '|', ('url', '=', self.ERP_MENU_URL),
                                      ('name', '=', 'ERP Software')], limit=1)
            if not parent:
                parent = Menu.create({'name': 'ERP Software', 'url': self.ERP_MENU_URL,
                                      'parent_id': root.id, 'website_id': website.id})
                siblings = root.child_id.sorted('sequence') - parent
                contact = siblings.filtered(lambda m: 'contact' in (m.url or ''))[:1]
                ordered = list(siblings)
                ordered.insert(ordered.index(contact) if contact else len(ordered), parent)
                for seq, menu in enumerate(ordered, start=1):
                    menu.sequence = seq * 10
            for seq, (name, url) in enumerate(self.ERP_MENU_ITEMS, start=1):
                if not Menu.search([('parent_id', '=', parent.id), ('url', '=', url)], limit=1):
                    Menu.create({'name': name, 'url': url, 'parent_id': parent.id,
                                 'website_id': website.id, 'sequence': seq * 10})
        return True
