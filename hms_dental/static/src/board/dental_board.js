/** @odoo-module **/
import { Component, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { DentalChart } from "../chart/dental_chart";

/** Dental treatment board: find a case, see its chart and plan, assign treatments with a click. */
export class DentalBoard extends Component {
    static template = "hms_dental.DentalBoard";
    static components = { DentalChart };
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({
            search: "", status: "active", dentistId: "", dateFrom: "", dateTo: "",
            cases: [], dentists: [], kpi: {}, caseId: false, loading: true,
        });
        onWillStart(() => this.load());
    }

    async load() {
        this.state.loading = true;
        const res = await this.orm.call("hms.dental.case", "get_board_data", [], {
            search: this.state.search, state: this.state.status, dentist_id: this.state.dentistId || false,
            date_from: this.state.dateFrom || false, date_to: this.state.dateTo || false,
        });
        Object.assign(this.state, { cases: res.cases, dentists: res.dentists, kpi: res.kpi, loading: false });
        if (this.state.caseId && !res.cases.some((c) => c.id === this.state.caseId)) {
            this.state.caseId = false;
        }
        if (!this.state.caseId && res.cases.length) {
            this.state.caseId = res.cases[0].id;
        }
    }

    onSearchKey(ev) {
        if (ev.key === "Enter") {
            this.load();
        }
    }

    select(c) {
        this.state.caseId = c.id;
    }

    get current() {
        return this.state.cases.find((c) => c.id === this.state.caseId);
    }

    openCase() {
        this.action.doAction({
            type: "ir.actions.act_window", res_model: "hms.dental.case", res_id: this.state.caseId,
            views: [[false, "form"]], target: "current",
        });
    }

    newCase() {
        this.action.doAction({
            type: "ir.actions.act_window", res_model: "hms.dental.case", views: [[false, "form"]], target: "current",
        });
    }

    async onChartChanged() {
        await this.load();
    }
}

registry.category("actions").add("hms_dental_board", DentalBoard);
