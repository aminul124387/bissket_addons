/** @odoo-module **/
import { Chatter } from "@mail/chatter/web_portal/chatter";
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";
import { useState } from "@odoo/owl";
import { loadChatterToggleFlag, setChatterShown } from "./chatter_show";

patch(Chatter.prototype, {
    setup() {
        super.setup(...arguments);
        this.itlChat = useState({ hidden: false });
        loadChatterToggleFlag(useService("orm"));
    },
    // "Hide Chatter" button in the chatter top bar
    itlHideChatter() {
        setChatterShown(false);
    },
    // eye button: hides / shows only the message list, keeping the top bar
    itlToggleChat() {
        this.itlChat.hidden = !this.itlChat.hidden;
    },
});
