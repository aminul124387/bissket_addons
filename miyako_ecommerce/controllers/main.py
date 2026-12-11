import logging

from odoo import http
from odoo.fields import Domain
from odoo.http import request

from odoo.addons.website.controllers.main import Website

from .erp import ERP_CONTACT, ERP_PRODUCTS, _whatsapp_url

_logger = logging.getLogger(__name__)


class MiyakoWebsite(Website):

    @http.route()
    def index(self, **kw):
        website = request.website
        homepage_url = website._get_cached('homepage_url')
        if website.miyako_use_custom_home and (not homepage_url or homepage_url == '/'):
            return request.render('miyako_ecommerce.homepage', self._miyako_home_values(website))
        return super().index(**kw)

    def _miyako_home_values(self, website):
        Product = request.env['product.template']
        base_domain = website.miyako_published_product_domain()
        limit = max(website.miyako_home_product_limit or 10, 1)

        def products(extra_domain, order='website_sequence, id desc'):
            return Product.search(Domain.AND([base_domain, extra_domain]), limit=limit, order=order)

        banner_domain = Domain('website_id', 'in', [False, website.id])
        Banner = request.env['miyako.home.banner'].sudo()
        hero_banners = Banner.search(banner_domain & Domain('position', '=', 'hero'))
        promo_banners = Banner.search(banner_domain & Domain('position', '=', 'promo'), limit=3)

        categories = website.miyako_menu_categories(limit=12)
        featured = products([('miyako_is_featured', '=', True)])
        new_arrivals = products([], order='create_date desc, id desc')
        deals = products([('compare_list_price', '>', 0)])
        deals = deals.filtered(lambda p: p.compare_list_price > p.list_price)

        category_rows = []
        for category in categories[:max(website.miyako_home_category_rows, 0)]:
            cat_products = products([('public_categ_ids', 'child_of', category.id)])
            if cat_products:
                category_rows.append((category, cat_products))

        all_products = featured | new_arrivals | deals
        for _category, cat_products in category_rows:
            all_products |= cat_products
        prices = all_products._get_sales_prices(website)

        return {
            'hero_banners': hero_banners,
            'promo_banners': promo_banners,
            'categories': categories,
            'featured_products': featured,
            'new_arrivals': new_arrivals,
            'deal_products': deals,
            'category_rows': category_rows,
            'miyako_prices': prices,
            'main_object': website,
            'erp_products': ERP_PRODUCTS,
            'erp_contact': ERP_CONTACT,
            'erp_whatsapp_url': _whatsapp_url,
        }


class MiyakoCart(http.Controller):

    @http.route('/miyako/cart/add', type='http', auth='public', methods=['POST'], website=True, sitemap=False)
    def miyako_cart_add(self, product_id, buy_now=None, **kw):
        """Add one unit of a single-variant product from a product card.

        Products with variants are sent to their product page so the customer
        can choose options first.
        """
        try:
            product = request.env['product.product'].browse(int(product_id)).exists()
        except (TypeError, ValueError):
            product = request.env['product.product']
        if not product or not product._is_add_to_cart_allowed():
            return request.redirect('/shop')
        if product.product_tmpl_id.product_variant_count > 1:
            return request.redirect(product.website_url)

        order = request.cart or request.website._create_cart()
        values = order.with_context(skip_cart_verification=True)._cart_add(product_id=product.id, quantity=1)
        order._verify_cart_after_update()
        if values.get('warning'):
            _logger.info("Miyako cart add warning for product %s: %s", product.id, values['warning'])
        if buy_now:
            return request.redirect('/shop/checkout?try_skip_step=true')
        return request.redirect('/shop/cart')
