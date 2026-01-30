(() => {
  "use strict";

  /* =========================
     API ENDPOINTS
  ========================= */
  const API = {
    summary: "/api/analytics/summary",
    anomaly: "/api/analytics/anomaly",
    feedbackAnomaly: "/api/analytics/feedback_anomaly",
    reliability: "/api/analytics/reliability",
    sensors: "/api/raw/sensors",
    aligned: "/api/raw/aligned",
    divergence24h: "/api/analytics/divergence_24h",
    trend: "/api/analytics/trend"
  };

  const $ = s => document.querySelector(s);
  const $$ = s => [...document.querySelectorAll(s)];
  
  /* =========================
     STATE
  ========================= */
  let cachedAnomalyEvents = [];
  let cachedFeedbackAnomalyEvents = [];

  /* =========================
     UTILS
  ========================= */
  function fmt(v, d = 2) {
    return v == null || isNaN(v) ? "--" : (+v).toFixed(d);
  }

  function fmtTime(t) {
    if (!t) return "--";
    return new Date(t).toLocaleString();
  }

  /* =========================
     TABS
  ========================= */
  function initTabs() {
    $$(".ae-tab").forEach(btn => {
      btn.onclick = () => {
        $$(".ae-tab").forEach(x => x.classList.remove("active"));
        $$(".ae-panel").forEach(p => p.classList.remove("active"));
  
        btn.classList.add("active");
        const panel = document.querySelector(
          `[data-panel="${btn.dataset.tab}"]`
        );
        panel.classList.add("active");
  
        // 🔑 CRITICAL FIX: render + resize after visible
        if (btn.dataset.tab === "trend") {
          setTimeout(() => {
            loadPreferenceTrend(true);   // <-- force resize
          }, 150);
        }
      };
    });
  }
  

  /* =========================
     IEQ
  ========================= */
  const IEQ_KEYS = [
    "created_at","temp","humidity","voc","co2",
    "pm2_5","pm1","pressure","radon_shc"
  ];

  const toIEQ = arr =>
    Object.fromEntries(IEQ_KEYS.map((k, i) => [k, arr[i]]));

  function renderIEQ(latest) {
    if (!latest) return;
    const grid = $("#currentIEQGrid");
    grid.innerHTML = "";
    const d = toIEQ(latest);

    Object.entries(d).forEach(([k, v]) => {
      if (k === "created_at") return;
      grid.innerHTML += `
        <div class="ae-context-item">
          <div class="ae-context-label">${k}</div>
          <div class="ae-context-value">${fmt(v)}</div>
        </div>`;
    });
  }

  function renderIEQChart(id, title, x, y, thresholds) {
    const el = document.getElementById(id);
    if (!el) return;

    const existing = echarts.getInstanceByDom(el);
    if (existing) existing.dispose();

    const chart = echarts.init(el);
    chart.setOption({
      title: { text: title, left: "2%" },
      tooltip: { trigger: "axis" },
      xAxis: { type: "category", data: x },
      yAxis: { type: "value", scale: true },
      series: [{
        type: "line",
        smooth: true,
        showSymbol: false,
        data: y,
        markLine: thresholds
          ? { silent: true, data: thresholds.map(v => ({ yAxis: v })) }
          : undefined
      }]
    });

    window.addEventListener("resize", () => chart.resize());
  }

  function renderIEQCharts(series) {
    if (!series?.length) return;
    const s = series.map(toIEQ);
    const x = s.map(r => r.created_at);

    renderIEQChart("chart-temp","Temperature (°F)",x,s.map(r=>r.temp),[68,75]);
    renderIEQChart("chart-humidity","Humidity (%)",x,s.map(r=>r.humidity),[30,60]);
    renderIEQChart("chart-co2","CO₂ (ppm)",x,s.map(r=>r.co2),[800,1000]);
    renderIEQChart("chart-voc","VOC (ppb)",x,s.map(r=>r.voc),[300,500]);
  }

  /* =========================
     FEEDBACK AVERAGES
  ========================= */
  function computeAvgAndTrend(values) {
    if (values.length < 2) return { avg: null, trend: "→" };
    const mid = Math.floor(values.length / 2);
    const avg = a => a.reduce((s, x) => s + x, 0) / a.length;
    const delta = avg(values.slice(mid)) - avg(values.slice(0, mid));
    return { avg: avg(values), trend: delta > 0.1 ? "↑" : delta < -0.1 ? "↓" : "→" };
  }

  function renderFeedbackLevels(aligned) {
    const comfort=[], health=[], emotion=[];
    aligned.forEach(t => t.occupants.forEach(o => {
      if(o.comfort_level!=null) comfort.push(o.comfort_level);
      if(o.health_level!=null) health.push(o.health_level);
      if(o.emotion_level!=null) emotion.push(o.emotion_level);
    }));

    const c=computeAvgAndTrend(comfort);
    const h=computeAvgAndTrend(health);
    const e=computeAvgAndTrend(emotion);

    $("#avgComfort").textContent=fmt(c.avg);
    $("#trendComfort").textContent=c.trend;
    $("#avgHealth").textContent=fmt(h.avg);
    $("#trendHealth").textContent=h.trend;
    $("#avgEmotion").textContent=fmt(e.avg);
    $("#trendEmotion").textContent=e.trend;

    const el = $("#avgFeedbackChart");
    const existing = echarts.getInstanceByDom(el);
    if (existing) existing.dispose();

    const chart = echarts.init(el);
    chart.setOption({
      xAxis:{type:"category",data:["Comfort","Health","Emotion"]},
      yAxis:{type:"value",min:1,max:5},
      series:[{type:"bar",data:[c.avg,h.avg,e.avg]}]
    });
  }

  /* =========================
    DIVERGENCE
  ========================= */
  function divergenceBlock(title, d) {
    if (!d) return "";

    const vi = d.valid_items ?? 0;

    let confidenceNote = "";
    let toneClass = "";

    if (vi === 0) {
      confidenceNote = "No comparable moments";
      toneClass = "ae-divergence-muted";
    } else if (vi < 3) {
      confidenceNote = "Low confidence (sparse data)";
      toneClass = "ae-divergence-muted";
    } else if (d.label === "agreement") {
      toneClass = "ae-divergence-good";
      confidenceNote = `${vi} comparable moments`;
    } else if (d.label === "mild") {
      toneClass = "ae-divergence-caution";
      confidenceNote = `${vi} comparable moments`;
    } else {
      toneClass = "ae-divergence-strong";
      confidenceNote = `${vi} comparable moments`;
    }

    return `
      <div class="ae-divergence-tile ${toneClass}">
        <div class="ae-divergence-title">${title}</div>

        <div class="ae-divergence-metrics">
          <div>
            <span>Comfort</span>
            <strong>α ${fmt(d.alpha?.comfort)} · MAD ${fmt(d.mad?.comfort)}</strong>
          </div>
          <div>
            <span>Health</span>
            <strong>α ${fmt(d.alpha?.health)} · MAD ${fmt(d.mad?.health)}</strong>
          </div>
          <div>
            <span>Emotion</span>
            <strong>α ${fmt(d.alpha?.emotion)} · MAD ${fmt(d.mad?.emotion)}</strong>
          </div>
        </div>

        <div class="ae-divergence-meta">
          Actors / Pairs: ${d.actor_count ?? d.pair_count ?? "--"}
        </div>

        <div class="ae-divergence-confidence">
          ${confidenceNote}
        </div>
      </div>
    `;
  }

  function renderDivergenceSummary(data, targetId) {
    if (!data || !data.divergence) {
      document.getElementById(targetId).innerHTML =
        `<span class="ae-muted">No divergence data available.</span>`;
      return;
    }

    const d = data.divergence;

    document.getElementById(targetId).innerHTML = `
      <div class="ae-divergence-summary">
        ${divergenceBlock("Combined (Real + Simulated)", d.combined)}
        ${divergenceBlock("Real vs Real", d.real_only)}
        ${divergenceBlock("Simulated vs Simulated", d.sim_only)}
        ${divergenceBlock("Real vs Simulated (Cross)", d.cross)}
      </div>
    `;
  }

  /* Table rendering stays unchanged */
  function renderDivergence24h(data) {
    const realTB = $("#occupantFeedbackTable tbody");
    const simTB  = $("#simulatedFeedbackTable tbody");
    realTB.innerHTML = "";
    simTB.innerHTML  = "";

    data.records.forEach(o => {
      const row = `
        <tr>
          <td>${o.name}</td>
          <td>${fmt(o.comfort_level)}</td>
          <td>${fmt(o.health_level)}</td>
          <td>${fmt(o.emotion_level)}</td>
          <td>${fmtTime(o.timestamp)}</td>
          <td>${o.source}</td>
        </tr>`;
      (o.source === "real" ? realTB : simTB).innerHTML += row;
    });
  }

  /* =========================
     ENVIRONMENTAL ANOMALY
  ========================= */
  function renderAnomaly(a){
    cachedAnomalyEvents = a.events || [];
    const summary = {};

    cachedAnomalyEvents.forEach(e=>{
      summary[e.variable]=summary[e.variable]||{threshold:0,roc:0,seasonal:0};
      if(e.type==="threshold_violation") summary[e.variable].threshold++;
      if(e.type==="rate_of_change") summary[e.variable].roc++;
      if(e.type==="seasonal_outlier") summary[e.variable].seasonal++;
    });

    $("#anomalySummary").innerHTML = Object.entries(summary).map(
      ([v,c])=>`
      <div class="ae-kpi-card">
        <h2>${v}</h2>
        <div>Threshold: ${c.threshold}</div>
        <div>ROC: ${c.roc}</div>
        <div>Seasonal: ${c.seasonal}</div>
      </div>`).join("");

    renderAnomalyTable(cachedAnomalyEvents);
  }

  function renderAnomalyTable(events){
    const tb=$("#anomalyTable tbody");
    tb.innerHTML="";
    events.forEach(e=>{
      tb.innerHTML+=`
        <tr>
          <td>${fmtTime(e.timestamp)}</td>
          <td>${e.type}</td>
          <td>${e.variable}</td>
          <td>${fmt(e.value??e.delta)}</td>
          <td>${e.method}</td>
        </tr>`;
    });
  }

  $("#anomalySearch")?.addEventListener("input",e=>{
    const q=e.target.value.toLowerCase();
    renderAnomalyTable(
      cachedAnomalyEvents.filter(x=>JSON.stringify(x).toLowerCase().includes(q))
    );
  });

  // ---------------------------------------------
// Environmental Anomaly – Helpers
// ---------------------------------------------
  const IEQ_DISPLAY_NAMES = {
    temp: "Temperature (°F)",
    humidity: "Relative Humidity (%)",
    co2: "CO₂ (ppm)",
    voc: "VOCs (ppb)",
    pm2_5: "PM2.5 (µg/m³)",
    pm1: "PM1 (µg/m³)",
    pressure: "Pressure (hPa)",
    radon_shc: "Radon (pCi/L)"
  };

  function getSeverity(counts) {
    const total = counts.threshold + counts.roc + counts.seasonal;
    if (total === 0) return "calm";
    if (counts.threshold > 0 || counts.roc >= 3) return "concerning";
    return "caution";
  }

  function dominantType(counts) {
    return Object.entries(counts)
      .sort((a, b) => b[1] - a[1])[0][0];
  }

  // ---------------------------------------------
  // Environmental Anomaly – Overview
  // ---------------------------------------------
  function renderAnomaly(a) {
    cachedAnomalyEvents = a.events || [];
    const summary = {};

    // Aggregate counts per variable
    cachedAnomalyEvents.forEach(e => {
      summary[e.variable] = summary[e.variable] || {
        threshold: 0,
        roc: 0,
        seasonal: 0
      };

      if (e.type === "threshold_violation") summary[e.variable].threshold++;
      if (e.type === "rate_of_change") summary[e.variable].roc++;
      if (e.type === "seasonal_outlier") summary[e.variable].seasonal++;
    });

    // Build variable-centric overview tiles
    $("#anomalySummary").innerHTML = Object.entries(summary)
      .map(([v, c]) => {
        const severity = getSeverity(c);
        const dominant = dominantType(c);
        const name = IEQ_DISPLAY_NAMES[v] || v;

        return `
          <div class="ae-kpi-card ae-anomaly-${severity}">
            <h2>${name}</h2>

            <div class="ae-anomaly-status">
              Status: <strong>${severity.toUpperCase()}</strong>
            </div>

            <div class="ae-anomaly-dominant">
              Primary issue: ${dominant.replace("_", " ")}
            </div>

            <div class="ae-anomaly-details ae-muted">
              Threshold: ${c.threshold} ·
              ROC: ${c.roc} ·
              Seasonal: ${c.seasonal}
            </div>
          </div>
        `;
      })
      .join("");

    // Keep detailed table rendering unchanged
    renderAnomalyTable(cachedAnomalyEvents);
  }

  // ---------------------------------------------
  // Environmental Anomaly – Detailed Table
  // ---------------------------------------------
  function renderAnomalyTable(events) {
    const tb = $("#anomalyTable tbody");
    tb.innerHTML = "";

    events.forEach(e => {
      tb.innerHTML += `
        <tr>
          <td>${fmtTime(e.timestamp)}</td>
          <td>${e.type.replace("_", " ")}</td>
          <td>${IEQ_DISPLAY_NAMES[e.variable] || e.variable}</td>
          <td>${fmt(e.value ?? e.delta)}</td>
          <td>${e.method}</td>
        </tr>
      `;
    });
  }

  // ---------------------------------------------
  // Search filter (unchanged behavior)
  // ---------------------------------------------
  $("#anomalySearch")?.addEventListener("input", e => {
    const q = e.target.value.toLowerCase();
    renderAnomalyTable(
      cachedAnomalyEvents.filter(x =>
        JSON.stringify(x).toLowerCase().includes(q)
      )
    );
  });

// ---------------------------------------------
// Feedback Anomaly – Helpers
// ---------------------------------------------
  const FEEDBACK_ANOMALY_LABELS = {
    sudden_shift: {
      title: "Sudden Feedback Shifts",
      description: "Rapid changes in individual feedback over time"
    },
    disagreement: {
      title: "Feedback Disagreement",
      description: "High variance in feedback across occupants"
    },
    human_ieq_mismatch: {
      title: "Human–Environment Mismatch",
      description: "Discomfort reported despite nominal IEQ conditions"
    }
  };

  function getFeedbackSeverity(type, count) {
    if (count === 0) return "calm";
    if (type === "human_ieq_mismatch") return "concerning";
    if (type === "sudden_shift" && count >= 3) return "concerning";
    return "caution";
  }

  // ---------------------------------------------
  // Feedback Anomaly – Overview (1h / 24h compatible)
  // ---------------------------------------------
  function renderFeedbackAnomalySummary(data, targetId) {
    if (!data || !data.summary) {
      document.getElementById(targetId).innerHTML =
        `<span class="ae-muted">No feedback anomaly data available.</span>`;
      return;
    }

    const MAX_PREVIEW = 3;
    const events = data.events || [];

    const tiles = Object.entries(FEEDBACK_ANOMALY_LABELS).map(
      ([key, meta]) => {
        const count = data.summary[key] || 0;
        const severity = getFeedbackSeverity(key, count);

        // Extract most recent events of this type (from THIS window only)
        const recentEvents = events
          .filter(e => e.type === key)
          .sort((a, b) => new Date(b.timestamp) - new Date(a.timestamp))
          .slice(0, MAX_PREVIEW);

        const previewHtml = recentEvents.length
          ? `
            <div class="ae-feedback-preview">
              <div class="ae-feedback-preview-title">Recent events</div>
              <ul>
                ${recentEvents.map(e => `
                  <li>
                    ${e.name ?? "Unknown"} —
                    ${e.dimension}
                    ${e.delta > 0 ? "↑" : "↓"}${Math.abs(e.delta)}
                    <span class="ae-muted">(${fmtTime(e.timestamp)})</span>
                  </li>
                `).join("")}
              </ul>
            </div>
          `
          : `
            <div class="ae-feedback-preview ae-muted">
              No recent events
            </div>
          `;

        return `
          <div class="ae-kpi-card ae-feedback-anomaly ae-anomaly-${severity}">
            <h2>${meta.title}</h2>

            <div class="ae-anomaly-status">
              Status: <strong>${severity.toUpperCase()}</strong>
            </div>

            <div class="ae-feedback-count">
              ${count} event${count === 1 ? "" : "s"}
            </div>

            <div class="ae-anomaly-dominant ae-muted">
              ${meta.description}
            </div>

            ${previewHtml}
          </div>
        `;
      }
    );

    document.getElementById(targetId).innerHTML = `
      <div class="ae-summary-grid ae-feedback-anomaly-grid">
        ${tiles.join("")}
      </div>
    `;
  }

  // ---------------------------------------------
  // Feedback Anomaly – Detailed Table (unchanged)
  // ---------------------------------------------
  function renderFeedbackAnomalyTable(data) {
    cachedFeedbackAnomalyEvents = data.events || [];
    const tb = $("#feedbackAnomalyTable tbody");
    tb.innerHTML = "";

    cachedFeedbackAnomalyEvents.forEach(e => {
      tb.innerHTML += `
        <tr>
          <td>${fmtTime(e.timestamp)}</td>
          <td>${e.name ?? "--"}</td>
          <td>${e.source}</td>
          <td>${e.type.replace("_", " ")}</td>
          <td>${e.dimension}</td>
          <td>${fmt(e.value ?? e.delta)}</td>
          <td>${e.method}</td>
        </tr>
      `;
    });
  }

  // ---------------------------------------------
  // Feedback Anomaly – Search (unchanged)
  // ---------------------------------------------
  $("#feedbackAnomalySearch")?.addEventListener("input", e => {
    const q = e.target.value.toLowerCase();
    renderFeedbackAnomalyTable({
      events: cachedFeedbackAnomalyEvents.filter(
        x => JSON.stringify(x).toLowerCase().includes(q)
      )
    });
  });

  /* =========================
   PREFERENCE TREND
========================= */  
  async function loadPreferenceTrend(forceResize = false) {
    const qs = new URLSearchParams({
      zone: $("#zoneSelect").value,
      window: $("#windowSelect").value
    }).toString();

    const t = await fetch(`${API.trend}?${qs}`).then(r => r.json());

    // Update dashboard KPI safely
    if ($("#trendFlag")) {
      $("#trendFlag").textContent = t.flag;
    }

    if (!t.series || t.series.length === 0) return;

    // =====================================================
    // Shared values (USED BY METRICS + CHART)
    // =====================================================
    const values = t.series.map(p => p.preference_likelihood);

    // baseline = early segment
    const baseVals = values.slice(0, Math.max(3, Math.floor(values.length / 3)));
    const baselineMean =
      baseVals.reduce((a, b) => a + b, 0) / baseVals.length;

    // recent window
    const recentN = 10;
    const recentVals = values.slice(-recentN);
    const recentMean =
      recentVals.reduce((a, b) => a + b, 0) / recentVals.length;

    // delta
    const delta = recentMean - baselineMean;
    const deltaSign = delta > 0 ? "+" : "";
    const deltaText = `${deltaSign}${fmt(delta, 3)}`;

    // =====================================================
    // Metrics panel (STEP B)
    // =====================================================
    $("#preferenceTrendMetrics").innerHTML = `
      <strong>Baseline (early):</strong> ${fmt(baselineMean, 3)}<br/>
      <strong>Recent (latest):</strong> ${fmt(recentMean, 3)}<br/>
      <strong>Δ Preference:</strong> ${deltaText}<br/>
      <span class="ae-muted">
        Samples: ${values.length}<br/>
        <em>Samples indicate the number of preference likelihood predictions used to assess the trend.</em>
      </span>
    `;

    // =====================================================
    // Chart (STEP A — EXTREME ZOOM)
    // =====================================================
    const el = $("#preferenceTrendChart");
    if (!el) return;

    const existing = echarts.getInstanceByDom(el);
    if (existing) existing.dispose();

    const chart = echarts.init(el);

    const vmin = Math.min(...values);
    const vmax = Math.max(...values);

    const yMin = Math.max(0, vmin - 0.001);
    const yMax = Math.min(1, vmax + 0.001);

    const recentStart = Math.max(0, values.length - recentN);

    chart.setOption({
      tooltip: { trigger: "axis" },

      xAxis: {
        type: "category",
        data: t.series.map(p => p.timestamp),
        axisLabel: { fontSize: 11 }
      },

      yAxis: {
        type: "value",
        min: yMin,
        max: yMax,
        axisLabel: { formatter: v => v.toFixed(2) }
      },

      series: [
        {
          name: "Preference Likelihood",
          type: "line",
          smooth: 0.3,
          showSymbol: false,
          data: values,
          lineStyle: { width: 2 },
          areaStyle: { color: "rgba(0,0,0,0.08)" }
        },
        {
          name: "Baseline",
          type: "line",
          data: Array(values.length).fill(baselineMean),
          lineStyle: { type: "dashed", width: 1 },
          symbol: "none"
        }
      ],

      markLine: {
        silent: true,
        data: [{ yAxis: 0.5 }]
      },

      markArea: {
        itemStyle: { color: "rgba(0,0,0,0.03)" },
        data: [[
          { xAxis: t.series[recentStart]?.timestamp },
          { xAxis: t.series.at(-1)?.timestamp }
        ]]
      }
    });

    if (forceResize) {
      setTimeout(() => chart.resize(), 50);
    }
  }

  /* =========================
    FRESHNESS & COVERAGE
  ========================= */

  // ---------- Horizontal Freshness Bar ----------
  function renderFreshnessBar(f, targetId) {
    const el = document.getElementById(targetId);

    if (!el || !f) {
      if (el) {
        el.innerHTML = `<span class="ae-muted">No freshness data available.</span>`;
      }
      return;
    }

    const reliability = (f.flag || "unknown").toUpperCase();

    const activeActors =
      (f.actor_count ?? 0) - (f.stale_actor_count ?? 0);

    const reliabilityClass =
      f.flag === "good" ? "ae-good" :
      f.flag === "moderate" ? "ae-moderate" :
      f.flag === "poor" ? "ae-poor" :
      "ae-muted";

    el.innerHTML = `
      <div class="ae-freshness-row ${reliabilityClass}">
        <span>
          <strong>Reliability:</strong>
          ${reliability}
        </span>

        <span>
          <strong>Real Coverage:</strong>
          ${(f.real_coverage_ratio * 100).toFixed(0)}%
        </span>

        <span>
          <strong>Sim Coverage:</strong>
          ${(f.sim_coverage_ratio * 100).toFixed(0)}%
        </span>

        <span>
          <strong>Active Actors:</strong>
          ${activeActors}
        </span>

        <span>
          <strong>Stale Actors:</strong>
          ${f.stale_actor_count}
        </span>
      </div>
    `;
  }

  // ---------- Actor-Level Table (unchanged logic) ----------
  function renderFreshnessTable(f) {
    const tb = document.querySelector("#freshnessTable tbody");
    tb.innerHTML = "";

    if (!f || !f.per_actor) return;

    f.per_actor.forEach(o => {
      tb.innerHTML += `
        <tr>
          <td>${o.name}</td>
          <td>${fmt(o.minutes_since_last_feedback, 0)}</td>
          <td>${o.stale ? "Yes" : "No"}</td>
          <td>${(o.coverage_ratio * 100).toFixed(0)}%</td>
          <td>${o.source}</td>
        </tr>
      `;
    });
  }


/* =========================
   DASHBOARD (SUMMARY VIEW)
========================= */

/**
 * Decide severity class based on status keywords
  */
  function dashboardSeverityClass(status) {
    if (!status) return "ae-muted";
    const s = status.toLowerCase();
    if (["good", "stable", "agreement", "calm"].includes(s)) return "ae-good";
    if (["moderate", "mild", "caution"].includes(s)) return "ae-caution";
    if (["poor", "strong", "decline", "detected", "concerning"].includes(s))
      return "ae-poor";
    return "ae-muted";
  }

  /**
   * Generic dashboard box renderer
   */
  function renderDashboardBox({ title, status, valueText, description }) {
    const severityClass = dashboardSeverityClass(status);

    return `
      <div class="ae-dashboard-box ${severityClass}">
        <div class="ae-dashboard-box-title">${title}</div>
        <div class="ae-dashboard-box-status">${status ?? "--"}</div>
        <div class="ae-dashboard-box-value">${valueText ?? ""}</div>
        <div class="ae-dashboard-box-desc">${description ?? ""}</div>
      </div>
    `;
  }

  function renderDashboardSection(summary, targetId, envAnomalyShared) {
    console.log("📊 dashboard data", summary);

    const container = document.getElementById(targetId);
    if (!container || !summary) return;

    const boxes = [];

    // ---- Divergence ----
    if (summary.divergence?.combined) {
      const d = summary.divergence.combined;
      boxes.push(
        renderDashboardBox({
          title: "Divergence",
          status: d.label,
          valueText: `α ≈ ${fmt(d.alpha?.comfort, 2)}`,
          description:
            d.valid_items > 0
              ? `${d.valid_items} comparable moments across actors`
              : "No comparable feedback moments"
        })
      );
    }

    // ---- Preference Trend ----
    if (summary.trend) {
      const series = summary.trend.series || [];
      const delta =
        series.length > 1
          ? series.at(-1).preference_likelihood -
            series[0].preference_likelihood
          : null;

      boxes.push(
        renderDashboardBox({
          title: "Preference Trend",
          status: summary.trend.flag,
          valueText: delta != null ? `Δ ≈ ${fmt(delta, 3)}` : "",
          description:
            summary.trend.flag === "decline"
              ? "Preference likelihood is decreasing"
              : "No downward trend detected"
        })
      );
    }

    // ---- Environmental Anomaly (shared) ----
    if (envAnomalyShared) {
      boxes.push(
        renderDashboardBox({
          title: "Environmental Anomaly",
          status: envAnomalyShared.flag,
          valueText: `${envAnomalyShared.events?.length ?? 0} events`,
          description:
            envAnomalyShared.flag === "detected"
              ? "Abnormal sensor behavior detected"
              : "No abnormal environmental behavior"
        })
      );
    }

    // ---- Feedback Anomaly ----
    if (summary.feedback_anomaly) {
      const count = Object.values(
        summary.feedback_anomaly.summary || {}
      ).reduce((a, b) => a + b, 0);

      boxes.push(
        renderDashboardBox({
          title: "Feedback Anomaly",
          status: summary.feedback_anomaly.flag,
          valueText: `${count} events`,
          description:
            summary.feedback_anomaly.flag === "detected"
              ? "Unusual or inconsistent feedback behavior"
              : "Feedback behavior is stable"
        })
      );
    }

    // ---- Feedback Reliability ----
    if (summary.reliability) {
      boxes.push(
        renderDashboardBox({
          title: "Feedback Reliability",
          status: summary.reliability.flag,
          valueText: `Real: ${fmt(
            summary.reliability.real_coverage_ratio,
            2
          )}, Sim: ${fmt(summary.reliability.sim_coverage_ratio, 2)}`,
          description:
            summary.reliability.flag === "good"
              ? "Feedback is recent and well distributed"
              : "Feedback coverage or freshness is limited"
        })
      );
    }

    container.innerHTML = boxes.join("");
  }

  /**
   * Render current indoor & outdoor environment (horizontal)
   */
  function renderDashboardEnvironment(latestIndoorArr, latestOutdoor) {
    const indoorEl = document.getElementById("currentIndoorEnv");
    const outdoorEl = document.getElementById("currentOutdoorEnv");
  
    // ---- Indoor ----
    if (indoorEl && latestIndoorArr) {
      const indoor = Array.isArray(latestIndoorArr)
        ? toIEQ(latestIndoorArr)
        : latestIndoorArr;
  
      indoorEl.innerHTML = `
        <div>Temperature: ${fmt(indoor.temp)} °F</div>
        <div>Humidity: ${fmt(indoor.humidity)} %</div>
        <div>CO₂: ${fmt(indoor.co2)} ppm</div>
        <div>VOC: ${fmt(indoor.voc)} ppb</div>
        <div>PM2.5: ${fmt(indoor.pm2_5)} µg/m³</div>
        <div>Pressure: ${fmt(indoor.pressure)} hPa</div>
      `;
    }
  
    // ---- Outdoor (optional / future-proof) ----
    if (outdoorEl) {
      if (!latestOutdoor) {
        outdoorEl.innerHTML = `<span class="ae-muted">No outdoor data available</span>`;
      } else {
        outdoorEl.innerHTML = `
          <div>Temperature: ${fmt(latestOutdoor.temp)} °F</div>
          <div>Humidity: ${fmt(latestOutdoor.humidity)} %</div>
          <div>Wind: ${fmt(latestOutdoor.wind_speed)} m/s</div>
          <div>Pressure: ${fmt(latestOutdoor.pressure)} hPa</div>
        `;
      }
    }
  }


  function renderDashboardFeedbackSummary(aligned) {
    if (!aligned || !aligned.length) return;
  
    const buckets = {
      real: { comfort: [], health: [], emotion: [] },
      simulated: { comfort: [], health: [], emotion: [] }
    };
  
    aligned.forEach(step => {
      step.occupants.forEach(o => {
        const src = o.source === "real" ? "real" : "simulated";
  
        if (o.comfort_level != null) buckets[src].comfort.push(o.comfort_level);
        if (o.health_level != null) buckets[src].health.push(o.health_level);
        if (o.emotion_level != null) buckets[src].emotion.push(o.emotion_level);
      });
    });
  
    function interpret(values) {
      if (values.length === 0) {
        return {
          avg: "--",
          label: "No data",
          explanation: "Insufficient feedback samples"
        };
      }
  
      const avg =
        values.reduce((a, b) => a + b, 0) / values.length;
  
      const mid = Math.floor(values.length / 2);
  
      const early =
        values.slice(0, mid).reduce((a, b) => a + b, 0) / Math.max(1, mid);
  
      const recent =
        values.slice(mid).reduce((a, b) => a + b, 0) /
        Math.max(1, values.length - mid);
  
      const delta = recent - early;
  
      let position;
      if (avg < 2.5) position = "Negative";
      else if (avg < 3.2) position = "Slightly Negative";
      else if (avg < 3.8) position = "Slightly Positive";
      else position = "Positive";
  
      let explanation;
      if (Math.abs(delta) < 0.1) {
        explanation = `Stable (Δ ${delta >= 0 ? "+" : ""}${delta.toFixed(2)})`;
      } else if (delta > 0) {
        explanation = `Improving (Δ +${delta.toFixed(2)})`;
      } else {
        explanation = `Declining (Δ ${delta.toFixed(2)})`;
      }
  
      return {
        avg: avg.toFixed(2),
        label: position,
        explanation
      };
    }
  
    function renderBox(id, title, stats) {
      const el = document.getElementById(id);
      if (!el) return;
  
      el.innerHTML = `
        <strong>${title}</strong><br/>
        <span>${stats.avg} / 5</span><br/>
        <em>${stats.label}</em><br/>
        ${stats.explanation}
      `;
    }
  
    // ---- Real ----
    renderBox("realComfortBox", "Comfort", interpret(buckets.real.comfort));
    renderBox("realHealthBox", "Health", interpret(buckets.real.health));
    renderBox("realEmotionBox", "Emotion", interpret(buckets.real.emotion));
  
    // ---- Simulated ----
    renderBox("simComfortBox", "Comfort", interpret(buckets.simulated.comfort));
    renderBox("simHealthBox", "Health", interpret(buckets.simulated.health));
    renderBox("simEmotionBox", "Emotion", interpret(buckets.simulated.emotion));
  }
  
  






  async function loadAll() {

    const zone = $("#zoneSelect")?.value ?? "all";
    const windowVal = $("#windowSelect")?.value ?? "30m";

    const qs = new URLSearchParams({
      zone,
      window: windowVal
    }).toString();

    // -----------------------------
    // Core summary (used by tabs)
    // -----------------------------
    const summary = await fetch(
      `/api/analytics/summary?${qs}`
    ).then(r => r.json());

    // -----------------------------
    // Sensors (IEQ + charts)
    // -----------------------------
    const sensors = await fetch(
      `/api/raw/sensors?${qs}`
    ).then(r => r.json());

    // Indoor IEQ charts (dashboard context)
    renderIEQCharts(sensors.series);

    // -----------------------------
    // Aligned feedback (averages)
    // -----------------------------
    const aligned = await fetch(
      `/api/raw/aligned?${qs}`
    ).then(r => r.json());

    renderDashboardFeedbackSummary(aligned.aligned);


    // -----------------------------
    // Divergence tabs (1h + 24h)
    // -----------------------------
    const div1h = await fetch(
      `/api/analytics/divergence_1h?zone=${zone}`
    ).then(r => r.json());

    const div24 = await fetch(
      `/api/analytics/divergence_24h?zone=${zone}`
    ).then(r => r.json());

    renderDivergenceSummary(div1h, "divergence1h");
    renderDivergenceSummary(div24, "divergence24h");
    renderDivergence24h(div24);   // table = 24h context

    // -----------------------------
    // Environmental anomaly (shared)
    // -----------------------------
    const anomaly = await fetch(
      `/api/analytics/anomaly?${qs}`
    ).then(r => r.json());

    renderAnomaly(anomaly);

    // -----------------------------
    // Feedback anomaly (1h + 24h)
    // -----------------------------
    const feedback1h = await fetch(
      `/api/analytics/feedback_anomaly_1h?zone=${zone}`
    ).then(r => r.json());

    const feedback24h = await fetch(
      `/api/analytics/feedback_anomaly_24h?zone=${zone}`
    ).then(r => r.json());

    renderFeedbackAnomalySummary(feedback1h, "feedbackAnomaly1h");
    renderFeedbackAnomalySummary(feedback24h, "feedbackAnomaly24h");
    renderFeedbackAnomalyTable(feedback24h);   // table = 24h baseline

    // -----------------------------
    // Freshness & coverage (1h + 24h)
    // -----------------------------
    const freshness1h = await fetch(
      `/api/analytics/reliability?zone=${zone}&window=1h`
    ).then(r => r.json());

    const freshness24h = await fetch(
      `/api/analytics/reliability?zone=${zone}&window=24h`
    ).then(r => r.json());

    renderFreshnessBar(freshness1h, "freshness1h");
    renderFreshnessBar(freshness24h, "freshness24h");
    renderFreshnessTable(freshness24h);

    // -----------------------------
    // DASHBOARD SUMMARY (NEW)
    // -----------------------------
    const dashboard1h = await fetch(
      `/api/analytics/summary?zone=${zone}&window=1h`
    ).then(r => r.json());

    const dashboard24h = await fetch(
      `/api/analytics/summary?zone=${zone}&window=24h`
    ).then(r => r.json());

    renderDashboardSection(
      dashboard1h,
      "dashboard1h",
      anomaly
    );

    renderDashboardSection(
      dashboard24h,
      "dashboard24h",
      anomaly
    );

    // -----------------------------
    // Environment context (dashboard)
    // -----------------------------
    renderDashboardEnvironment(
      sensors.latest,
      dashboard24h?.outdoor ?? null
    );

    console.log("dashboard1h", dashboard1h);
    console.log("dashboard24h", dashboard24h);

    // -----------------------------
    // Footer status
    // -----------------------------
    $("#lastUpdatedText").textContent = new Date().toLocaleString();
    $("#dataHealthText").textContent = "Data loaded";
  };

  document.addEventListener("DOMContentLoaded", () => {
    initTabs();
    loadAll();
  });
  
})();
