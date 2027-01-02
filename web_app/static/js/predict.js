// Predict Loan Risk Page — Client validation, CSRF-protected AJAX, live result UI
document.addEventListener("DOMContentLoaded", () => {
    const form = document.getElementById("prediction-form");
    if (!form) return;

    const config = window.PREDICT_CONFIG || { numericalRules: {}, categoricalValues: {}, csrfToken: "" };
    const submitBtn = document.getElementById("submit-btn");
    const submitText = document.getElementById("submit-text");
    const submitSpinner = document.getElementById("submit-spinner");
    const globalAlert = document.getElementById("global-alert");

    const placeholderEl = document.getElementById("result-placeholder");
    const loadingEl = document.getElementById("result-loading");
    const contentEl = document.getElementById("result-content");

    const bannerEl = document.getElementById("result-banner");
    const classIconEl = document.getElementById("result-class-icon");
    const labelEl = document.getElementById("result-label");
    const riskLevelEl = document.getElementById("result-risk-level");
    const predIdEl = document.getElementById("result-pred-id");

    const ICONS = {
        check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/></svg>',
        clock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M12 8v4l2.5 2.5"/></svg>',
        alertCircle: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>',
        warningTriangle: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
    };

    function getRiskBadgeMeta(level) {
        if (level === "High Risk") return { cls: "risk-high", icon: ICONS.warningTriangle };
        if (level === "Elevated Risk") return { cls: "risk-elevated", icon: ICONS.alertCircle };
        if (level === "Moderate Risk") return { cls: "risk-moderate", icon: ICONS.clock };
        return { cls: "risk-low", icon: ICONS.check };
    }
    const scorePctEl = document.getElementById("result-score-pct");
    const meterFillEl = document.getElementById("score-meter-fill");
    const meterAriaEl = document.getElementById("score-meter-aria");
    const calibrationEl = document.getElementById("calibration-note");
    const riskSummaryEl = document.getElementById("risk-summary");
    const riskGuidanceEl = document.getElementById("risk-guidance");
    const disclaimerEl = document.getElementById("result-disclaimer");

    const SAMPLES = {
        lowRisk: {
            Age: 52, Income: 118000, LoanAmount: 1288135.59, CreditScore: 760,
            MonthsEmployed: 96, NumCreditLines: 2, InterestRate: 6.5, LoanTerm: "36",
            DTIRatio: 0.28, Education: "Master's", EmploymentType: "Full-time",
            MaritalStatus: "Married", HasMortgage: "Yes", HasDependents: "Yes",
            LoanPurpose: "Home", HasCoSigner: "Yes",
        },
        highRisk: {
            Age: 21, Income: 24000, LoanAmount: 4271186.44, CreditScore: 380,
            MonthsEmployed: 4, NumCreditLines: 4, InterestRate: 23.2, LoanTerm: "60",
            DTIRatio: 0.84, Education: "High School", EmploymentType: "Unemployed",
            MaritalStatus: "Single", HasMortgage: "No", HasDependents: "No",
            LoanPurpose: "Business", HasCoSigner: "No",
        },
    };

    function clearErrors() {
        globalAlert.textContent = "";
        globalAlert.classList.add("hidden");
        form.querySelectorAll(".field").forEach((f) => f.classList.remove("has-error"));
        form.querySelectorAll(".error-text").forEach((e) => (e.textContent = ""));
    }

    function showFieldErrors(errors) {
        let firstInvalid = null;
        Object.entries(errors).forEach(([fieldName, msg]) => {
            if (fieldName === "_form") {
                globalAlert.textContent = msg;
                globalAlert.classList.remove("hidden");
                return;
            }
            const errEl = form.querySelector(`[data-error-for="${fieldName}"]`);
            const inputEl = document.getElementById(fieldName);
            if (errEl) errEl.textContent = msg;
            if (inputEl) {
                inputEl.closest(".field")?.classList.add("has-error");
                if (!firstInvalid) firstInvalid = inputEl;
            }
        });
        if (firstInvalid) firstInvalid.focus();
    }

    function setLoading(isLoading) {
        submitBtn.disabled = isLoading;
        submitSpinner.classList.toggle("hidden", !isLoading);
        submitText.textContent = isLoading ? "Predicting..." : "Predict & Save Result";
        if (isLoading) {
            placeholderEl.classList.add("hidden");
            contentEl.classList.add("hidden");
            loadingEl.classList.remove("hidden");
        } else {
            loadingEl.classList.add("hidden");
        }
    }

    function fillSample(sample) {
        clearErrors();
        Object.entries(sample).forEach(([key, value]) => {
            const el = document.getElementById(key);
            if (el) el.value = value;
        });
    }

    document.getElementById("fill-low-risk")?.addEventListener("click", () => fillSample(SAMPLES.lowRisk));
    document.getElementById("fill-high-risk")?.addEventListener("click", () => fillSample(SAMPLES.highRisk));
    document.getElementById("reset-form-btn")?.addEventListener("click", () => {
        form.reset();
        clearErrors();
        contentEl.classList.add("hidden");
        loadingEl.classList.add("hidden");
        placeholderEl.classList.remove("hidden");
    });

    function formatBound(val) {
        const n = Number(val);
        return Number.isInteger(n) ? n.toLocaleString() : n.toLocaleString(undefined, { maximumFractionDigits: 2 });
    }

    function validateNumericField(key, rule, raw) {
        if (raw === "" || raw === null || raw === undefined) {
            return `${rule.label} is required.`;
        }
        const text = String(raw).trim();
        if (text === "" || /^(nan|inf|\+inf|-inf|infinity|\+infinity|-infinity|true|false)$/i.test(text)) {
            return `${rule.label} must be a finite number.`;
        }
        const val = Number(text);
        if (!Number.isFinite(val)) {
            return `${rule.label} must be a valid number.`;
        }
        if (rule.must_be_positive && val <= 0) {
            return `${rule.label} must be greater than zero.`;
        }
        if (rule.must_be_non_negative && val < 0) {
            return `${rule.label} cannot be negative.`;
        }
        if (rule.type === "int" && !Number.isInteger(val)) {
            return `${rule.label} must be a whole number.`;
        }
        if (Array.isArray(rule.allowed_values) && !rule.allowed_values.includes(val)) {
            return `${rule.label} must be one of: ${rule.allowed_values.join(", ")}.`;
        }
        if (val < rule.min || val > rule.max) {
            return `${rule.label} must be between ${formatBound(rule.min)} and ${formatBound(rule.max)}.`;
        }
        return null;
    }

    function validateClient(payload) {
        const errors = {};
        Object.entries(config.numericalRules || {}).forEach(([key, rule]) => {
            const err = validateNumericField(key, rule, payload[key]);
            if (err) errors[key] = err;
        });
        Object.entries(config.categoricalValues || {}).forEach(([key, allowed]) => {
            const raw = payload[key];
            if (!raw || typeof raw !== "string" || !allowed.includes(raw.trim())) {
                errors[key] = `Please select a valid value for ${key}.`;
            }
        });
        return errors;
    }

    function renderResult(data) {
        const pred = data.prediction;
        const risk = data.risk;

        bannerEl.classList.remove("status-safe", "status-danger");
        bannerEl.classList.add(pred.class_value === 1 ? "status-danger" : "status-safe");

        if (classIconEl) {
            classIconEl.innerHTML = pred.class_value === 1 ? ICONS.warningTriangle : ICONS.check;
        }
        labelEl.textContent = pred.label;

        const riskMeta = getRiskBadgeMeta(risk.level);
        riskLevelEl.className = `risk-badge ${riskMeta.cls}`;
        riskLevelEl.innerHTML = `${riskMeta.icon}<span></span>`;
        riskLevelEl.querySelector("span").textContent = risk.level;
        if (predIdEl) predIdEl.textContent = `Saved as Prediction #${data.prediction_id}`;
        scorePctEl.textContent = `${pred.score_percent.toFixed(2)}%`;

        meterFillEl.style.width = `${Math.min(Math.max(pred.score_percent, 0), 100)}%`;
        meterFillEl.classList.remove("tone-moderate", "tone-elevated", "tone-high");
        if (risk.tone === "moderate") meterFillEl.classList.add("tone-moderate");
        if (risk.tone === "elevated") meterFillEl.classList.add("tone-elevated");
        if (risk.tone === "high") meterFillEl.classList.add("tone-high");
        meterAriaEl.setAttribute("aria-valuenow", pred.score_percent.toFixed(1));

        calibrationEl.textContent = data.calibration_note;
        riskSummaryEl.textContent = risk.summary;
        riskGuidanceEl.textContent = risk.guidance;
        disclaimerEl.textContent = data.disclaimer;

        placeholderEl.classList.add("hidden");
        contentEl.classList.remove("hidden");

        if (window.innerWidth <= 1120) {
            contentEl.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
    }

    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        clearErrors();

        const formData = new FormData(form);
        const payload = {};
        for (const [k, v] of formData.entries()) {
            payload[k] = typeof v === "string" ? v.trim() : v;
        }

        const errors = validateClient(payload);
        if (Object.keys(errors).length > 0) {
            showFieldErrors(errors);
            globalAlert.textContent = "Please check the highlighted input fields and try again.";
            globalAlert.classList.remove("hidden");
            return;
        }

        setLoading(true);
        try {
            const resp = await fetch("/predict", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRF-Token": config.csrfToken || "",
                },
                body: JSON.stringify(payload),
            });
            const result = await resp.json().catch(() => null);
            if (!resp.ok || !result || !result.ok) {
                globalAlert.textContent = result?.message || "Prediction failed. Please try again.";
                globalAlert.classList.remove("hidden");
                if (result?.errors) showFieldErrors(result.errors);
                placeholderEl.classList.remove("hidden");
                return;
            }
            renderResult(result);
        } catch (_err) {
            globalAlert.textContent = "Unable to connect to the server. Please try again.";
            globalAlert.classList.remove("hidden");
            placeholderEl.classList.remove("hidden");
        } finally {
            setLoading(false);
        }
    });
});
