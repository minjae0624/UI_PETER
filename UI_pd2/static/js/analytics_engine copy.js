(() => {
  "use strict";

  /* =========================
     API ENDPOINTS
  ========================= */
  const API = {
    summary: "/api/analytics/summary",
    anomaly: "/api/analytics/anomaly",
    reliability: "/api/analytics/reliability",
    sensors: "/api/raw/sensors",
    aligned: "/api/raw/aligned",
    divergence24h: "/api/analytics/divergence_24h",

    // =========================
    // >>> ADDED: Preference Trend API <<<
    // =========================
    trend: "/api/analytics/trend"
  };

  const $ = s => document.querySelector(s);
  const $$ = s => [...document.querySelectorAll(s)];

  /* =========================
     STATE
  ========================= */
  let anomalyViewMode = "grouped"; // "grouped" | "raw"

  /* =========================
     IEQ HELPERS
  ========================= */
  const IEQ_KEYS = [
    "created_at","temp","humidity","voc","co2",
    "pm2_5","pm1","pressure","radon_shc"
  ];
  const toIEQ = arr =>
    Object.fromEntries(IEQ_KEYS.map((k,i)=>[k,arr[i]]));

  function fmt(v, d=2){
    return v == null ? "--" : (+v).toFixed(d);
  }

  function fmtTime(t){
    if(!t) return "--";
    return new Date(t).toLocaleString();
  }

  /* =========================
     AVG + TREND
  ========================= */
  function computeAvgAndTrend(values){
    if(values.length < 2) return { avg: null, trend: "→" };
    const mid = Math.floor(values.length / 2);
    const avg = a => a.reduce((s,x)=>s+x,0) / a.length;
    const delta = avg(values.slice(mid)) - avg(values.slice(0,mid));
    return {
      avg: avg(values),
      trend: delta > 0.1 ? "↑" : delta < -0.1 ? "↓" : "→"
    };
  }

  /* =========================
     TABS
  ========================= */
  function initTabs(){
    $$(".ae-tab").forEach(b=>{
      b.onclick = () => {
        $$(".ae-tab").forEach(x=>x.classList.remove("active"));
        $$(".ae-panel").forEach(p=>p.classList.remove("active"));
        b.classList.add("active");
        document
          .querySelector(`[data-panel="${b.dataset.tab}"]`)
          .classList.add("active");

        // =========================
        // >>> ADDED: Load Preference Trend when Trend tab opens <<<
        // =========================
        if (b.dataset.tab === "trend") {
          // ECharts needs visible container dimensions
          setTimeout(() => {
            loadPreferenceTrend();
          }, 50);
        }
      };
    });
  }

  /* =========================
     DASHBOARD: CURRENT IEQ
  ========================= */
  function renderIEQ(latest){
    if(!latest) return;
    const grid = $("#currentIEQGrid");
    grid.innerHTML = "";
    const d = toIEQ(latest);

    Object.entries(d).forEach(([k,v])=>{
      if(k === "created_at") return;
      grid.innerHTML += `
        <div class="ae-context-item">
          <div class="ae-context-label">${k}</div>
          <div class="ae-context-value">${fmt(v)}</div>
        </div>`;
    });
  }

  /* =========================
     ECHARTS (IEQ TRENDS)
  ========================= */
  function renderIEQChart(containerId, title, xData, yData, thresholds){
    const el = document.getElementById(containerId);
    if(!el) return;

    const chart = echarts.init(el);

    chart.setOption({
      title: { text: title, left: '2%', textStyle:{fontSize:14,fontWeight:600} },
      tooltip: { trigger: 'axis' },
      grid: { left:'6%', right:'12%', bottom:'14%' },
      xAxis: { type:'category', boundaryGap:false, data:xData },
      yAxis: { type:'value', scale:true },
      dataZoom: [{ type:'inside' }, { type:'slider', height:16 }],
      toolbox: {
        right:10,
        feature:{
          dataZoom:{yAxisIndex:'none'},
          restore:{},
          saveAsImage:{}
        }
      },
      series:[{
        type:'line',
        smooth:true,
        showSymbol:false,
        data:yData,
        lineStyle:{width:2},
        markLine: thresholds ? {
          silent:true,
          lineStyle:{color:'#999'},
          data:thresholds.map(v=>({yAxis:v}))
        } : undefined
      }]
    });

    window.addEventListener("resize",()=>chart.resize());
  }

  function renderIEQCharts(series){
    if(!series?.length) return;

    const s = series.map(toIEQ);
    const xData = s.map(r=>r.created_at);

    renderIEQChart("chart-temp","Temperature (°F)",xData,s.map(r=>r.temp),[68,75]);
    renderIEQChart("chart-humidity","Humidity (%)",xData,s.map(r=>r.humidity),[30,60]);
    renderIEQChart("chart-pm25","PM2.5 (µg/m³)",xData,s.map(r=>r.pm2_5),[12,35]);
    renderIEQChart("chart-voc","VOC (ppb)",xData,s.map(r=>r.voc),[300,500]);
  }

  /* =========================
     DASHBOARD: FEEDBACK LEVELS
  ========================= */
  function renderFeedbackLevels(aligned){
    const comfort=[], health=[], emotion=[];
    aligned.forEach(t=>{
      t.occupants.forEach(o=>{
        if(o.comfort_level!=null) comfort.push(o.comfort_level);
        if(o.health_level!=null) health.push(o.health_level);
        if(o.emotion_level!=null) emotion.push(o.emotion_level);
      });
    });

    const c = computeAvgAndTrend(comfort);
    const h = computeAvgAndTrend(health);
    const e = computeAvgAndTrend(emotion);

    $("#avgComfort").textContent = c.avg?c.avg.toFixed(2):"--";
    $("#trendComfort").textContent = c.trend;
    $("#avgHealth").textContent = h.avg?h.avg.toFixed(2):"--";
    $("#trendHealth").textContent = h.trend;
    $("#avgEmotion").textContent = e.avg?e.avg.toFixed(2):"--";
    $("#trendEmotion").textContent = e.trend;
  }

  /* =========================
     FRESHNESS
  ========================= */
  function renderFreshness(f){
    const tb = $("#freshnessTable tbody");
    tb.innerHTML="";
    (f?.per_actor||[]).filter(o=>o.minutes_since_last_feedback!=null)
      .forEach(o=>{
        tb.innerHTML+=`
          <tr>
            <td>${o.name}</td>
            <td>${fmt(o.minutes_since_last_feedback,0)}</td>
            <td>${o.stale?"Yes":"No"}</td>
            <td>${(o.coverage_ratio*100).toFixed(0)}%</td>
            <td>${o.source}</td>
          </tr>`;
      });
    $("#freshCoverageRatio").textContent = fmt(f?.global_coverage_ratio,2);
    $("#staleThresholdMin").textContent = f?.stale_threshold_min ?? "--";
  }

  /* =========================
     DIVERGENCE (unchanged)
  ========================= */
  function renderDivergence24h(data){
    const realTB=$("#occupantFeedbackTable tbody");
    const simTB=$("#simulatedFeedbackTable tbody");
    realTB.innerHTML=""; simTB.innerHTML="";

    (data?.records||[]).forEach(o=>{
      const row=`
        <tr>
          <td>${o.name}</td>
          <td>${fmt(o.comfort_level)}</td>
          <td>${fmt(o.health_level)}</td>
          <td>${fmt(o.emotion_level)}</td>
          <td>${fmtTime(o.timestamp)}</td>
          <td>${o.source}</td>
        </tr>`;
      o.source==="real"?realTB.innerHTML+=row:simTB.innerHTML+=row;
    });

    const div=data.divergence||{};
    const el=$("#divBreakScore");

    const block=(title,d)=>!d?"":`
      <strong>${title}</strong><br/>
      α(c): ${fmt(d.alpha?.comfort)} |
      α(h): ${fmt(d.alpha?.health)} |
      α(e): ${fmt(d.alpha?.emotion)}<br/>
      MAD(c): ${fmt(d.mad?.comfort)} |
      MAD(h): ${fmt(d.mad?.health)} |
      MAD(e): ${fmt(d.mad?.emotion)}<br/>
      Actors: ${d.actor_count ?? "--"}<br/><br/>`;

    el.innerHTML=
      block("Combined (Real + Simulated)",div.combined)+
      block("Real vs Real",div.real_only)+
      block("Simulated vs Simulated",div.sim_only)+
      (div.cross?`
        <strong>Real vs Simulated (Cross)</strong><br/>
        MAD(c): ${fmt(div.cross.mad?.comfort)} |
        MAD(h): ${fmt(div.cross.mad?.health)} |
        MAD(e): ${fmt(div.cross.mad?.emotion)}<br/>
        Pair count: ${div.cross.pair_count ?? 0}<br/>`:"");
  }

  /* =========================
     ANOMALY SUMMARY
  ========================= */
  function buildAnomalySummary(events){
    const summary={};
    (events||[]).forEach(e=>{
      const v=e.variable||"unknown";
      const t=e.type||"unknown";
      if(!summary[v]) summary[v]={};
      summary[v][t]=(summary[v][t]||0)+1;
    });
    return summary;
  }

  function renderAnomalySummary(events){
    const container=$("#anomalySummary");
    if(!container) return;
    container.innerHTML="";

    const summary=buildAnomalySummary(events);

    Object.keys(summary).sort().forEach(v=>{
      let html=`<div class="ae-summary-item"><strong>${v.toUpperCase()}</strong><ul>`;
      Object.keys(summary[v]).forEach(t=>{
        html+=`<li>${t}: ${summary[v][t]}</li>`;
      });
      html+=`</ul></div>`;
      container.innerHTML+=html;
    });
  }

  /* =========================
     ANOMALY TABLE
  ========================= */
  function renderRawAnomalies(a){
    const tb=$("#anomalyTable tbody");
    tb.innerHTML="";
    (a?.events||[]).forEach(e=>{
      tb.innerHTML+=`
        <tr>
          <td>${fmtTime(e.timestamp)}</td>
          <td>${e.type}</td>
          <td>${e.variable}</td>
          <td>${fmt(e.value ?? e.delta)}</td>
          <td>${e.method || "--"}</td>
        </tr>`;
    });
  }

  function renderGroupedAnomalies(events){
    const tb=$("#anomalyTable tbody");
    tb.innerHTML="";
    const byVar={};

    (events||[]).forEach(e=>{
      const v=e.variable||"unknown";
      if(!byVar[v]) byVar[v]=[];
      byVar[v].push(e);
    });

    Object.keys(byVar).sort().forEach(v=>{
      tb.innerHTML+=`
        <tr class="anomaly-group-header" data-group="${v}">
          <td colspan="5"><strong>${v.toUpperCase()}</strong> (${byVar[v].length})</td>
        </tr>`;
      byVar[v].forEach(e=>{
        tb.innerHTML+=`
          <tr class="anomaly-group-row" data-group="${v}">
            <td>${fmtTime(e.timestamp)}</td>
            <td>${e.type}</td>
            <td>${e.variable}</td>
            <td>${fmt(e.value ?? e.delta)}</td>
            <td>${e.method || "--"}</td>
          </tr>`;
      });
    });

    attachAnomalyGroupToggles();
  }

  function attachAnomalyGroupToggles(){
    document.querySelectorAll(".anomaly-group-header").forEach(header=>{
      header.addEventListener("click",()=>{
        const group=header.dataset.group;
        const rows=document.querySelectorAll(`.anomaly-group-row[data-group="${group}"]`);
        const collapsed=rows.length && rows[0].style.display==="none";
        rows.forEach(r=>r.style.display=collapsed?"":"none");
        header.classList.toggle("collapsed",!collapsed);
      });
    });
  }

  function renderAnomaly(a){
    if(!a||!a.events) return;
    renderAnomalySummary(a.events);
    anomalyViewMode==="raw"?renderRawAnomalies(a):renderGroupedAnomalies(a.events);
  }

  /* =========================
     =========================
     >>> ADDED: PREFERENCE TREND RENDERING <<<
     =========================
  ========================= */

  function safeInitChart(el){
    if (!el) return null;
    // Dispose existing instance if any (prevents "already initialized" issues)
    const existing = echarts.getInstanceByDom(el);
    if (existing) existing.dispose();
    return echarts.init(el);
  }

  function renderPreferenceTrendChart(series){
    const el = document.getElementById("preferenceTrendChart");
    if (!el) return;

    if (!series || !series.length) {
      // Leave the empty state (your HTML already shows "No Data")
      return;
    }

    const chart = safeInitChart(el);
    if (!chart) return;

    const xData = series.map(p => p.timestamp);
    const yData = series.map(p => p.preference_likelihood);

    chart.setOption({
      title: { text: "Preference Likelihood Trend", left: "2%", textStyle:{fontSize:14,fontWeight:600} },
      tooltip: { trigger: "axis" },
      grid: { left:"6%", right:"12%", bottom:"14%" },
      xAxis: { type:"category", boundaryGap:false, data:xData },
      yAxis: { type:"value", scale:true },
      dataZoom: [{ type:"inside" }, { type:"slider", height:16 }],
      toolbox: {
        right:10,
        feature:{
          dataZoom:{yAxisIndex:"none"},
          restore:{},
          saveAsImage:{}
        }
      },
      series: [{
        type: "line",
        smooth: true,
        showSymbol: false,
        data: yData,
        lineStyle: { width: 2 }
      }]
    });

    window.addEventListener("resize",()=>chart.resize());
  }

  async function loadPreferenceTrend(){
    const zone = $("#zoneSelect")?.value ?? "all";
    const windowVal = $("#windowSelect")?.value ?? "24h";
    const qs = new URLSearchParams({ zone, window: windowVal }).toString();

    try {
      const trend = await fetch(`${API.trend}?${qs}`).then(r => r.json());

      // Update the Preference Trend page status pill/text if present
      if ($("#preferenceTrendFlag")) {
        $("#preferenceTrendFlag").textContent = trend?.flag ?? "--";
      }

      // Render the trend chart
      renderPreferenceTrendChart(trend?.series || []);
      return trend;
    } catch (e) {
      console.error("[loadPreferenceTrend ERROR]", e);
      if ($("#preferenceTrendFlag")) $("#preferenceTrendFlag").textContent = "--";
      return null;
    }
  }

  /* =========================
     MAIN LOAD
  ========================= */
  async function loadAll(){
    const params={ zone:$("#zoneSelect").value, window:$("#windowSelect").value };
    const qs=new URLSearchParams(params).toString();

    const summary=await fetch(`${API.summary}?${qs}`).then(r=>r.json());
    $("#divergenceScore").textContent=fmt(summary?.divergence?.alpha?.comfort,3);
    $("#divergenceLabel").textContent=summary?.divergence?.label ?? "--";

    // Existing behavior (kept):
    $("#trendFlag").textContent=summary?.trend?.flag ?? "--";
    $("#anomalyFlag").textContent=summary?.anomaly?.flag ?? "--";
    $("#freshnessFlag").textContent=summary?.reliability?.flag ?? "--";

    renderFreshness(summary.reliability);

    const sensors=await fetch(`${API.sensors}?${qs}`).then(r=>r.json());
    renderIEQ(sensors.latest);
    setTimeout(()=>renderIEQCharts(sensors.series),50);

    const aligned=await fetch(`${API.aligned}?${qs}`).then(r=>r.json());
    renderFeedbackLevels(aligned.aligned);

    const div24=await fetch(`${API.divergence24h}?zone=${params.zone}`).then(r=>r.json());
    renderDivergence24h(div24);

    const anomaly=await fetch(`${API.anomaly}?${qs}`).then(r=>r.json());
    renderAnomaly(anomaly);

    // =========================
    // >>> ADDED: Trend fallback so dashboard trendFlag doesn't stay "--" <<<
    // If /summary doesn't include trend (or key mismatch), we fetch /trend.
    // Also refresh chart if Trend tab is currently active.
    // =========================
    if ($("#trendFlag") && ($("#trendFlag").textContent === "--" || $("#trendFlag").textContent === "")) {
      const t = await loadPreferenceTrend();
      if (t?.flag) $("#trendFlag").textContent = t.flag;
    } else {
      // If Trend tab is open, still keep chart updated
      const activeTab = document.querySelector(".ae-tab.active");
      if (activeTab?.dataset?.tab === "trend") {
        await loadPreferenceTrend();
      }
    }

    $("#lastUpdatedText").textContent=new Date().toLocaleString();
    $("#dataHealthText").textContent="Data loaded";
  }

  /* =========================
     INIT
  ========================= */
  document.addEventListener("DOMContentLoaded",()=>{
    initTabs();

    document.getElementById("viewGroupedBtn")?.addEventListener("click",()=>{
      anomalyViewMode="grouped";
      loadAll();
    });

    document.getElementById("viewRawBtn")?.addEventListener("click",()=>{
      anomalyViewMode="raw";
      loadAll();
    });

    $("#applyFiltersBtn").onclick=loadAll;
    loadAll();
  });

})();
