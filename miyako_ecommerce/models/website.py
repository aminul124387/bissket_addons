import re
from urllib.parse import quote

from odoo import fields, models
from odoo.fields import Domain


class Website(models.Model):
    _inherit = 'website'

    miyako_use_custom_home = fields.Boolean(
        'Use Miyako Homepage', default=True,
        help="Show the Miyako electronics homepage at '/'. Untick to use the normal editable Odoo homepage.")
    miyako_brand_name = fields.Char('Brand Name', default='MIYAKO', translate=True)
    miyako_brand_tagline = fields.Char('Brand Tagline', default='Electronics', translate=True)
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
