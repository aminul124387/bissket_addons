import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";

/**
 * Magnifies the product image under the mouse cursor on the product page.
 * Only on devices with a real mouse; touch devices keep Odoo's tap-to-view.
 */
export class MiyakoHoverZoom extends Interaction {
    static selector = ".miyako_product_page .o_wsale_product_images";
    dynamicContent = {
        _root: {
            "t-on-mousemove": this.onMouseMove,
            "t-on-mouseleave": this.reset,
        },
    };

    setup() {
        this.enabled = window.matchMedia("(hover: hover) and (pointer: fine)").matches;
        this.activeImg = null;
    }

    onMouseMove(ev) {
        if (!this.enabled || document.body.classList.contains("editor_enable")) {
            return;
        }
        const img = ev.target.closest("img.product_detail_img");
        if (img !== this.activeImg) {
            this.reset();
        }
        if (!img) {
            return;
        }
        const rect = img.getBoundingClientRect();
        const x = Math.min(100, Math.max(0, ((ev.clientX - rect.left) / rect.width) * 100));
        const y = Math.min(100, Math.max(0, ((ev.clientY - rect.top) / rect.height) * 100));
        // Load the full-resolution image (if Odoo provides one) the first time it is zoomed.
        if (!img.dataset.miyakoHd) {
            img.dataset.miyakoHd = "1";
            const hdSrc = img.dataset.zoomImage || img.getAttribute("src").replace("/image_1024/", "/image_1920/");
            if (hdSrc !== img.getAttribute("src")) {
                img.removeAttribute("srcset");
                img.src = hdSrc;
            }
        }
        img.style.transformOrigin = `${x}% ${y}%`;
        img.classList.add("miyako_zoomed");
        img.closest(".o_product_detail_img_wrapper")?.classList.add("miyako_zoom_wrap");
        this.activeImg = img;
    }

    reset() {
        if (this.activeImg) {
            this.activeImg.classList.remove("miyako_zoomed");
            this.activeImg.style.transformOrigin = "";
            this.activeImg = null;
        }
    }

    destroy() {
        this.reset();
    }
}

registry.category("public.interactions").add("miyako_ecommerce.hover_zoom", MiyakoHoverZoom);
