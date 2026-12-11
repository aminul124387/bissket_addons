import { patch } from "@web/core/utils/patch";
import { redirect } from "@web/core/utils/urls";
import { CartService } from "@website_sale/js/cart_service";

/**
 * "Buy now" goes straight to checkout (address -> payment) instead of the cart page.
 * Odoo only sets `shouldRedirectToCart` for Buy now, so "Add to cart" is unchanged.
 */
patch(CartService.prototype, {
    async _makeRequest(params) {
        if (!params.shouldRedirectToCart) {
            return super._makeRequest(params);
        }
        const quantity = await super._makeRequest({ ...params, shouldRedirectToCart: false });
        redirect("/shop/checkout?try_skip_step=true");
        return quantity;
    },
});
