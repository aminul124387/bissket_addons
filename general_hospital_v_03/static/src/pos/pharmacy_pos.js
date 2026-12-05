/** @odoo-module **/
import { Component, onWillStart, useRef, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";

export class HmsPharmacyPos extends Component {
    static template = "general_hospital_v_03.HmsPharmacyPos";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.searchRef = useRef("search");
        this.state = useState({
            tab: "sale",
            query: "",
            products: [],
            cart: [],
            patientQuery: "",
            patients: [],
            patient: null,
            prescriptions: [],
            prescriptionId: false,
            mode: "sale",
            discount: 0,
            discountReason: "",
            method: "cash",
            tendered: 0,
            reference: "",
            busy: false,
            lastResult: null,
            admissionMedicines: [],
            recentSales: [],
            salesQuery: "",
            summary: null,
        });
        this.methods = [
            { key: "cash", label: _t("Cash"), icon: "fa-money" },
            { key: "card", label: _t("Card"), icon: "fa-credit-card" },
            { key: "mfs", label: _t("MFS"), icon: "fa-mobile" },
        ];
        onWillStart(async () => {
            await this.searchProducts();
            await this.loadSummary();
        });
    }

    // ---------------------------------------------------------------- helpers
    money(v) {
        return (v || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    }
    get subtotal() {
        return this.state.cart.reduce((s, l) => s + l.qty * l.price, 0);
    }
    get hasDiscount() {
        return (parseFloat(this.state.discount) || 0) > 0;
    }
    get discountAmount() {
        return (this.subtotal * (parseFloat(this.state.discount) || 0)) / 100;
    }
    get total() {
        return Math.max(this.subtotal - this.discountAmount, 0);
    }
    get change() {
        return Math.max((parseFloat(this.state.tendered) || 0) - this.total, 0);
    }

    // ---------------------------------------------------------------- products
    async searchProducts() {
        this.state.products = await this.orm.call("hms.pharmacy.pos", "search_products", [this.state.query]);
    }
    async onSearchKey(ev) {
        this.state.query = ev.target.value;
        if (ev.key === "Enter") {
            await this.searchProducts();
            // barcode scanners send Enter: add the exact match directly
            const exact = this.state.products.find((p) => p.barcode && p.barcode === this.state.query);
            if (exact) {
                this.addProduct(exact);
                this.state.query = "";
                ev.target.value = "";
            }
        } else {
            clearTimeout(this._searchTimer);
            this._searchTimer = setTimeout(() => this.searchProducts(), 250);
        }
    }
    addProduct(product, qty = 1) {
        const line = this.state.cart.find((l) => l.product_id === product.id);
        if (line) {
            line.qty += qty;
        } else {
            this.state.cart.push({ product_id: product.id, name: product.name, price: product.price, qty,
                                   stock: product.qty_available, dosage: product.dosage || "" });
        }
    }
    changeQty(line, delta) {
        line.qty = Math.max(line.qty + delta, 0);
        if (!line.qty) {
            this.removeLine(line);
        }
    }
    setQty(line, ev) {
        line.qty = Math.max(parseFloat(ev.target.value) || 0, 0);
    }
    removeLine(line) {
        this.state.cart.splice(this.state.cart.indexOf(line), 1);
    }
    clearCart() {
        Object.assign(this.state, { cart: [], discount: 0, discountReason: "", tendered: 0, reference: "",
                                    prescriptionId: false });
    }

    // ---------------------------------------------------------------- patient & prescription
    async onPatientKey(ev) {
        this.state.patientQuery = ev.target.value;
        if (this.state.patientQuery.length < 2) {
            this.state.patients = [];
            return;
        }
        if (/^RX\//i.test(this.state.patientQuery) && ev.key === "Enter") {
            try {
                const res = await this.orm.call("hms.pharmacy.pos", "find_prescription", [this.state.patientQuery]);
                this.selectPatient(res.patient, res.prescriptions);
            } catch (e) {
                this.notification.add(e.data?.message || _t("Prescription not found"), { type: "danger" });
            }
            return;
        }
        this.state.patients = await this.orm.call("hms.pharmacy.pos", "search_patients", [this.state.patientQuery]);
    }
    async selectPatient(patient, prescriptions = null) {
        this.state.patient = patient;
        this.state.patients = [];
        this.state.patientQuery = "";
        this.state.mode = "sale";
        this.state.prescriptions = prescriptions ||
            await this.orm.call("hms.pharmacy.pos", "get_prescriptions", [patient.id]);
    }
    clearPatient() {
        Object.assign(this.state, { patient: null, prescriptions: [], prescriptionId: false, mode: "sale",
                                    admissionMedicines: [] });
    }
    loadPrescription(presc) {
        this.state.prescriptionId = presc.id;
        for (const line of presc.lines) {
            this.addProduct(line, line.qty || 1);
        }
        this.notification.add(_t("Prescription %s loaded", presc.name), { type: "info" });
    }

    // ---------------------------------------------------------------- checkout
    async checkout() {
        if (!this.state.cart.length) {
            this.notification.add(_t("Cart is empty."), { type: "warning" });
            return;
        }
        if (this.state.mode === "admission" && !this.state.patient?.admission) {
            this.notification.add(_t("Patient is not admitted."), { type: "danger" });
            return;
        }
        if (this.state.method !== "cash" && this.state.mode === "sale" && !this.state.reference) {
            this.notification.add(_t("Enter card last 4 digits or MFS transaction ID."), { type: "warning" });
            return;
        }
        this.state.busy = true;
        try {
            const paid = this.state.method === "cash"
                ? Math.min(parseFloat(this.state.tendered) || this.total, this.total) : this.total;
            const res = await this.orm.call("hms.pharmacy.pos", "checkout", [{
                patient_id: this.state.patient?.id || false,
                prescription_id: this.state.prescriptionId,
                mode: this.state.mode,
                discount_percent: parseFloat(this.state.discount) || 0,
                discount_reason: this.state.discountReason,
                lines: this.state.cart.map((l) => ({ product_id: l.product_id, qty: l.qty, price: l.price })),
                payments: this.state.mode === "sale" ? [{ method: this.state.method, amount: paid, reference: this.state.reference }] : [],
            }]);
            this.state.lastResult = res;
            if (res.type === "approval") {
                this.notification.add(_t("Discount sent for manager approval (%s).", res.bill), { type: "warning" });
            } else if (res.type === "admission") {
                this.notification.add(_t("Charged to admission %s", res.admission), { type: "success" });
            } else {
                this.notification.add(_t("Sale %s completed", res.bill), { type: "success" });
            }
            this.clearCart();
            await this.searchProducts();
            await this.loadSummary();
        } catch (e) {
            this.notification.add(e.data?.message || e.message || _t("Checkout failed"), { type: "danger", sticky: true });
        } finally {
            this.state.busy = false;
        }
    }
    printLast() {
        if (this.state.lastResult?.bill_id) {
            this.action.doAction({
                type: "ir.actions.report", report_type: "qweb-pdf",
                report_name: "general_hospital_v_03.report_hms_bill",
                context: { active_ids: [this.state.lastResult.bill_id], active_model: "hms.bill" },
            });
        }
    }

    // ---------------------------------------------------------------- returns
    async openReturns() {
        this.state.tab = "returns";
        await this.loadRecentSales();
        if (this.state.patient?.admission) {
            this.state.admissionMedicines = await this.orm.call(
                "hms.pharmacy.pos", "get_admission_medicines", [this.state.patient.id]);
        }
    }
    async loadRecentSales() {
        this.state.recentSales = await this.orm.call("hms.pharmacy.pos", "get_recent_sales", [this.state.salesQuery]);
    }
    async onSalesKey(ev) {
        this.state.salesQuery = ev.target.value;
        if (ev.key === "Enter") {
            await this.loadRecentSales();
        }
    }
    async returnAdmissionMedicine(charge) {
        const qty = parseFloat(window.prompt(_t("Return quantity for %s (issued %s):", charge.name, charge.qty), charge.qty));
        if (!qty) {
            return;
        }
        try {
            await this.orm.call("hms.pharmacy.pos", "return_admission_medicine", [charge.id, qty, _t("Returned at pharmacy")]);
            this.notification.add(_t("Returned and removed from admission bill."), { type: "success" });
            await this.openReturns();
        } catch (e) {
            this.notification.add(e.data?.message || _t("Return failed"), { type: "danger" });
        }
    }
    async returnSaleLine(sale, line) {
        if (!window.confirm(_t("Return %s from %s and refund the patient?", line.name, sale.name))) {
            return;
        }
        try {
            await this.orm.call("hms.pharmacy.pos", "return_sale_lines", [sale.id, [line.id], this.state.method]);
            this.notification.add(_t("Item returned and refunded."), { type: "success" });
            await this.loadRecentSales();
            await this.loadSummary();
        } catch (e) {
            this.notification.add(e.data?.message || _t("Return failed"), { type: "danger" });
        }
    }

    async loadSummary() {
        this.state.summary = await this.orm.call("hms.pharmacy.pos", "get_session_summary", []);
    }

    close() {
        this.action.doAction("general_hospital_v_03.action_hms_dashboard", { clearBreadcrumbs: true });
    }
}

registry.category("actions").add("hms_pharmacy_pos", HmsPharmacyPos);
