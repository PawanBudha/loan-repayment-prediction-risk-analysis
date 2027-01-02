// Prediction History — Safe details modal + individual delete & Clear All History
document.addEventListener("DOMContentLoaded", () => {
    const config = window.HISTORY_CONFIG || { csrfToken: "", total: 0, page: 1 };
    const modal = document.getElementById("detail-modal");
    const bodyEl = document.getElementById("detail-modal-body");
    const titleEl = document.getElementById("detail-modal-title");
    const alertEl = document.getElementById("history-alert");
    const totalCountEl = document.getElementById("history-total-count");
    const pageTotalEl = document.getElementById("history-page-total");
    const clearAllCountEl = document.getElementById("clear-all-count");
    const clearBtn = document.getElementById("clear-history-btn");

    const deleteOneModal = document.getElementById("delete-one-modal");
    const deleteOneLabel = document.getElementById("delete-one-label");
    const confirmDeleteOneBtn = document.getElementById("confirm-delete-one-btn");
    const clearAllModal = document.getElementById("clear-all-modal");
    const confirmClearAllBtn = document.getElementById("confirm-clear-all-btn");

    let pendingDeleteId = null;
    let currentTotal = Number(config.total || 0);

    function showAlert(message, type) {
        if (!alertEl) return;
        alertEl.className = `alert alert-${type} mb-2`;
        alertEl.textContent = message;
    }

    function notifyAnalyticsChanged() {
        try {
            localStorage.setItem("lr_predictions_updated_at", String(Date.now()));
        } catch (_e) {}
    }

    function updateTotals(nextTotal) {
        currentTotal = Math.max(0, Number(nextTotal || 0));
        const formatted = currentTotal.toLocaleString();
        if (totalCountEl) totalCountEl.textContent = formatted;
        if (pageTotalEl) pageTotalEl.textContent = formatted;
        if (clearAllCountEl) clearAllCountEl.textContent = formatted;
        if (clearBtn) clearBtn.disabled = currentTotal === 0;
    }

    function closeModal() {
        modal?.classList.add("hidden");
    }
    function closeDeleteOneModal() {
        pendingDeleteId = null;
        deleteOneModal?.classList.add("hidden");
    }
    function closeClearAllModal() {
        clearAllModal?.classList.add("hidden");
    }

    document.querySelectorAll("[data-close-modal]").forEach((btn) => {
        btn.addEventListener("click", closeModal);
    });
    modal?.addEventListener("click", (e) => {
        if (e.target === modal) closeModal();
    });
    document.querySelectorAll("[data-close-delete-one]").forEach((btn) => {
        btn.addEventListener("click", closeDeleteOneModal);
    });
    deleteOneModal?.addEventListener("click", (e) => {
        if (e.target === deleteOneModal) closeDeleteOneModal();
    });
    document.querySelectorAll("[data-close-clear-all]").forEach((btn) => {
        btn.addEventListener("click", closeClearAllModal);
    });
    clearAllModal?.addEventListener("click", (e) => {
        if (e.target === clearAllModal) closeClearAllModal();
    });
    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") {
            closeModal();
            closeDeleteOneModal();
            closeClearAllModal();
        }
    });

    if (!modal || !bodyEl) return;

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

    function showEmptyStateIfNoRows() {
        const tbody = document.querySelector(".data-table tbody");
        if (tbody && tbody.querySelectorAll("tr").length === 0) {
            if (Number(config.page || 1) > 1 && currentTotal > 0) {
                const params = new URLSearchParams(window.location.search);
                params.set("page", String(Math.max(1, Number(config.page) - 1)));
                window.location.search = params.toString();
                return;
            }
            const tableWrap = document.querySelector(".table-wrap");
            const pagination = document.getElementById("history-pagination");
            if (tableWrap) tableWrap.remove();
            if (pagination) pagination.remove();
            const card = document.querySelector(".page-header")?.parentElement?.querySelector("section.card");
            if (card && !document.getElementById("history-empty")) {
                const empty = document.createElement("div");
                empty.className = "empty-state";
                empty.id = "history-empty";
                const p = document.createElement("p");
                p.textContent = "No matching prediction records found. Try clearing filters or running a new prediction.";
                empty.appendChild(p);
                card.appendChild(empty);
            }
        }
    }

    // Individual Delete flow
    document.querySelectorAll("[data-delete-prediction]").forEach((btn) => {
        btn.addEventListener("click", () => {
            const predId = Number(btn.getAttribute("data-delete-prediction"));
            if (!Number.isInteger(predId) || predId <= 0) return;
            pendingDeleteId = predId;
            if (deleteOneLabel) deleteOneLabel.textContent = `Prediction #${predId}`;
            deleteOneModal?.classList.remove("hidden");
        });
    });

    confirmDeleteOneBtn?.addEventListener("click", async () => {
        if (!pendingDeleteId) return;
        const predId = pendingDeleteId;
        confirmDeleteOneBtn.disabled = true;
        try {
            const resp = await fetch(`/api/predictions/${predId}`, {
                method: "DELETE",
                headers: { "X-CSRF-Token": config.csrfToken || "" },
            });
            const data = await resp.json().catch(() => null);
            if (!resp.ok || !data || !data.ok) {
                closeDeleteOneModal();
                showAlert(data?.message || "Unable to delete prediction record.", "error");
                return;
            }
            const row = document.querySelector(`[data-delete-prediction="${predId}"]`)?.closest("tr");
            if (row) row.remove();
            updateTotals(currentTotal - 1);
            notifyAnalyticsChanged();
            closeDeleteOneModal();
            showEmptyStateIfNoRows();
            showAlert(data.message || `Prediction #${predId} deleted.`, "success");
        } catch (_err) {
            closeDeleteOneModal();
            showAlert("Unable to connect to the server while deleting the record.", "error");
        } finally {
            confirmDeleteOneBtn.disabled = false;
        }
    });

    // Clear All History flow
    clearBtn?.addEventListener("click", () => {
        if (currentTotal === 0) return;
        clearAllModal?.classList.remove("hidden");
    });

    confirmClearAllBtn?.addEventListener("click", async () => {
        confirmClearAllBtn.disabled = true;
        try {
            const resp = await fetch("/api/predictions/clear", {
                method: "DELETE",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRF-Token": config.csrfToken || "",
                },
                body: JSON.stringify({ confirm: true }),
            });
            const data = await resp.json().catch(() => null);
            if (!resp.ok || !data || !data.ok) {
                closeClearAllModal();
                showAlert(data?.message || "Unable to clear prediction history.", "error");
                return;
            }
            const tbody = document.querySelector(".data-table tbody");
            if (tbody) tbody.innerHTML = "";
            updateTotals(0);
            notifyAnalyticsChanged();
            closeClearAllModal();
            showEmptyStateIfNoRows();
            showAlert(data.message || "All prediction history deleted.", "success");
        } catch (_err) {
            closeClearAllModal();
            showAlert("Unable to connect to the server while clearing history.", "error");
        } finally {
            confirmClearAllBtn.disabled = false;
        }
    });
});
