// System Prediction Analytics — 6 KPI cards + 7 Chart.js charts
// All colors are read dynamically from CSS custom properties (zero hardcoded colors).
document.addEventListener("DOMContentLoaded", () => {
    const root = document.getElementById("analytics-root");
    if (!root) return;

    let currentRange = "all";
    let currentAdminId = "";
    let lastData = null;
    let fetchSeq = 0;
    const chartInstances = {};

    const rangeButtons = document.querySelectorAll("[data-range]");
    const adminSelect = document.getElementById("analytics-admin-filter");
    const offlineBanner = document.getElementById("chartjs-warning");

    function cssVar(name) {
        return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    }

    function getThemeColors() {
        return {
            fg: cssVar("--chart-fg"),
            muted: cssVar("--chart-muted"),
            grid: cssVar("--chart-grid"),
            border: cssVar("--chart-border"),
            stroke: cssVar("--chart-stroke"),
            lineFill: cssVar("--chart-line-fill"),
            tierLow: cssVar("--chart-tier-low"),
            tierMod: cssVar("--chart-tier-mod"),
            tierElev: cssVar("--chart-tier-elev"),
            tierHigh: cssVar("--chart-tier-high"),
            noDefault: cssVar("--chart-class-no-default"),
            defaultCls: cssVar("--chart-class-default"),
            tooltipBg: cssVar("--chart-tooltip-bg"),
            tooltipFg: cssVar("--chart-tooltip-fg"),
        };
    }

    // Inline Chart.js value label plugin (no external CDN needed)
    function createValueLabelsPlugin(colors) {
        return {
            id: "lrsValueLabels",
            afterDatasetsDraw(chart) {
                const { ctx, data } = chart;
                const type = chart.config.type;
                if (type === "doughnut" || type === "pie") {
                    const dataset = data.datasets[0];
                    const total = dataset.data.reduce((a, b) => a + Number(b || 0), 0);
                    if (!total) return;
                    const meta = chart.getDatasetMeta(0);
                    ctx.save();
                    ctx.font = "700 11px Inter, -apple-system, sans-serif";
                    ctx.textAlign = "center";
                    ctx.textBaseline = "middle";
                    meta.data.forEach((arc, i) => {
                        const val = Number(dataset.data[i] || 0);
                        const pct = (val / total) * 100;
                        if (pct < 6) return;
                        const pos = arc.tooltipPosition();
                        const isDarkSlice = i === dataset.data.length - 1 || (type === "pie" && i >= 2);
                        ctx.fillStyle = isDarkSlice ? colors.tooltipFg : colors.fg;
                        ctx.fillText(`${Math.round(pct)}%`, pos.x, pos.y);
                    });
                    ctx.restore();
                    return;
                }

                // Skip dense labels if too many ticks
                const numLabels = (data.labels || []).length;
                if (numLabels > 16) return;

                ctx.save();
                ctx.font = "600 10px Inter, -apple-system, sans-serif";
                ctx.fillStyle = colors.fg;
                ctx.textAlign = "center";
                ctx.textBaseline = "bottom";

                data.datasets.forEach((dataset, dsIdx) => {
                    const meta = chart.getDatasetMeta(dsIdx);
                    if (meta.hidden) return;
                    const isStacked = chart.options.scales?.x?.stacked;
                    meta.data.forEach((el, idx) => {
                        const val = Number(dataset.data[idx] || 0);
                        if (val <= 0) return;
                        if (isStacked && dsIdx < data.datasets.length - 1) return;
                        const labelVal = isStacked
                            ? data.datasets.reduce((sum, d) => sum + Number(d.data[idx] || 0), 0)
                            : val;
                        const pos = el.tooltipPosition();
                        const y = isStacked ? el.y - 4 : pos.y - (type === "line" ? 7 : 4);
                        ctx.fillText(String(labelVal), el.x, y);
                    });
                });
                ctx.restore();
            },
        };
    }

    function destroyCharts() {
        Object.keys(chartInstances).forEach((k) => {
            chartInstances[k]?.destroy();
            delete chartInstances[k];
        });
    }

    function updateCards(summary) {
        document.getElementById("kpi-total").textContent = summary.total.toLocaleString();
        document.getElementById("kpi-defaults").textContent = summary.defaults.toLocaleString();
        document.getElementById("kpi-no-defaults").textContent = summary.no_defaults.toLocaleString();
        document.getElementById("kpi-default-pct").textContent = `${summary.default_pct.toFixed(2)}%`;
        document.getElementById("kpi-avg-score").textContent = `${summary.avg_score_pct.toFixed(2)}%`;
        document.getElementById("kpi-high-risk").textContent = summary.high_risk.toLocaleString();
    }

    function renderCharts(data) {
        if (typeof window.Chart === "undefined") {
            offlineBanner?.classList.remove("hidden");
            return;
        }
        offlineBanner?.classList.add("hidden");
        destroyCharts();

        const c = getThemeColors();
        const ch = data.charts;
        const valueLabelsPlugin = createValueLabelsPlugin(c);

        const basePlugins = {
            legend: {
                position: "bottom",
                labels: {
                    color: c.fg,
                    boxWidth: 14,
                    boxHeight: 14,
                    padding: 14,
                    font: { size: 12, weight: "600" },
                },
            },
            tooltip: {
                backgroundColor: c.tooltipBg,
                titleColor: c.tooltipFg,
                bodyColor: c.tooltipFg,
                borderColor: c.border,
                borderWidth: 1,
                padding: 10,
                cornerRadius: 6,
            },
        };

        const baseScales = {
            x: {
                ticks: { color: c.muted, font: { size: 11 } },
                grid: { display: false },
                border: { color: c.stroke },
            },
            y: {
                beginAtZero: true,
                grace: "15%",
                ticks: { color: c.muted, font: { size: 11 }, precision: 0 },
                grid: { color: c.grid },
                border: { display: false, dash: [4, 4] },
            },
        };

        // 1. Default vs No Default — Doughnut Chart (tint vs solid + crisp border)
        chartInstances.classDoughnut = new Chart(document.getElementById("chart-class-doughnut"), {
            type: "doughnut",
            data: {
                labels: ch.class_distribution.labels,
                datasets: [{
                    data: ch.class_distribution.values,
                    backgroundColor: [c.noDefault, c.defaultCls],
                    borderColor: [c.stroke, c.border],
                    borderWidth: 2,
                    hoverOffset: 6,
                }],
            },
            plugins: [valueLabelsPlugin],
            options: { responsive: true, maintainAspectRatio: false, cutout: "58%", plugins: basePlugins },
        });

        // 2. Daily Prediction Trend — Line Chart (solid total line + dashed default trend)
        chartInstances.dailyLine = new Chart(document.getElementById("chart-daily-line"), {
            type: "line",
            data: {
                labels: ch.daily_trend.labels,
                datasets: [
                    {
                        label: "Total",
                        data: ch.daily_trend.totals,
                        borderColor: c.stroke,
                        backgroundColor: c.lineFill,
                        borderWidth: 2.5,
                        tension: 0.3,
                        fill: true,
                        pointRadius: 4,
                        pointBackgroundColor: c.border,
                        pointBorderColor: c.stroke,
                        pointBorderWidth: 2,
                    },
                    {
                        label: "Default",
                        data: ch.daily_trend.defaults,
                        borderColor: c.muted,
                        borderWidth: 2,
                        borderDash: [6, 4],
                        tension: 0.3,
                        fill: false,
                        pointRadius: 3.5,
                        pointStyle: "rectRot",
                        pointBackgroundColor: c.stroke,
                        pointBorderColor: c.stroke,
                    },
                ],
            },
            plugins: [valueLabelsPlugin],
            options: { responsive: true, maintainAspectRatio: false, plugins: basePlugins, scales: baseScales },
        });

        // 3. Risk Category Distribution — Bar Chart (4 distinct progressive tints + borders)
        chartInstances.riskBar = new Chart(document.getElementById("chart-risk-bar"), {
            type: "bar",
            data: {
                labels: ch.risk_distribution.labels,
                datasets: [{
                    label: "Predictions",
                    data: ch.risk_distribution.counts,
                    backgroundColor: [c.tierLow, c.tierMod, c.tierElev, c.tierHigh],
                    borderColor: [c.stroke, c.stroke, c.stroke, c.stroke],
                    borderWidth: [1, 1.5, 2, 2],
                    borderRadius: 4,
                }],
            },
            plugins: [valueLabelsPlugin],
            options: { responsive: true, maintainAspectRatio: false, plugins: { ...basePlugins, legend: { display: false } }, scales: baseScales },
        });

        // 4. Risk Score Distribution — Histogram
        chartInstances.scoreHist = new Chart(document.getElementById("chart-score-hist"), {
            type: "bar",
            data: {
                labels: ch.score_histogram.labels,
                datasets: [{
                    label: "Prediction Count",
                    data: ch.score_histogram.values,
                    backgroundColor: c.tierElev,
                    borderColor: c.stroke,
                    borderWidth: 1,
                    borderRadius: 4,
                }],
            },
            plugins: [valueLabelsPlugin],
            options: { responsive: true, maintainAspectRatio: false, plugins: { ...basePlugins, legend: { display: false } }, scales: baseScales },
        });

        // 5. Monthly Prediction Activity — Bar Chart
        chartInstances.monthlyBar = new Chart(document.getElementById("chart-monthly-bar"), {
            type: "bar",
            data: {
                labels: ch.monthly_activity.labels,
                datasets: [{
                    label: "Monthly Predictions",
                    data: ch.monthly_activity.values,
                    backgroundColor: c.tierHigh,
                    borderColor: c.stroke,
                    borderWidth: 1,
                    borderRadius: 4,
                }],
            },
            plugins: [valueLabelsPlugin],
            options: { responsive: true, maintainAspectRatio: false, plugins: { ...basePlugins, legend: { display: false } }, scales: baseScales },
        });

        // 6. Risk Category Percentage — Pie Chart (4 progressive tints + contrasting borders)
        chartInstances.riskPie = new Chart(document.getElementById("chart-risk-pie"), {
            type: "pie",
            data: {
                labels: ch.risk_distribution.labels.map((l, i) => `${l} (${ch.risk_distribution.percentages[i]}%)`),
                datasets: [{
                    data: ch.risk_distribution.counts,
                    backgroundColor: [c.tierLow, c.tierMod, c.tierElev, c.tierHigh],
                    borderColor: c.border,
                    borderWidth: 2,
                }],
            },
            plugins: [valueLabelsPlugin],
            options: { responsive: true, maintainAspectRatio: false, plugins: basePlugins },
        });

        // 7. Default vs No Default Trend — Stacked Bar Chart (outlined tint vs solid fill)
        chartInstances.stackedBar = new Chart(document.getElementById("chart-stacked-bar"), {
            type: "bar",
            data: {
                labels: ch.daily_trend.labels,
                datasets: [
                    {
                        label: "No Default",
                        data: ch.daily_trend.no_defaults,
                        backgroundColor: c.noDefault,
                        borderColor: c.stroke,
                        borderWidth: 1.5,
                        borderRadius: 3,
                    },
                    {
                        label: "Default",
                        data: ch.daily_trend.defaults,
                        backgroundColor: c.defaultCls,
                        borderColor: c.stroke,
                        borderWidth: 1.5,
                        borderRadius: 3,
                    },
                ],
            },
            plugins: [valueLabelsPlugin],
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: basePlugins,
                scales: {
                    x: { stacked: true, ticks: { color: c.muted, font: { size: 11 } }, grid: { display: false }, border: { color: c.stroke } },
                    y: { stacked: true, beginAtZero: true, grace: "15%", ticks: { color: c.muted, font: { size: 11 }, precision: 0 }, grid: { color: c.grid }, border: { display: false } },
                },
            },
        });
    }

    async function fetchAnalytics() {
        const seq = ++fetchSeq;
        const params = new URLSearchParams({ range: currentRange, _ts: String(Date.now()) });
        if (currentAdminId) params.set("admin_id", currentAdminId);
        try {
            const resp = await fetch(`/api/analytics?${params.toString()}`, {
                method: "GET",
                cache: "no-store",
                headers: { "Cache-Control": "no-cache" },
            });
            if (seq !== fetchSeq) return;
            const data = await resp.json();
            if (seq !== fetchSeq) return;
            if (!resp.ok || !data || !data.ok) return;
            lastData = data;
            updateCards(data.summary);

            const emptyEl = document.getElementById("analytics-empty");
            const chartsWrap = document.getElementById("charts-wrapper");
            if (data.summary.total === 0) {
                emptyEl?.classList.remove("hidden");
                chartsWrap?.classList.add("hidden");
                destroyCharts();
            } else {
                emptyEl?.classList.add("hidden");
                chartsWrap?.classList.remove("hidden");
                renderCharts(data);
            }
        } catch (_err) {
            console.error("Failed to fetch analytics.");
        }
    }

    rangeButtons.forEach((btn) => {
        btn.addEventListener("click", () => {
            rangeButtons.forEach((b) => b.classList.remove("active"));
            btn.classList.add("active");
            currentRange = btn.getAttribute("data-range") || "all";
            fetchAnalytics();
        });
    });

    adminSelect?.addEventListener("change", () => {
        currentAdminId = adminSelect.value;
        fetchAnalytics();
    });

    // Always re-fetch fresh DB counts on bfcache restore, tab focus, or cross-tab delete
    window.addEventListener("pageshow", (event) => {
        if (event.persisted) fetchAnalytics();
    });
    document.addEventListener("visibilitychange", () => {
        if (!document.hidden) fetchAnalytics();
    });
    window.addEventListener("storage", (event) => {
        if (event.key === "lr_predictions_updated_at") fetchAnalytics();
    });

    window.addEventListener("themechange", () => {
        if (lastData && lastData.summary.total > 0) {
            renderCharts(lastData);
        }
    });

    fetchAnalytics();
});
