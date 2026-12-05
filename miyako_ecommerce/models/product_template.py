from odoo import fields, models
from odoo.http import request

# Cards say "Only N left" at or below this quantity.
LOW_STOCK_QTY = 5


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    miyako_is_featured = fields.Boolean(
        'Featured on Homepage', help="Show this product in the 'Featured Products' row of the homepage.")
    miyako_warranty = fields.Char(
        'Warranty', translate=True, help="e.g. '1 Year Service Warranty'. Shown on the product page.")
    miyako_brand = fields.Char('Brand', help="Shown on product cards and the product page.")
    miyako_specification = fields.Html(
        'Specifications', translate=True, sanitize=True,
        help="Shown in the 'Specifications' tab of the product page. "
             "Attribute values of the product are listed there as well.")

    def _miyako_stock_info(self):
        """Stock badge data for cards and the product page.

        Products that do not track inventory are always 'in' stock.
        Returns {'state': 'in' | 'low' | 'out', 'qty': float or None}.
        """
        self.ensure_one()
        product = self.sudo()
        if product.type == 'combo' or not product.is_storable:
            return {'state': 'in', 'qty': None}
        website = request.website if request else self.env['website'].get_current_website()
        qty = sum(website._get_product_available_qty(variant) for variant in product.product_variant_ids)
        if qty <= 0:
            return {'state': 'in' if product.allow_out_of_stock_order else 'out', 'qty': 0}
        return {'state': 'low' if qty <= LOW_STOCK_QTY else 'in', 'qty': qty}

    def _miyako_discount_percent(self, price_vals):
        """Discount in whole percent from a _get_sales_prices() entry, or 0."""
        base = price_vals.get('base_price') or 0
        price = price_vals.get('price_reduce') or 0
        if base and price and base > price:
            return int(round((base - price) * 100.0 / base))
        return 0
