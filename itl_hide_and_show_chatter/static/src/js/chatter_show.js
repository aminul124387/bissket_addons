/** @odoo-module **/
import { ControlPanel } from "@web/search/control_panel/control_panel";
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";

/**
 * The chatter is HIDDEN by default on every form. The state lives in two <body> classes:
 *   - o_itl_chatter_shown  : the user clicked "Show Chatter" (reset when a new view opens)
 *   - o_itl_chatter_always : the user has no toggle permission -> chatter always visible
 * CSS does the hiding, so the chatter never flashes on load.
 */
const SHOWN = "o_itl_chatter_shown";
const ALWAYS = "o_itl_chatter_always";

let flagPromise = null;

export function loadChatterToggleFlag(orm) {
    if (!flagPromise) {
        flagPromise = Promise.all([
            orm.call("res.users", "get_chatter_toggle_flag", []),
            orm.call("res.users", "get_chatter_toggle_group_flag", []),
        ])
            .then(([userData, groupData]) => {
                const enabled = userData?.enable_chatter_button === 1 || groupData?.enable_chatter_group === 1;
                document.body.classList.toggle(ALWAYS, !enabled);
                return enabled;
            })
            .catch((error) => {
                console.warn("Chatter toggle: could not load permission flags", error);
                document.body.classList.add(ALWAYS); // fail safe: keep the chatter visible
                return false;
            });
    }
    return flagPromise;
}

export function setChatterShown(shown) {
    document.body.classList.toggle(SHOWN, Boolean(shown));
}

patch(ControlPanel.prototype, {
    setup() {
        super.setup(...arguments);
        // every newly opened view starts with the chatter hidden
        setChatterShown(false);
        loadChatterToggleFlag(useService("orm"));
    },
    showChatter() {
        setChatterShown(true);
    },
});
