/** @odoo-module **/
import { Component, onMounted, onWillUnmount, useEffect, useRef, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { user } from "@web/core/user";
import { NavBar } from "@web/webclient/navbar/navbar";
import { computeAppsAndMenuItems } from "@web/webclient/menus/menu_helpers";

const OPEN = "HMS:LAUNCHER-OPEN";
const TOGGLE = "HMS:LAUNCHER-TOGGLE";

/** src for an app icon: Odoo sends a URL, a data URL or raw base64 (PNG, or SVG starting with "P"). */
export function appIconSrc(app) {
    const data = app.webIconData;
    if (!data) {
        return false;
    }
    if (data.startsWith("data:") || data.startsWith("/")) {
        return data;
    }
    const prefix = data.startsWith("P") ? "data:image/svg+xml;base64," : "data:image/png;base64,";
    return prefix + data.replace(/\s/g, "");
}

/**
 * Full-screen app grid like the Odoo Enterprise home menu: opened from the
 * navbar apps button (or Alt+H), and on start when no app is open yet.
 * Typing searches apps and their menus; arrows + Enter open, Esc closes.
 */
export class HmsAppLauncher extends Component {
    static template = "general_hospital_v_03.AppLauncher";
    static props = {};

    setup() {
        this.menuService = useService("menu");
        this.state = useState({ open: false, query: "", active: 0 });
        this.searchRef = useRef("search");
        this.userName = user.name;
        const bus = this.env.bus;
        const open = () => this.open();
        const toggle = () => (this.state.open ? this.close() : this.open());
        bus.addEventListener(OPEN, open);
        bus.addEventListener(TOGGLE, toggle);
        this.onKey = (ev) => {
            if (this.state.open && ev.key === "Escape") {
                this.close();
            }
        };
        window.addEventListener("keydown", this.onKey);
        onWillUnmount(() => {
            bus.removeEventListener(OPEN, open);
            bus.removeEventListener(TOGGLE, toggle);
            window.removeEventListener("keydown", this.onKey);
        });
        onMounted(() => {
            // Enterprise-like start: show the apps when the web client opens with no action in the URL
            const path = window.location.pathname.replace(/\/+$/, "");
            if ((path === "/odoo" || path === "/web") && !window.location.hash) {
                this.open();
            }
        });
        useEffect(
            (isOpen) => {
                if (isOpen) {
                    this.searchRef.el?.focus();
                }
            },
            () => [this.state.open]
        );
    }

    get data() {
        return computeAppsAndMenuItems(this.menuService.getMenuAsTree("root"));
    }

    get greeting() {
        const h = new Date().getHours();
        return h < 12 ? _t("Good morning") : h < 17 ? _t("Good afternoon") : _t("Good evening");
    }

    get today() {
        return new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long", year: "numeric" });
    }

    get results() {
        const { apps, menuItems } = this.data;
        const q = this.state.query.trim().toLowerCase();
        if (!q) {
            return { apps, items: [] };
        }
        return {
            apps: apps.filter((a) => a.label.toLowerCase().includes(q)),
            items: menuItems.filter((m) => m.label.toLowerCase().includes(q)).slice(0, 12),
        };
    }

    get flat() {
        const r = this.results;
        return [...r.apps, ...r.items];
    }

    iconSrc(app) {
        return appIconSrc(app);
    }

    open() {
        this.state.query = "";
        this.state.active = 0;
        this.state.open = true;
    }

    close() {
        this.state.open = false;
    }

    async select(entry) {
        this.close();
        await this.menuService.selectMenu(entry.id);
    }

    onSearchInput(ev) {
        this.state.query = ev.target.value;
        this.state.active = 0;
    }

    onSearchKeydown(ev) {
        const list = this.flat;
        if (ev.key === "ArrowDown" || ev.key === "ArrowRight") {
            this.state.active = Math.min(this.state.active + 1, list.length - 1);
            ev.preventDefault();
        } else if (ev.key === "ArrowUp" || ev.key === "ArrowLeft") {
            this.state.active = Math.max(this.state.active - 1, 0);
            ev.preventDefault();
        } else if (ev.key === "Enter" && list[this.state.active]) {
            this.select(list[this.state.active]);
        }
    }

    onBackdropClick(ev) {
        if (ev.target === ev.currentTarget && this.menuService.getCurrentApp()) {
            this.close();
        }
    }
}

registry.category("main_components").add("hms.AppLauncher", { Component: HmsAppLauncher });

// The navbar apps button opens the launcher instead of the plain dropdown list.
patch(NavBar.prototype, {
    hmsToggleLauncher() {
        this.env.bus.trigger(TOGGLE);
    },
    hmsIconSrc(app) {
        return appIconSrc(app);
    },
});
