/** @odoo-module **/
import { Component, onMounted, onWillStart, onWillUnmount, useRef, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { loadBundle } from "@web/core/assets";
import { _t } from "@web/core/l10n/translation";

const PALETTE = ["#714b67", "#017e84", "#d97706", "#0284c7", "#16a34a", "#dc2626", "#8a7dad", "#b07a61", "#5c688c", "#6f9469"];

export class HmsDashboard extends Component {
    static template = "general_hospital_v_03.HmsDashboard";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({
            period: "today",
            departmentId: "",
            dateFrom: "",
            dateTo: "",
            data: null,
            loading: true,
        });
        this.trendRef = useRef("trend");
        this.typeRef = useRef("byType");
        this.deptRef = useRef("byDept");
        this.charts = [];
        this.periods = [
            { key: "today", label: _t("Today") },
            { key: "week", label: _t("This Week") },
            { key: "month", label: _t("This Month") },
            { key: "year", label: _t("This Year") },
            { key: "custom", label: _t("Custom") },
        ];
        onWillStart(async () => {
            await loadBundle("web.chartjs_lib");
            await this.load();
        });
        onMounted(() => this.renderCharts());
        onWillUnmount(() => this.destroyCharts());
    }

    async load() {
        this.state.loading = true;
        this.state.data = await this.orm.call("hms.dashboard", "get_data", [], {
            period: this.state.period,
            department_id: this.state.departmentId ? parseInt(this.state.departmentId) : false,
            date_from: this.state.dateFrom || false,
            date_to: this.state.dateTo || false,
        });
        this.state.loading = false;
    }

    async refresh() {
        await this.load();
        this.renderCharts();
    }

    async setPeriod(key) {
        this.state.period = key;
        if (key !== "custom" || (this.state.dateFrom && this.state.dateTo)) {
            await this.refresh();
        }
    }

    async onDepartment(ev) {
        this.state.departmentId = ev.target.value;
        await this.refresh();
    }

    async onCustomDate(field, ev) {
        this.state[field] = ev.target.value;
        if (this.state.dateFrom && this.state.dateTo) {
            await this.refresh();
        }
    }

    money(value) {
        const cur = this.state.data?.currency || { symbol: "৳", position: "before", digits: 2 };
        const num = (value || 0).toLocaleString(undefined, { minimumFractionDigits: 0, maximumFractionDigits: cur.digits });
        return cur.position === "after" ? `${num} ${cur.symbol}` : `${cur.symbol} ${num}`;
    }

    destroyCharts() {
        for (const chart of this.charts) {
            chart.destroy();
        }
        this.charts = [];
    }

    renderCharts() {
        this.destroyCharts();
        const data = this.state.data;
        if (!data || !window.Chart) {
            return;
        }
        const Chart = window.Chart;
        if (this.trendRef.el) {
            this.charts.push(new Chart(this.trendRef.el, {
                type: "line",
                data: {
                    labels: data.trend.map((r) => r.label),
                    datasets: [{
                        label: _t("Billed Income"),
                        data: data.trend.map((r) => r.value),
                        borderColor: "#017e84",
                        backgroundColor: "rgba(1,126,132,0.12)",
                        fill: true,
                        tension: 0.35,
                        pointRadius: 2,
                    }],
                },
                options: { maintainAspectRatio: false, plugins: { legend: { display: false } },
                           scales: { y: { beginAtZero: true } } },
            }));
        }
        if (this.typeRef.el) {
            this.charts.push(new Chart(this.typeRef.el, {
                type: "doughnut",
                data: {
                    labels: data.income_by_category.map((r) => r.label),
                    datasets: [{ data: data.income_by_category.map((r) => r.value), backgroundColor: PALETTE, borderWidth: 0 }],
                },
                options: { maintainAspectRatio: false, cutout: "62%", plugins: { legend: { position: "right" } } },
            }));
        }
        if (this.deptRef.el) {
            this.charts.push(new Chart(this.deptRef.el, {
                type: "bar",
                data: {
                    labels: data.departments.map((r) => r.label),
                    datasets: [{ label: _t("Income"), data: data.departments.map((r) => r.value),
                                 backgroundColor: "#714b67", borderRadius: 6 }],
                },
                options: { maintainAspectRatio: false, indexAxis: "y", plugins: { legend: { display: false } } },
            }));
        }
    }

    open(model, name, domain = [], views = [[false, "list"], [false, "form"]], context = {}) {
        this.action.doAction({ type: "ir.actions.act_window", name, res_model: model, views, domain, context });
    }

    openPatients() { this.open("hms.patient", _t("Patients")); }
    openDoctors() { this.open("hms.doctor", _t("Doctors"), [["state", "=", "active"]], [[false, "kanban"], [false, "form"]]); }
    openOpd() { this.open("hms.appointment", _t("Appointments"), [], undefined, { search_default_today: 1 }); }
    openIpd() { this.open("hms.admission", _t("Admitted Patients"), [["state", "in", ["admitted", "billing"]]]); }
    openLab() { this.open("hms.lab.test", _t("Lab Orders"), [["state", "not in", ["delivered", "cancelled"]]]); }
    openDue() { this.open("hms.bill", _t("Due Bills"), [["state", "=", "confirmed"], ["amount_due", ">", 0]]); }
    openCollections() { this.open("account.payment", _t("Collections"), [["hms_patient_id", "!=", false]]); }
    openBeds(types) {
        this.open("hms.bed", _t("Beds"), [["ward_type", "in", types]], [[false, "kanban"], [false, "list"]]);
    }
    openAdmission(id) {
        this.action.doAction({ type: "ir.actions.act_window", res_model: "hms.admission", res_id: id,
                               views: [[false, "form"]] });
    }
    openPos() { this.action.doAction("general_hospital_v_03.action_hms_pharmacy_pos"); }
    newAppointment() {
        this.action.doAction({ type: "ir.actions.act_window", res_model: "hms.appointment", views: [[false, "form"]] });
    }
    newInvestigation() {
        this.action.doAction({ type: "ir.actions.act_window", res_model: "hms.bill", views: [[false, "form"]],
                               context: { default_bill_type: "investigation" } });
    }
    newAdmission() {
        this.action.doAction({ type: "ir.actions.act_window", res_model: "hms.admission", views: [[false, "form"]] });
    }
    newPatient() {
        this.action.doAction({ type: "ir.actions.act_window", res_model: "hms.patient", views: [[false, "form"]] });
    }
}

registry.category("actions").add("hms_dashboard", HmsDashboard);
