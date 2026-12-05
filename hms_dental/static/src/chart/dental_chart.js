/** @odoo-module **/
import { Component, onWillStart, onWillUpdateProps, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

// FDI rows from the patient's right (viewer's left) to the patient's left.
const ROWS = {
    upperPermanent: [[18, 17, 16, 15, 14, 13, 12, 11], [21, 22, 23, 24, 25, 26, 27, 28]],
    upperPrimary: [[55, 54, 53, 52, 51], [61, 62, 63, 64, 65]],
    lowerPrimary: [[85, 84, 83, 82, 81], [71, 72, 73, 74, 75]],
    lowerPermanent: [[48, 47, 46, 45, 44, 43, 42, 41], [31, 32, 33, 34, 35, 36, 37, 38]],
};

// Tooth outlines (crown + roots), 40 wide x 46 high, crown at the top (upper teeth are flipped).
const TOOTH_PATHS = {
    incisor: "M13 2 Q20 0 27 2 L29 18 Q20 22 11 18 Z M15 20 L20 44 L25 20",
    canine: "M12 4 L20 0 L28 4 L29 18 Q20 22 11 18 Z M15 20 L20 45 L25 20",
    premolar: "M9 3 Q20 -1 31 3 L31 18 Q20 22 9 18 Z M13 20 L16 42 L20 24 L24 42 L27 20",
    molar: "M5 4 Q12 0 20 3 Q28 0 35 4 L35 18 Q20 23 5 18 Z M9 20 L11 42 L16 25 L20 38 L24 25 L29 42 L31 20",
};

const ZONES = {
    top: "0,0 40,0 28,12 12,12",
    bottom: "12,28 28,28 40,40 0,40",
    left: "0,0 12,12 12,28 0,40",
    right: "40,0 40,40 28,28 28,12",
    center: "12,12 28,12 28,28 12,28",
};

const STATE_LABELS = {
    planned: _t("Planned"),
    in_progress: _t("In Progress"),
    done: _t("Done"),
    cancelled: _t("Cancelled"),
};

export class DentalChart extends Component {
    static template = "hms_dental.DentalChart";
    static props = {
        caseId: { type: Number },
        readonly: { type: Boolean, optional: true },
        onChanged: { type: Function, optional: true },
        beforeAction: { type: Function, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.zones = ZONES;
        this.toothPaths = TOOTH_PATHS;
        this.stateLabels = STATE_LABELS;
        this.state = useState({
            data: null,
            loading: true,
            selected: {}, // tooth id -> surface string ("" = whole tooth)
            mode: "finding",
            conditionId: false,
            procedureId: false,
            procSearch: "",
            note: "",
            busy: false,
            numbering: "fdi",
        });
        onWillStart(() => this.load(this.props.caseId));
        onWillUpdateProps((next) => {
            if (next.caseId !== this.props.caseId) {
                this.state.selected = {};
                return this.load(next.caseId);
            }
        });
    }

    async load(caseId) {
        this.state.loading = true;
        this.state.data = await this.orm.call("hms.dental.case", "get_chart_data", [[caseId]]);
        this.state.loading = false;
    }

    // ------------------------------------------------------------------
    // data helpers
    // ------------------------------------------------------------------
    get data() {
        return this.state.data;
    }

    get isReadonly() {
        return this.props.readonly || !this.data || this.data.case.readonly;
    }

    get rows() {
        const dentition = this.data.case.dentition;
        const teethByFdi = {};
        for (const t of this.data.teeth) {
            teethByFdi[t.fdi] = t;
        }
        const pick = (row) => row.map((side) => side.map((n) => teethByFdi[String(n)]).filter(Boolean));
        const rows = [];
        if (dentition !== "primary") {
            rows.push({ key: "up", jaw: "upper", sides: pick(ROWS.upperPermanent), label: _t("Upper") });
        }
        if (dentition !== "permanent") {
            rows.push({ key: "upp", jaw: "upper", sides: pick(ROWS.upperPrimary), primary: true, label: _t("Upper (milk)") });
            rows.push({ key: "lop", jaw: "lower", sides: pick(ROWS.lowerPrimary), primary: true, label: _t("Lower (milk)") });
        }
        if (dentition !== "primary") {
            rows.push({ key: "lo", jaw: "lower", sides: pick(ROWS.lowerPermanent), label: _t("Lower") });
        }
        return rows;
    }

    toothNumber(tooth) {
        return this.state.numbering === "universal" && tooth.universal ? tooth.universal : tooth.fdi;
    }

    findingsOf(tooth) {
        return this.data.findings.filter((f) => f.tooth_id === tooth.id);
    }

    treatmentsOf(tooth) {
        return this.data.treatments.filter((t) => t.tooth_id === tooth.id);
    }

    /** surface code shown in a zone of the 5-surface diagram */
    zoneSurface(tooth, zone) {
        const upper = tooth.jaw === "upper";
        const patientRight = ["1", "4", "5", "8"].includes(tooth.quadrant);
        switch (zone) {
            case "center":
                return "O";
            case "top":
                return upper ? "B" : "L";
            case "bottom":
                return upper ? "L" : "B";
            case "left":
                return patientRight ? "D" : "M";
            case "right":
                return patientRight ? "M" : "D";
        }
        return "";
    }

    wholeStyle(tooth) {
        // newest "whole tooth" finding decides the tooth look
        const f = this.findingsOf(tooth).find((x) => x.style !== "fill");
        return f || null;
    }

    zoneFill(tooth, zone) {
        const code = this.zoneSurface(tooth, zone);
        const whole = this.wholeStyle(tooth);
        if (whole && whole.style === "whole") {
            return whole.color;
        }
        const f = this.findingsOf(tooth).find((x) => x.style === "fill" && (x.surfaces || "").includes(code));
        return f ? f.color : "#ffffff";
    }

    zoneTitle(tooth, zone) {
        const code = this.zoneSurface(tooth, zone);
        const names = this.findingsOf(tooth)
            .filter((x) => x.style === "fill" && (x.surfaces || "").includes(code))
            .map((x) => x.name);
        return `${tooth.fdi} ${code}${names.length ? " - " + names.join(", ") : ""}`;
    }

    isZoneSelected(tooth, zone) {
        const sel = this.state.selected[tooth.id];
        return sel !== undefined && sel.includes(this.zoneSurface(tooth, zone));
    }

    toothTitle(tooth) {
        const parts = [`${tooth.fdi} (${tooth.universal}) ${tooth.name}`];
        for (const f of this.findingsOf(tooth)) {
            parts.push(`• ${f.name}${f.surfaces ? " " + f.surfaces : ""}${f.note ? " - " + f.note : ""}`);
        }
        for (const t of this.treatmentsOf(tooth)) {
            parts.push(`▸ ${t.name}${t.surfaces ? " " + t.surfaces : ""} (${STATE_LABELS[t.state]})`);
        }
        return parts.join("\n");
    }

    toothClass(tooth) {
        const whole = this.wholeStyle(tooth);
        return {
            o_dc_tooth: true,
            o_dc_selected: this.state.selected[tooth.id] !== undefined,
            o_dc_cross: whole && whole.style === "cross",
            o_dc_ring: whole && whole.style === "ring",
            o_dc_lower: tooth.jaw === "lower",
            o_dc_has_problem: this.findingsOf(tooth).some((f) => f.pathology),
        };
    }

    ringColor(tooth) {
        const whole = this.wholeStyle(tooth);
        return whole && whole.style === "ring" ? whole.color : "transparent";
    }

    toothFill(tooth) {
        const whole = this.wholeStyle(tooth);
        if (whole && whole.style === "whole") {
            return whole.color;
        }
        return this.findingsOf(tooth).some((f) => f.pathology) ? "#fff1f0" : "#fbfbf8";
    }

    // ------------------------------------------------------------------
    // selection
    // ------------------------------------------------------------------
    toggleTooth(tooth) {
        if (this.isReadonly) {
            return;
        }
        const selected = { ...this.state.selected };
        if (selected[tooth.id] !== undefined) {
            delete selected[tooth.id];
        } else {
            selected[tooth.id] = "";
        }
        this.state.selected = selected;
    }

    toggleZone(tooth, zone) {
        if (this.isReadonly) {
            return;
        }
        const code = this.zoneSurface(tooth, zone);
        const selected = { ...this.state.selected };
        const current = selected[tooth.id] || "";
        selected[tooth.id] = current.includes(code) ? current.replace(code, "") : current + code;
        this.state.selected = selected;
    }

    selectJaw(jaw) {
        if (this.isReadonly) {
            return;
        }
        const selected = {};
        for (const row of this.rows) {
            if (jaw === "all" || row.jaw === jaw) {
                for (const side of row.sides) {
                    for (const t of side) {
                        selected[t.id] = "";
                    }
                }
            }
        }
        this.state.selected = selected;
    }

    clearSelection() {
        this.state.selected = {};
    }

    get selectedTeeth() {
        const byId = {};
        for (const t of this.data.teeth) {
            byId[t.id] = t;
        }
        return Object.keys(this.state.selected)
            .map((id) => ({ tooth: byId[id], surfaces: this.state.selected[id] }))
            .filter((x) => x.tooth)
            .sort((a, b) => Number(a.tooth.fdi) - Number(b.tooth.fdi));
    }

    get selectionLabel() {
        const items = this.selectedTeeth.map((x) => `${this.toothNumber(x.tooth)}${x.surfaces ? " (" + x.surfaces + ")" : ""}`);
        return items.length ? items.join(", ") : _t("none - click teeth or surfaces on the chart");
    }

    // ------------------------------------------------------------------
    // finding / procedure pickers
    // ------------------------------------------------------------------
    setMode(mode) {
        this.state.mode = mode;
    }

    get filteredProcedures() {
        const q = (this.state.procSearch || "").toLowerCase();
        return this.data.procedures.filter(
            (p) => !q || p.name.toLowerCase().includes(q) || (p.code || "").toLowerCase().includes(q)
        );
    }

    get chosenProcedure() {
        return this.data.procedures.find((p) => p.id === this.state.procedureId);
    }

    get canApply() {
        if (this.isReadonly || this.state.busy) {
            return false;
        }
        if (this.state.mode === "finding") {
            return Boolean(this.state.conditionId && this.selectedTeeth.length);
        }
        const proc = this.chosenProcedure;
        return Boolean(proc && (proc.scope === "mouth" || this.selectedTeeth.length));
    }

    formatAmount(value) {
        const cur = this.data.currency;
        const amount = (value || 0).toLocaleString(undefined, {
            minimumFractionDigits: cur.digits,
            maximumFractionDigits: cur.digits,
        });
        return cur.position === "before" ? `${cur.symbol} ${amount}` : `${amount} ${cur.symbol}`;
    }

    get planTotal() {
        return this.data.treatments.reduce((sum, t) => sum + (t.price || 0), 0);
    }

    get mouthTreatments() {
        return this.data.treatments.filter((t) => !t.tooth_id);
    }

    toothLabel(toothId) {
        const t = this.data.teeth.find((x) => x.id === toothId);
        return t ? this.toothNumber(t) : "";
    }

    get sortedTreatments() {
        const order = { in_progress: 0, planned: 1, done: 2 };
        return [...this.data.treatments].sort((a, b) => (order[a.state] ?? 9) - (order[b.state] ?? 9) || a.id - b.id);
    }

    get sortedFindings() {
        return [...this.data.findings].sort((a, b) => Number(this.toothLabel(a.tooth_id)) - Number(this.toothLabel(b.tooth_id)));
    }

    // ------------------------------------------------------------------
    // server actions
    // ------------------------------------------------------------------
    async run(method, args) {
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        try {
            if (this.props.beforeAction) {
                await this.props.beforeAction();
            }
            const data = await this.orm.call("hms.dental.case", method, [[this.props.caseId], ...args]);
            this.state.data = data;
            if (this.props.onChanged) {
                await this.props.onChanged();
            }
            return true;
        } finally {
            this.state.busy = false;
        }
    }

    async apply() {
        if (!this.canApply) {
            return;
        }
        const teeth = this.selectedTeeth.map((x) => x.tooth.id);
        const surfaces = {};
        for (const x of this.selectedTeeth) {
            surfaces[x.tooth.id] = x.surfaces;
        }
        let ok;
        if (this.state.mode === "finding") {
            ok = await this.run("chart_add_findings", [teeth, this.state.conditionId, surfaces, this.state.note || false]);
        } else {
            ok = await this.run("chart_add_treatments", [teeth, this.state.procedureId, surfaces, this.state.note || false]);
        }
        if (ok) {
            this.notification.add(
                this.state.mode === "finding" ? _t("Finding added to the chart.") : _t("Treatment added to the plan."),
                { type: "success" }
            );
            this.state.selected = {};
            this.state.note = "";
        }
    }

    removeFinding(finding) {
        return this.run("chart_remove_finding", [finding.id]);
    }

    treatmentAction(treatment, action) {
        return this.run("chart_treatment_action", [treatment.id, action]);
    }
}

/** Field widget for the case form: <field name="chart_data" widget="hms_dental_chart"/> */
export class DentalChartField extends Component {
    static template = "hms_dental.DentalChartField";
    static components = { DentalChart };
    static props = { ...standardFieldProps };

    get caseId() {
        return this.props.record.resId;
    }

    async beforeAction() {
        // keep unsaved edits of the form (they would be lost by the reload)
        if (this.props.record.isDirty) {
            await this.props.record.save();
        }
    }

    async onChanged() {
        await this.props.record.load();
    }
}

registry.category("fields").add("hms_dental_chart", {
    component: DentalChartField,
    supportedTypes: ["json"],
});
