// Prediction History — Safe details modal showing all 16 input feature values
document.addEventListener("DOMContentLoaded", () => {
    const modal = document.getElementById("detail-modal");
    const bodyEl = document.getElementById("detail-modal-body");
    const titleEl = document.getElementById("detail-modal-title");
    if (!modal || !bodyEl) return;

    function closeModal() {
        modal.classList.add("hidden");
    }

    document.querySelectorAll("[data-close-modal]").forEach((btn) => {
        btn.addEventListener("click", closeModal);
    });
    modal.addEventListener("click", (e) => {
        if (e.target === modal) closeModal();
    });
    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") closeModal();
    });

    const ICONS = {
        check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/></svg>',
        clock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M12 8v4l2.5 2.5"/></svg>',
        alertCircle: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>',
        warningTriangle: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
    };

    function addBadgeItem(container, label, badgeClass, iconSvg, text) {
        const div = document.createElement("div");
        div.className = "detail-item";
        const lbl = document.createElement("span");
        lbl.className = "detail-label";
        lbl.textContent = label;
        const badge = document.createElement("span");
        badge.className = badgeClass;
        badge.innerHTML = `${iconSvg}<span></span>`;
        badge.querySelector("span").textContent = text;
        div.appendChild(lbl);
        div.appendChild(badge);
        container.appendChild(div);
    }

    function addItem(container, label, value) {
        const div = document.createElement("div");
        div.className = "detail-item";
        const lbl = document.createElement("span");
        lbl.className = "detail-label";
        lbl.textContent = label;
        const val = document.createElement("span");
        val.className = "detail-val";
        val.textContent = value === null || value === undefined || value === "" ? "—" : String(value);
        div.appendChild(lbl);
        div.appendChild(val);
        container.appendChild(div);
    }

    document.querySelectorAll("[data-view-prediction]").forEach((btn) => {
        btn.addEventListener("click", async () => {
            const predId = btn.getAttribute("data-view-prediction");
            titleEl.textContent = `Prediction #${predId} Details`;
            bodyEl.innerHTML = "<p class='muted'>Loading details...</p>";
            modal.classList.remove("hidden");

            try {
                const resp = await fetch(`/api/predictions/${predId}`);
                const data = await resp.json();
                if (!resp.ok || !data.ok) {
                    bodyEl.innerHTML = "";
                    const p = document.createElement("p");
                    p.className = "muted";
                    p.textContent = data.message || "Unable to load prediction details.";
                    bodyEl.appendChild(p);
                    return;
                }
                const r = data.record;
                bodyEl.innerHTML = "";

                const grid = document.createElement("div");
                grid.className = "detail-grid";

                const creatorSuffix = r.admin_id === null ? " (Deleted Admin)" : "";
                addItem(grid, "Created By", `${r.created_by_name} (@${r.created_by_username})${creatorSuffix}`);
                addItem(grid, "Date & Time (UTC)", r.created_at);
                const isDef = Number(r.predicted_class) === 1;
                addBadgeItem(
                    grid,
                    "Predicted Class",
                    `class-badge ${isDef ? "class-default" : "class-no-default"}`,
                    isDef ? ICONS.warningTriangle : ICONS.check,
                    r.predicted_label
                );
                addItem(grid, "Model Risk Score", `${(Number(r.model_score) * 100).toFixed(2)}% (uncalibrated)`);
                addItem(grid, "Threshold", Number(r.threshold).toFixed(2));
                const riskCls = r.risk_category === "High Risk" ? "risk-high"
                    : r.risk_category === "Elevated Risk" ? "risk-elevated"
                    : r.risk_category === "Moderate Risk" ? "risk-moderate" : "risk-low";
                const riskIcon = r.risk_category === "High Risk" ? ICONS.warningTriangle
                    : r.risk_category === "Elevated Risk" ? ICONS.alertCircle
                    : r.risk_category === "Moderate Risk" ? ICONS.clock : ICONS.check;
                addBadgeItem(grid, "Risk Category", `risk-badge ${riskCls}`, riskIcon, r.risk_category);

                const featureLabels = {
                    Income: "Income (NPR demo scale)",
                    LoanAmount: "LoanAmount (NPR stored)",
                };
                const features = [
                    "Age", "Income", "LoanAmount", "CreditScore",
                    "MonthsEmployed", "NumCreditLines", "InterestRate", "LoanTerm", "DTIRatio",
                    "Education", "EmploymentType", "MaritalStatus",
                    "HasMortgage", "HasDependents", "LoanPurpose", "HasCoSigner",
                ];
                features.forEach((f) => {
                    const label = featureLabels[f] || f;
                    const rawVal = r[f];
                    const displayVal = (f === "LoanAmount" || f === "Income") && Number.isFinite(Number(rawVal))
                        ? `NPR ${Number(rawVal).toLocaleString(undefined, { maximumFractionDigits: 2 })}`
                        : rawVal;
                    addItem(grid, label, displayVal);
                });
                bodyEl.appendChild(grid);
            } catch (_err) {
                bodyEl.innerHTML = "";
                const p = document.createElement("p");
                p.className = "muted";
                p.textContent = "Server error loading prediction details.";
                bodyEl.appendChild(p);
            }
        });
    });
});
