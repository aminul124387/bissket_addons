/** @odoo-module **/
import { Component, onMounted, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { download } from "@web/core/network/download";
import { _t } from "@web/core/l10n/translation";

export class MadrashaDashboard extends Component {
    static template = "al_ishra_madrasha.Dashboard";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.state = useState({
            loading: true,
            exporting: false,
            options: { student_types: [], classes: [], subjects: [], can_see_fees: false, company: "" },
            filters: { period: "today", student_type_id: 0, class_id: 0, subject_id: 0, date_from: "", date_to: "" },
            data: null,
            now: new Date(),
        });
        onWillStart(async () => {
            this.state.options = await this.orm.call("madrasha.dashboard", "get_filter_options", []);
            await this.load();
        });
        onMounted(() => {
            this.clock = setInterval(() => (this.state.now = new Date()), 30000);
        });
        onWillUnmount(() => clearInterval(this.clock));
    }

    // ------------------------------------------------------------------
    // Data
    // ------------------------------------------------------------------
    async load() {
        this.state.loading = true;
        try {
            this.state.data = await this.orm.call("madrasha.dashboard", "get_dashboard_data", [
                { ...this.state.filters },
            ]);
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
        if (key === "student_type_id") {
            const cls = this.state.options.classes.find((c) => c.id === this.state.filters.class_id);
            if (cls && value && cls.student_type_id[0] !== value) {
                this.state.filters.class_id = 0;
            }
        }
        if (key === "class_id" && this.state.filters.subject_id) {
            const subject = this.state.options.subjects.find((s) => s.id === this.state.filters.subject_id);
            if (subject && value && !subject.class_ids.includes(value)) {
                this.state.filters.subject_id = 0;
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
        Object.assign(this.state.filters, {
            period: "today", student_type_id: 0, class_id: 0, subject_id: 0, date_from: "", date_to: "",
        });
        this.load();
    }

    get classOptions() {
        const typeId = this.state.filters.student_type_id;
        return this.state.options.classes.filter((c) => !typeId || c.student_type_id[0] === typeId);
    }

    get subjectOptions() {
        const classId = this.state.filters.class_id;
        return this.state.options.subjects.filter((s) => !classId || s.class_ids.includes(classId));
    }

    async exportExcel() {
        this.state.exporting = true;
        try {
            await download({
                url: "/madrasha/dashboard/xlsx",
                data: { filters: JSON.stringify(this.state.filters) },
            });
        } catch (e) {
            this.notification.add(_t("The Excel file could not be created."), { type: "danger" });
            throw e;
        } finally {
            this.state.exporting = false;
        }
    }

    // ------------------------------------------------------------------
    // Formatting
    // ------------------------------------------------------------------
    money(value) {
        const cur = this.state.data?.currency || { symbol: "", position: "before" };
        const num = (value || 0).toLocaleString(undefined, { maximumFractionDigits: 0 });
        return cur.position === "after" ? `${num} ${cur.symbol}` : `${cur.symbol} ${num}`;
    }

    get gregorianDate() {
        return this.state.now.toLocaleDateString(undefined, {
            weekday: "long", day: "numeric", month: "long", year: "numeric",
        });
    }

    get hijriDate() {
        try {
            return new Intl.DateTimeFormat("en-u-ca-islamic-umalqura", {
                day: "numeric", month: "long", year: "numeric",
            }).format(this.state.now);
        } catch {
            return "";
        }
    }

    get banglaDate() {
        try {
            return new Intl.DateTimeFormat("bn-BD", { day: "numeric", month: "long", year: "numeric" })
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

    barHeight(day) {
        return `${Math.max(day.rate, day.has_data ? 4 : 0)}%`;
    }

    // ------------------------------------------------------------------
    // Navigation
    // ------------------------------------------------------------------
    get periodDomain() {
        const d = this.state.data;
        return [["date", ">=", d.date_from], ["date", "<=", d.date_to]];
    }

    get scopeDomain() {
        const f = this.state.filters;
        const domain = [];
        if (f.student_type_id) {
            domain.push(["student_type_id", "=", f.student_type_id]);
        }
        if (f.class_id) {
            domain.push(["class_id", "=", f.class_id]);
        }
        return domain;
    }

    openStudents(extra = []) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name: _t("Students"),
            res_model: "madrasha.student",
            views: [[false, "list"], [false, "kanban"], [false, "form"]],
            domain: [["state", "=", "active"], ...this.scopeDomain, ...extra],
        });
    }

    openNewStudents() {
        const d = this.state.data;
        this.openStudents([["admission_date", ">=", d.date_from], ["admission_date", "<=", d.date_to]]);
    }

    openAttendance(status) {
        const domain = [...this.periodDomain, ...this.scopeDomain];
        if (this.state.filters.subject_id) {
            domain.push(["subject_id", "=", this.state.filters.subject_id]);
        }
        if (status === "present") {
            domain.push(["status", "in", ["present", "late"]]);
        } else if (status) {
            domain.push(["status", "=", status]);
        }
        this.action.doAction({
            type: "ir.actions.act_window",
            name: _t("Student Attendance"),
            res_model: "madrasha.attendance.line",
            views: [[false, "list"], [false, "pivot"], [false, "graph"]],
            domain,
        });
    }

    openClass(row) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name: row.name,
            res_model: "madrasha.attendance.line",
            views: [[false, "pivot"], [false, "list"]],
            domain: [...this.periodDomain, ["class_id", "=", row.id]],
            context: { pivot_row_groupby: ["student_id"], pivot_column_groupby: ["status"] },
        });
    }

    openTeacherAttendance(status) {
        const domain = [...this.periodDomain];
        if (status) {
            domain.push(["status", "=", status]);
        }
        this.action.doAction({
            type: "ir.actions.act_window",
            name: _t("Teacher Attendance"),
            res_model: "madrasha.teacher.attendance.line",
            views: [[false, "list"], [false, "pivot"]],
            domain,
        });
    }

    openFees(unpaidOnly) {
        const d = this.state.data;
        const f = this.state.filters;
        const domain = [["student_id", "!=", false], ["move_type", "=", "out_invoice"], ["state", "=", "posted"]];
        if (!unpaidOnly || unpaidOnly === "period") {
            domain.push(["invoice_date", ">=", d.date_from], ["invoice_date", "<=", d.date_to]);
        }
        if (unpaidOnly) {
            domain.push(["payment_state", "in", ["not_paid", "partial"]]);
        }
        if (f.student_type_id) {
            domain.push(["madrasha_student_type_id", "=", f.student_type_id]);
        }
        if (f.class_id) {
            domain.push(["madrasha_class_id", "=", f.class_id]);
        }
        this.action.doAction({
            type: "ir.actions.act_window",
            name: unpaidOnly ? _t("Fee Due") : _t("Fee Invoices"),
            res_model: "account.move",
            views: [[this.state.options.fee_list_view_id || false, "list"], [false, "form"]],
            domain,
            context: { default_move_type: "out_invoice" },
        });
    }

    openRecord(model, id) {
        this.action.doAction({ type: "ir.actions.act_window", res_model: model, res_id: id, views: [[false, "form"]] });
    }

    openAction(xmlid) {
        this.action.doAction(xmlid);
    }
}

registry.category("actions").add("al_ishra_madrasha.dashboard", MadrashaDashboard);
