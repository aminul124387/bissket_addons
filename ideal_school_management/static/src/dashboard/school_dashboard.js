/** @odoo-module **/
import { Component, onMounted, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";

export class SchoolDashboard extends Component {
    static template = "ideal_school_management.Dashboard";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({
            loading: true,
            options: { classes: [], sections: [], can_see_fees: false, company: "", eiin: "", name_bn: "" },
            filters: { period: "today", class_id: 0, section_id: 0, date_from: "", date_to: "" },
            data: null,
            now: new Date(),
        });
        this.periods = [
            ["today", _t("Today")],
            ["week", _t("This Week")],
            ["month", _t("This Month")],
            ["year", _t("Session")],
            ["custom", _t("Custom")],
        ];
        onWillStart(async () => {
            this.state.options = await this.orm.call("ism.dashboard", "get_filter_options", []);
            await this.load();
        });
        onMounted(() => {
            this.clock = setInterval(() => (this.state.now = new Date()), 30000);
        });
        onWillUnmount(() => clearInterval(this.clock));
    }

    async load() {
        this.state.loading = true;
        try {
            this.state.data = await this.orm.call("ism.dashboard", "get_dashboard_data", [{ ...this.state.filters }]);
        } finally {
            this.state.loading = false;
        }
    }

    setPeriod(period) {
        this.state.filters.period = period;
        if (period !== "custom") {
            this.load();
        }
    }

    onFilterChange(key, ev) {
        const value = parseInt(ev.target.value) || 0;
        this.state.filters[key] = value;
        if (key === "class_id") {
            const section = this.state.options.sections.find((s) => s.id === this.state.filters.section_id);
            if (section && value && section.class_id[0] !== value) {
                this.state.filters.section_id = 0;
            }
        }
        this.load();
    }

    onDateChange(key, ev) {
        this.state.filters[key] = ev.target.value;
        if (this.state.filters.date_from && this.state.filters.date_to) {
            this.load();
        }
    }

    resetFilters() {
        Object.assign(this.state.filters, { period: "today", class_id: 0, section_id: 0, date_from: "", date_to: "" });
        this.load();
    }

    get sectionOptions() {
        const classId = this.state.filters.class_id;
        return this.state.options.sections.filter((s) => !classId || s.class_id[0] === classId);
    }

    // ------------------------------------------------------------------
    // Formatting
    // ------------------------------------------------------------------
    money(value) {
        const cur = this.state.data?.currency || { symbol: "", position: "before" };
        const num = Math.round(value || 0).toLocaleString("en-IN");
        return cur.position === "after" ? `${num} ${cur.symbol}` : `${cur.symbol} ${num}`;
    }

    get todayLabel() {
        return this.state.now.toLocaleDateString(undefined, {
            weekday: "long", day: "numeric", month: "long", year: "numeric",
        });
    }

    get banglaDate() {
        try {
            return new Intl.DateTimeFormat("bn-BD", { weekday: "long", day: "numeric", month: "long", year: "numeric" })
                .format(this.state.now);
        } catch {
            return "";
        }
    }

    get time() {
        return this.state.now.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
    }

    rateClass(rate) {
        if (rate >= 90) {
            return "text-success";
        }
        if (rate >= 75) {
            return "text-warning";
        }
        return "text-danger";
    }

    barStyle(rate) {
        const color = rate >= 90 ? "#1e8449" : rate >= 75 ? "#e58e26" : "#c0392b";
        return `height: ${Math.max(rate, 2)}%; background: ${color};`;
    }

    collectedPct(row) {
        return row.billed ? Math.round((row.collected * 100) / row.billed) : 0;
    }

    get pipelineMax() {
        return Math.max(1, ...(this.state.data?.pipeline || []).map((p) => p.count));
    }

    // ------------------------------------------------------------------
    // Navigation
    // ------------------------------------------------------------------
    scopeDomain(classField = "class_id", sectionField = "section_id") {
        const domain = [];
        if (this.state.filters.class_id) {
            domain.push([classField, "=", this.state.filters.class_id]);
        }
        if (this.state.filters.section_id && sectionField) {
            domain.push([sectionField, "=", this.state.filters.section_id]);
        }
        return domain;
    }

    periodDomain(field) {
        const d = this.state.data;
        return d ? [[field, ">=", d.date_from], [field, "<=", d.date_to]] : [];
    }

    open(resModel, name, domain = [], extra = {}) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name,
            res_model: resModel,
            views: extra.views || [[false, "list"], [false, "form"]],
            domain,
            context: extra.context || {},
        });
    }

    openRecord(resModel, id) {
        this.action.doAction({ type: "ir.actions.act_window", res_model: resModel, res_id: id, views: [[false, "form"]] });
    }

    openStudents(extraDomain = []) {
        this.open("ism.student", _t("Students"), [["state", "=", "active"], ...this.scopeDomain(), ...extraDomain],
            { views: [[false, "list"], [false, "kanban"], [false, "form"]] });
    }

    openTeachers() {
        this.action.doAction("ideal_school_management.action_ism_teacher");
    }

    openAttendance(status) {
        const domain = [["state", "=", "done"], ["subject_id", "=", false], ...this.scopeDomain(), ...this.periodDomain("date")];
        if (status) {
            domain.push(["status", "=", status]);
        }
        this.open("ism.attendance.line", _t("Attendance"), domain);
    }

    openSection(row) {
        this.open("ism.student", row.name, [["section_id", "=", row.id], ["state", "=", "active"]]);
    }

    takeAttendance(row) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "ism.attendance.sheet",
            views: [[false, "form"]],
            context: { default_class_id: row.class_id, default_section_id: row.id },
        });
    }

    openFees(unpaid) {
        const domain = [["ism_student_id", "!=", false], ["move_type", "=", "out_invoice"], ["state", "=", "posted"],
            ...this.scopeDomain("ism_class_id", "ism_section_id")];
        if (unpaid) {
            domain.push(["payment_state", "in", ["not_paid", "partial"]]);
        } else {
            domain.push(...this.periodDomain("invoice_date"));
        }
        this.open("account.move", unpaid ? _t("Fee Due") : _t("Fee Invoices"), domain,
            { context: { create: false, default_move_type: "out_invoice" } });
    }

    openAdmissions(state) {
        const domain = state ? [["state", "=", state]] : [["state", "not in", ["enrolled", "rejected"]]];
        if (this.state.filters.class_id) {
            domain.push(["class_id", "=", this.state.filters.class_id]);
        }
        this.open("ism.admission", _t("Admissions"), domain,
            { views: [[false, "kanban"], [false, "list"], [false, "form"]] });
    }

    openMeetingRequests() {
        this.open("ism.meeting", _t("Meeting Requests"), [["state", "=", "requested"]]);
    }

    openHomework() {
        this.open("ism.homework", _t("Open Homework"), [["state", "=", "assigned"], ...this.scopeDomain()]);
    }

    openCertificateRequests() {
        this.open("ism.certificate", _t("Certificate Requests"), [["state", "=", "requested"]]);
    }

    openExam(id) {
        this.openRecord("ism.exam", id);
    }

    quick(xmlid) {
        this.action.doAction(xmlid);
    }
}

registry.category("actions").add("ideal_school_management.dashboard", SchoolDashboard);
