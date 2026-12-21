  "use strict";

  const STATE = {
    status: null,
    stats: null,
    areaStandard: "NEN 2580",
    donutMode: "area",
    barMode: "ffe",
    statsTab: "space",
    cleanData: null,
    pubPrefixDoc: false,
    lastCaptureB64: null,
    lastCaptureMeta: "",
    lastView: "Current",
    lastRenderMode: "Current",
    lastStatusAt: 0,
    sheetRows: [],
    sheetIfExists: "skip",
    existingSheets: [],
    existingEdits: {},
    titleBlockStyles: [],
    logs: []
  };

  const STD_SIZES_MM = {
    "A0": [1189, 841],
    "A1": [841, 594],
    "A2": [594, 420],
    "A3": [420, 297],
    "A4": [297, 210],
    "ARCH C": [609.6, 457.2],
    "ARCH D": [914.4, 609.6],
    "ARCH E": [1219.2, 914.4]
  };

  const CHART_PALETTE_LIGHT = [
    "#111111", "#2E2E34", "#52525B", "#71717A", "#9E9EA6", "#3D3D44", "#66666E", "#B4B4BC"
  ];
  const CHART_PALETTE_DARK = [
    "#F5F5F7", "#D4D4DC", "#B0B0BC", "#8E8E9A", "#6E6E7A", "#E4E4EC", "#C2C2CE", "#9A9AA6"
  ];
  function isDarkTheme() {
    return document.documentElement.getAttribute("data-theme") === "dark";
  }
  function getChartPalette() {
    return isDarkTheme() ? CHART_PALETTE_DARK : CHART_PALETTE_LIGHT;
  }

  function $(id) { return document.getElementById(id); }

  function escapeHtml(val) {
    return String(val == null ? "" : val)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.remove("show"), 2600);
  }

  function addLog(msg) {
    const ts = new Date().toLocaleTimeString([], { hour12: false });
    STATE.logs.unshift("[" + ts + "] " + msg);
    if (STATE.logs.length > 80) STATE.logs.pop();
    $("activityLog").textContent = STATE.logs.join("\n");
    if (typeof persistUserLog === "function") persistUserLog(msg);
  }

  // Per-launch token the server embeds in this page; every /api/* call must send it.
  const PANEL_TOKEN = (document.querySelector('meta[name="vw-panel-token"]') || {}).content || "";

  async function api(path, opts) {
    const o = Object.assign({}, opts || {});
    o.headers = Object.assign({ "X-VW-Panel-Token": PANEL_TOKEN }, o.headers || {});
    let res;
    try {
      res = await fetch(path, o);
    } catch (err) {
      return { ok: false, error: { code: "network_error", message: "Could not reach Control Panel server: " + String(err) } };
    }
    const text = await res.text();
    let data = null;
    try {
      data = text ? JSON.parse(text) : {};
    } catch (_) {
      data = null;
    }
    if (!data || typeof data !== "object") {
      return {
        ok: false,
        error: {
          code: "http_" + res.status,
          message: "Server returned HTTP " + res.status + (text ? ": " + text.slice(0, 180) : "")
        }
      };
    }
    if (!res.ok && data.ok !== false) {
      return {
        ok: false,
        error: {
          code: "http_" + res.status,
          message: (data.error && data.error.message) || ("HTTP " + res.status)
        }
      };
    }
    return data;
  }

  async function postJson(path, body) {
    return api(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {})
    });
  }

  async function withBusy(btn, busyLabel, fn) {
    if (!btn) return fn();
    if (btn.disabled) return null;
    const origText = btn.textContent;
    btn.disabled = true;
    if (busyLabel) btn.textContent = busyLabel;
    try {
      return await fn();
    } finally {
      btn.disabled = false;
      if (busyLabel) btn.textContent = origText;
    }
  }

  // ---- Confidence Badge & Expandable Provenance ----
  function confBadge(conf) {
    const c = String(conf || "unavailable").toLowerCase();
    const map = {
      high: ["badge-high", "High"],
      medium: ["badge-medium", "Med"],
      low: ["badge-low", "Low"],
      unavailable: ["badge-unavailable", "Needs Data"]
    };
    const pair = map[c] || map.unavailable;
    return '<span class="badge ' + pair[0] + '">' + pair[1] + '</span>';
  }

  function provDetails(metric) {
    if (!metric || typeof metric !== "object") return "";
    return (
      '<details class="prov"><summary>Provenance</summary><div class="prov-body">' +
      '<div><strong>Source:</strong> ' + escapeHtml(metric.source || "—") + '</div>' +
      '<div><strong>Method:</strong> ' + escapeHtml(metric.method || "—") + '</div>' +
      '<div><strong>Exclusions:</strong> ' + escapeHtml(metric.exclusions || "None") + '</div>' +
      '<div><strong>Model:</strong> ' + escapeHtml(metric.model_version || "—") + '</div>' +
      '<div><strong>Timestamp:</strong> ' + escapeHtml(metric.timestamp || "—") + '</div>' +
      '</div></details>'
    );
  }

  function fmtNum(v, decimals) {
    if (v == null || Number.isNaN(Number(v))) return "Needs Data";
    const n = Number(v);
    return decimals != null ? n.toFixed(decimals) : String(n);
  }

  function metricValStr(m, suffix, decimals) {
    if (!m || m.value == null) return "Needs Data";
    const base = typeof m.value === "number" ? fmtNum(m.value, decimals) : escapeHtml(m.value);
    return base + (suffix ? " " + escapeHtml(suffix) : "");
  }

  // ---- Theme (Light / Studio Dark) & Interface Mode (Simple / BIM) ----
  const THEME_KEY = "vw_mcp_theme_v1";
  const TAB_KEY = "vw_mcp_tab_v1";
  const UI_MODE_KEY = "vw_mcp_ui_mode_v1";
  const SIMPLE_SECTIONS = new Set(["statistics", "health", "viewport", "planning", "clean", "schedules"]);

  function applyTheme(theme) {
    const dark = theme === "dark";
    document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
    const btn = $("btnThemeToggle");
    if (btn) btn.textContent = dark ? "Light" : "Dark";
    try { window.localStorage.setItem(THEME_KEY, dark ? "dark" : "light"); } catch (_) {}
    if (STATE && STATE.stats) {
      try { renderDonutChart(); renderBarChart(); } catch (_) {}
    }
    if (typeof renderHealthTrend === "function" && typeof HL !== "undefined" && HL && HL.history) {
      try { renderHealthTrend(); } catch (_) {}
    }
    if (typeof renderAdDiagram === "function") {
      try { renderAdDiagram(); } catch (_) {}
    }
  }

  (function initTheme() {
    let saved = "light";
    try { saved = window.localStorage.getItem(THEME_KEY) || "light"; } catch (_) {}
    applyTheme(saved);
  })();

  $("btnThemeToggle").addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
    applyTheme(cur === "dark" ? "light" : "dark");
  });

  function getUiMode() {
    return document.documentElement.getAttribute("data-ui-mode") === "simple" ? "simple" : "bim";
  }

  function applyUiMode(mode, opts) {
    const m = mode === "simple" ? "simple" : "bim";
    document.documentElement.setAttribute("data-ui-mode", m);
    const seg = $("uiModeSeg");
    if (seg) {
      seg.querySelectorAll("button[data-ui-mode]").forEach(b => {
        const active = b.dataset.uiMode === m;
        b.classList.toggle("active", active);
        b.setAttribute("aria-selected", active ? "true" : "false");
      });
    }
    try { window.localStorage.setItem(UI_MODE_KEY, m); } catch (_) {}
    if (m === "simple" && !(opts && opts.skipSwitch)) {
      const activeNav = document.querySelector(".nav-item.active");
      const curSec = activeNav ? activeNav.dataset.section : "statistics";
      if (!SIMPLE_SECTIONS.has(curSec)) {
        switchSection("statistics");
      }
    }
  }

  if ($("uiModeSeg")) {
    $("uiModeSeg").addEventListener("click", (e) => {
      const btn = e.target.closest("button[data-ui-mode]");
      if (!btn) return;
      applyUiMode(btn.dataset.uiMode);
      showToast(btn.dataset.uiMode === "simple" ? "Switched to Simple interface" : "Switched to full BIM interface");
    });
  }

  (function initUiMode() {
    let saved = "bim";
    try { saved = window.localStorage.getItem(UI_MODE_KEY) || "bim"; } catch (_) {}
    applyUiMode(saved, { skipSwitch: true });
  })();

  // ---- Navigation & URL Hash Persistence ----
  function switchSection(sec, opts) {
    const target = document.getElementById("sec-" + sec) ? sec : "statistics";
    if (getUiMode() === "simple" && !SIMPLE_SECTIONS.has(target)) {
      if (opts && opts.skipHash) {
        // On boot restore in Simple mode, keep Simple mode and land on Statistics
        return switchSection("statistics", opts);
      }
      applyUiMode("bim", { skipSwitch: true });
    }
    document.querySelectorAll(".nav-item").forEach(b => b.classList.toggle("active", b.dataset.section === target));
    document.querySelectorAll(".section-view").forEach(s => s.classList.toggle("active", s.id === "sec-" + target));
    try { window.localStorage.setItem(TAB_KEY, target); } catch (_) {}
    if (!opts || !opts.skipHash) {
      try { if (window.location.hash !== "#" + target) window.history.replaceState(null, "", "#" + target); } catch (_) {}
    }
    if (target === "drawing" && typeof loadAutoDimContext === "function" && !AD.loaded) {
      loadAutoDimContext(true);
    }
    if (target === "drawing" && typeof loadAutoTagContext === "function" && !AT.loaded) {
      loadAutoTagContext(true);
    }
    if (target === "planning" && typeof loadPlan === "function" && !PLAN.data) {
      loadPlan();
    }
    if (target === "dataqa" && typeof runRecordQa === "function" && !QA.data) {
      runRecordQa("");
    }
    if (target === "schedules" && typeof restoreScheduleDraftIfNeeded === "function") {
      restoreScheduleDraftIfNeeded().then(() => { if (typeof renderSchedules === "function") renderSchedules(); });
    }
  }

  function switchVpSubTab(tab) {
    const t = tab || "sheets";
    const seg = $("vpSubTabSeg");
    if (seg) seg.querySelectorAll("button[data-vptab]").forEach(b => b.classList.toggle("active", b.dataset.vptab === t));
    document.querySelectorAll(".vp-subpane").forEach(p => p.classList.toggle("hidden", p.dataset.vpPane !== t));
  }
  if ($("vpSubTabSeg")) {
    $("vpSubTabSeg").addEventListener("click", (e) => {
      const btn = e.target.closest("button[data-vptab]");
      if (btn) switchVpSubTab(btn.dataset.vptab);
    });
  }

  $("sidebarNav").addEventListener("click", (e) => {
    const btn = e.target.closest(".nav-item");
    if (!btn) return;
    switchSection(btn.dataset.section);
  });

  $("topLayerSel").addEventListener("change", async () => {
    const layer = $("topLayerSel").value;
    if (!layer) return;
    const res = await postJson("/api/layer/show", { layer: layer, select_all: false, fit: true });
    if (res.ok) {
      if (STATE.status && STATE.status.layers_info) STATE.status.layers_info.active_layer = layer;
      if ($("vcActiveLayer")) $("vcActiveLayer").value = layer;
      showToast("Active layer: " + layer);
      addLog("Switched active layer -> " + layer);
    } else {
      showToast((res.error && res.error.message) || "Layer switch failed");
    }
  });

  $("btnTopCapture").addEventListener("click", () => {
    switchSection("viewport");
    withBusy($("btnTopCapture"), "…", () => captureViewport(false));
  });

  // ---- Bridge Status ----
  async function loadStatus(quiet) {
    STATE.lastStatusAt = Date.now();
    try {
      const data = await api("/api/status");
      STATE.status = data;
      const dot = $("connDot");
      const topDot = $("topConnDot");
      const lbl = $("connLabel");
      if (data.connected) {
        dot.className = "dot ok";
        if (topDot) topDot.className = "dot ok";
        lbl.textContent = "Connected";
        const hi = data.host_info || {};
        const docName = hi.doc_name || "Untitled.vwx";
        const layers = (data.layers_info && data.layers_info.layers) || [];
        const sheets = layers.filter(l => (l.layer_type || l.type) === "sheet");
        const designs = layers.filter(l => (l.layer_type || l.type) !== "sheet");
        const tbbStyles = (data.layers_info && data.layers_info.title_block_styles) || [];
        const activeLayer = (data.layers_info && data.layers_info.active_layer) || "";
        const savedViews = (data.saved_views && data.saved_views.views) || [];
        const classes = (data.classes_info && data.classes_info.classes) || [];
        $("statusDocName").textContent = docName;
        if ($("topDocName")) $("topDocName").textContent = docName;
        $("statusMeta").textContent = designs.length + " DL · " + sheets.length + " SL · " + classes.length + " cls";
        populateSheets(sheets);
        populateDesignLayers(designs);
        populateActiveLayerSwitcher(designs, sheets, activeLayer);
        if ($("topLayerSel") && $("vcActiveLayer")) {
          $("topLayerSel").innerHTML = $("vcActiveLayer").innerHTML;
          if (activeLayer) $("topLayerSel").value = activeLayer;
        }
        populateSavedViews(savedViews);
        populateTitleBlockStyles(tbbStyles);
        applyAutoUpdateUi(data.auto_update);
        if (typeof onDocStatusUpdated === "function") onDocStatusUpdated(docName, sheets);
        if (!quiet) addLog("Synced bridge: " + docName);
      } else {
        dot.className = "dot err";
        if (topDot) topDot.className = "dot err";
        lbl.textContent = "Disconnected";
        $("statusDocName").textContent = data.error || (data.error && data.error.message) || "Vectorworks offline";
        if ($("topDocName")) $("topDocName").textContent = "Offline";
        $("statusMeta").textContent = data.hint || "Start Vectorworks 2026";
      }
    } catch (err) {
      $("connDot").className = "dot err";
      if ($("topConnDot")) $("topConnDot").className = "dot err";
      $("connLabel").textContent = "Offline";
      $("statusDocName").textContent = "Control Panel API error";
      if ($("topDocName")) $("topDocName").textContent = "Offline";
      $("statusMeta").textContent = String(err);
    }
  }

  function sheetMetaText(s) {
    const parts = [];
    if (s.page_size && s.page_size !== "Custom") {
      parts.push(s.page_size + (s.orientation === "portrait" ? " P" : ""));
    } else if (s.page_width_mm && s.page_height_mm) {
      parts.push(Math.round(s.page_width_mm) + "×" + Math.round(s.page_height_mm) + "mm");
    }
    if (s.dpi) parts.push(s.dpi + " DPI");
    if (typeof s.viewport_count === "number") parts.push(s.viewport_count + " VP" + (s.viewport_count === 1 ? "" : "s"));
    return parts.join(" · ");
  }

  function sheetOptionLabel(s) {
    const title = s.sheet_title ? (" — " + s.sheet_title) : "";
    const meta = sheetMetaText(s);
    return s.name + title + (meta ? " (" + meta + ")" : "");
  }

  function populateSheets(sheets) {
    const valid = sheets.filter(s => s && s.name);
    const list = $("pubSheetList");
    const prevChecked = new Set(Array.from(document.querySelectorAll(".pub-chk:checked")).map(c => c.value));
    const hadPrev = document.querySelectorAll(".pub-chk").length > 0;
    if (!valid.length) {
      list.innerHTML = '<div class="muted">No sheet layers detected in this document.</div>';
    } else {
      list.innerHTML = valid.map((s, i) => {
        const nm = s.name;
        const checked = hadPrev ? prevChecked.has(nm) : (i === 0);
        const titleTxt = s.sheet_title ? (' — ' + escapeHtml(s.sheet_title)) : '';
        const metaTxt = sheetMetaText(s);
        return (
          '<label class="sheet-item">' +
          '<input type="checkbox" class="pub-chk" value="' + escapeHtml(nm) + '" ' + (checked ? "checked" : "") + '>' +
          '<span class="sheet-item-body">' +
            '<span class="sheet-item-title">' + escapeHtml(nm) + titleTxt + '</span>' +
            (metaTxt ? '<span class="sheet-meta-line">' + escapeHtml(metaTxt) + '</span>' : '') +
          '</span></label>'
        );
      }).join("");
    }
    updatePubCount();

    const optHtml = valid.map(s => '<option value="' + escapeHtml(s.name) + '">' + escapeHtml(sheetOptionLabel(s)) + '</option>').join("");
    const prevCv = $("cvSheet").value;
    const prevAud = $("auditSheetSel").value;
    const prevAu = $("auSheet").value;
    const prevVl = $("vlSheet") ? $("vlSheet").value : "";
    const prevCad = $("cadDwgLayer") ? $("cadDwgLayer").value : "";
    $("cvSheet").innerHTML = optHtml || '<option value="">No sheet layers</option>';
    $("auditSheetSel").innerHTML = optHtml || '<option value="">No sheet layers</option>';
    $("auSheet").innerHTML = '<option value="">All Sheet Layers</option>' + optHtml;
    if ($("vlSheet")) $("vlSheet").innerHTML = optHtml || '<option value="">No sheet layers</option>';
    if ($("cadDwgLayer")) $("cadDwgLayer").innerHTML = '<option value="">All visible design layers</option>' + optHtml;
    const nameSet = new Set(valid.map(s => s.name));
    if (prevCv && nameSet.has(prevCv)) $("cvSheet").value = prevCv;
    if (prevAud && nameSet.has(prevAud)) $("auditSheetSel").value = prevAud;
    if (prevAu && nameSet.has(prevAu)) $("auSheet").value = prevAu;
    if (prevCad && nameSet.has(prevCad) && $("cadDwgLayer")) $("cadDwgLayer").value = prevCad;
    if ($("vlSheet")) {
      if (prevVl && nameSet.has(prevVl)) {
        $("vlSheet").value = prevVl;
      } else {
        const withVps = valid.find(s => typeof s.viewport_count === "number" && s.viewport_count > 0);
        if (withVps) $("vlSheet").value = withVps.name;
      }
      if ($("vlSheet").value) loadSheetViewports($("vlSheet").value, true);
    }

    STATE.existingSheets = valid;
    STATE.existingEdits = {};
    renderExistingSheets();
  }

  function populateActiveLayerSwitcher(designs, sheets, activeLayer) {
    const sel = $("vcActiveLayer");
    if (!sel) return;
    const parts = [];
    if (designs.length) {
      parts.push('<optgroup label="Design Layers">' +
        designs.map(d => '<option value="' + escapeHtml(d.name) + '">' + escapeHtml(d.name) + '</option>').join("") +
        '</optgroup>');
    }
    if (sheets.length) {
      parts.push('<optgroup label="Sheet Layers">' +
        sheets.map(s => '<option value="' + escapeHtml(s.name) + '">' + escapeHtml(sheetOptionLabel(s)) + '</option>').join("") +
        '</optgroup>');
    }
    sel.innerHTML = parts.join("") || '<option value="">No layers</option>';
    if (activeLayer) sel.value = activeLayer;
    const txtSel = $("txtLayer");
    if (txtSel) {
      const prevT = txtSel.value;
      const allL = designs.concat(sheets).map(l => l.name).filter(Boolean);
      txtSel.innerHTML = '<option value="">All non-reserved layers</option>' +
        allL.map(nm => '<option value="' + escapeHtml(nm) + '">' + escapeHtml(nm) + '</option>').join("");
      if (prevT && allL.includes(prevT)) txtSel.value = prevT;
    }
  }

  function populateSavedViews(views) {
    const host = $("vcSavedViews");
    if (!host) return;
    if (!views || !views.length) {
      host.innerHTML = '<span class="muted" style="font-size:12px;">No saved views in this document</span>';
      return;
    }
    host.innerHTML = views.map(v => {
      const nm = typeof v === "string" ? v : (v && v.name) || "";
      if (!nm) return "";
      return '<button type="button" class="btn btn-sm" data-saved-view="' + escapeHtml(nm) + '">' + escapeHtml(nm) + '</button>';
    }).join("");
  }

  function populateTitleBlockStyles(styles) {
    STATE.titleBlockStyles = Array.isArray(styles) ? styles : [];
    const sel = $("csTitleBlock");
    if (!sel) return;
    const prev = sel.value;
    const opts = ['<option value="">None</option>'].concat(
      STATE.titleBlockStyles.map(st =>
        '<option value="' + escapeHtml(st) + '">' + escapeHtml(st.trim() || st) + '</option>'
      )
    );
    sel.innerHTML = opts.join("");
    if (prev && STATE.titleBlockStyles.includes(prev)) {
      sel.value = prev;
    }
  }

  function populateDesignLayers(designs) {
    const names = designs.map(d => d && d.name).filter(Boolean);
    function renderInto(hostId, cls) {
      const host = $(hostId);
      if (!host) return;
      const prev = new Set(Array.from(host.querySelectorAll("." + cls + ":checked")).map(c => c.value));
      if (!names.length) {
        host.innerHTML = '<div class="muted">No design layers detected.</div>';
        return;
      }
      host.innerHTML = names.map(nm =>
        '<label class="layer-pick-item" title="' + escapeHtml(nm) + '">' +
        '<input type="checkbox" class="' + cls + '" value="' + escapeHtml(nm) + '"' + (prev.has(nm) ? " checked" : "") + '>' +
        '<span>' + escapeHtml(nm) + '</span></label>'
      ).join("");
    }
    renderInto("cvDesignLayers", "cv-layer-chk");
    renderInto("csVpLayers", "cs-vp-layer-chk");
  }

  function updatePubCount() {
    const cnt = document.querySelectorAll(".pub-chk:checked").length;
    $("pubCountBadge").textContent = cnt + " selected";
  }

  // ---- Statistics Engine ----
  function statsPayload() {
    const fte = $("inPlannedFte").value.trim();
    const gfa = $("inGfaOverride").value.trim();
    const label = $("inSnapLabel").value.trim();
    const out = { area_standard: STATE.areaStandard };
    if (fte) out.planned_fte = Number(fte);
    if (gfa) out.gross_area_override = Number(gfa);
    if (label) out.label = label;
    return out;
  }

  async function loadStats(saveSnap) {
    const endpoint = saveSnap ? "/api/stats/snapshot" : "/api/stats";
    $("statsAlert").innerHTML = "";
    try {
      const data = await postJson(endpoint, statsPayload());
      if (!data.ok) {
        const msg = (data.error && data.error.message) || "Could not load drawing statistics.";
        $("statsAlert").innerHTML = '<div class="banner warn">' + escapeHtml(msg) + '</div>';
        addLog("Stats error: " + msg);
        return;
      }
      STATE.stats = data;
      renderStats();
      if (saveSnap) {
        showToast("Snapshot saved");
        addLog("Saved stats snapshot for " + (data.doc && data.doc.file));
      } else {
        addLog("Loaded statistics (" + STATE.areaStandard + ")");
      }
    } catch (err) {
      $("statsAlert").innerHTML = '<div class="banner warn">Failed to reach /api/stats: ' + escapeHtml(err) + '</div>';
    }
  }

  function renderStats() {
    const r = STATE.stats;
    if (!r) return;
    const doc = r.doc || {};
    const hl = r.headline || {};
    const sec = r.sections || {};

    $("statsDocSub").textContent =
      (doc.file || "Untitled.vwx") + " · " + (hl.area_standard || STATE.areaStandard) +
      " · " + (doc.design_layers_count || 0) + " design layers · " + (doc.sheet_layers_count || 0) + " sheets";

    // 1. Headline KPI Row (6 Cards)
    const gfaTxt = hl.gfa_m2 && hl.gfa_m2.value != null ? fmtNum(hl.gfa_m2.value, 1) : "—";
    const nuaTxt = hl.nua_m2 && hl.nua_m2.value != null ? fmtNum(hl.nua_m2.value, 1) : "—";
    const ratioTxt = hl.nua_gfa_ratio && hl.nua_gfa_ratio.value != null ? Math.round(hl.nua_gfa_ratio.value * 100) + "%" : "Needs Data";
    const seatsTxt = hl.total_seats && hl.total_seats.value != null ? String(hl.total_seats.value) : "0";
    const m2SeatTxt = hl.m2_per_seat && hl.m2_per_seat.value != null ? fmtNum(hl.m2_per_seat.value, 1) + " m²/seat" : "Needs Data";
    const rmByType = (hl.room_counts_by_type && hl.room_counts_by_type.value) || {};
    const rmTop = Object.entries(rmByType).sort((a, b) => b[1] - a[1]).slice(0, 2).map(kv => kv[1] + " " + kv[0]).join(" · ") || "No spaces";
    const ffePcs = hl.ffe_pieces && hl.ffe_pieces.value != null ? hl.ffe_pieces.value : 0;
    const ffeUniq = hl.unique_products && hl.unique_products.value != null ? hl.unique_products.value : 0;
    const compPct = hl.data_completeness_pct && hl.data_completeness_pct.value != null ? hl.data_completeness_pct.value : 0;
    const vd = sec.version_delta || {};
    const deltaSummary = vd.summary || "No prior snapshot";

    $("headlineKpiGrid").innerHTML = [
      '<div class="kpi-card">' +
        '<div class="kpi-top"><span class="kpi-label">GFA / NUA (' + escapeHtml(hl.area_standard || "") + ')</span>' + confBadge(hl.nua_m2 && hl.nua_m2.confidence) + '</div>' +
        '<div class="kpi-val">' + escapeHtml(gfaTxt) + ' / ' + escapeHtml(nuaTxt) + ' <span style="font-size:12px;font-weight:500;color:var(--muted)">m²</span></div>' +
        '<div class="kpi-sub">Efficiency ratio: ' + escapeHtml(ratioTxt) + '</div>' +
        provDetails(hl.nua_m2) +
      '</div>',

      '<div class="kpi-card">' +
        '<div class="kpi-top"><span class="kpi-label">Seats &amp; Density</span>' + confBadge(hl.total_seats && hl.total_seats.confidence) + '</div>' +
        '<div class="kpi-val">' + escapeHtml(seatsTxt) + ' <span style="font-size:12px;font-weight:500;color:var(--muted)">seats</span></div>' +
        '<div class="kpi-sub">' + escapeHtml(m2SeatTxt) + '</div>' +
        provDetails(hl.total_seats) +
      '</div>',

      '<div class="kpi-card">' +
        '<div class="kpi-top"><span class="kpi-label">Rooms by Type</span>' + confBadge(hl.room_counts_by_type && hl.room_counts_by_type.confidence) + '</div>' +
        '<div class="kpi-val">' + escapeHtml(hl.room_count || 0) + ' <span style="font-size:12px;font-weight:500;color:var(--muted)">rooms</span></div>' +
        '<div class="kpi-sub">' + escapeHtml(rmTop) + '</div>' +
        provDetails(hl.room_counts_by_type) +
      '</div>',

      '<div class="kpi-card">' +
        '<div class="kpi-top"><span class="kpi-label">FF&amp;E Inventory</span>' + confBadge(hl.ffe_pieces && hl.ffe_pieces.confidence) + '</div>' +
        '<div class="kpi-val">' + escapeHtml(ffePcs) + ' <span style="font-size:12px;font-weight:500;color:var(--muted)">/ ' + escapeHtml(ffeUniq) + ' uniq</span></div>' +
        '<div class="kpi-sub">Complexity: ' + escapeHtml(hl.complexity_ratio != null ? hl.complexity_ratio + " pcs/prod" : "—") + '</div>' +
        provDetails(hl.ffe_pieces) +
      '</div>',

      '<div class="kpi-card">' +
        '<div class="kpi-top"><span class="kpi-label">Data Completeness</span>' + confBadge(hl.data_completeness_pct && hl.data_completeness_pct.confidence) + '</div>' +
        '<div class="kpi-val">' + escapeHtml(fmtNum(compPct, 1)) + '%</div>' +
        '<div class="bar-track"><div class="bar-fill" style="width:' + Math.max(0, Math.min(100, Number(compPct) || 0)) + '%"></div></div>' +
        provDetails(hl.data_completeness_pct) +
      '</div>',

      '<div class="kpi-card">' +
        '<div class="kpi-top"><span class="kpi-label">Version Delta</span><span class="badge ' + (vd.has_previous ? "badge-accent" : "badge-neutral") + '">' + escapeHtml(vd.previous_version || "Baseline") + '</span></div>' +
        '<div class="kpi-sub" style="color:var(--ink);font-weight:550;font-size:12px;line-height:1.35;">' + escapeHtml(deltaSummary) + '</div>' +
        '<div class="kpi-sub">' + escapeHtml((vd.history_count || 0) + " snapshots saved") + '</div>' +
      '</div>'
    ].join("");

    renderDonutChart();
    renderBarChart();
    renderStatsDetailTab();
  }

  // ---- Inline Zero-Dependency SVG Donut Chart ----
  function renderDonutChart() {
    const r = STATE.stats;
    if (!r) return;
    const sec = r.sections || {};
    let entries = [];
    let centerLabel = "";
    let unit = "";

    if (STATE.donutMode === "area") {
      $("donutTitle").textContent = "Area by Function";
      $("donutSub").textContent = "Net usable area split across functional zones";
      const abf = (sec.space_and_area && sec.space_and_area.area_by_function && sec.space_and_area.area_by_function.value) || {};
      entries = Object.entries(abf).map(([k, v]) => ({ label: k, value: Number(v.area_m2 || 0) })).filter(x => x.value > 0);
      unit = "m²";
    } else {
      $("donutTitle").textContent = "2D vs 3D Object Split";
      $("donutSub").textContent = "Geometry type composition across design layers";
      const ds = (sec.model_health && sec.model_health.dimension_split && sec.model_health.dimension_split.value) || {};
      const labels = {
        "2d": "2D Geometry",
        "3d": "3D Geometry",
        "hybrid_symbol": "Hybrid Symbols",
        "annotation_text_dim": "Text & Dims",
        "other": "Other"
      };
      entries = Object.entries(ds).map(([k, v]) => ({ label: labels[k] || k, value: Number(v || 0) })).filter(x => x.value > 0);
      unit = "objs";
    }

    const total = entries.reduce((acc, e) => acc + e.value, 0);
    if (!entries.length || total <= 0) {
      $("donutChartHost").innerHTML = '<div class="muted">No data available for this breakdown yet.</div>';
      return;
    }
    centerLabel = STATE.donutMode === "area" ? fmtNum(total, 0) : String(total);

    const size = 176;
    const cx = 88, cy = 88, rad = 64, strokeW = 20;
    const circ = 2 * Math.PI * rad;
    const palette = getChartPalette();
    let offset = 0;
    const segs = entries.map((e, i) => {
      const frac = e.value / total;
      const len = Math.max(0.5, frac * circ);
      const color = palette[i % palette.length];
      const circle =
        '<circle cx="' + cx + '" cy="' + cy + '" r="' + rad + '" fill="none" stroke="' + color + '" ' +
        'stroke-width="' + strokeW + '" stroke-dasharray="' + len.toFixed(2) + ' ' + circ.toFixed(2) + '" ' +
        'stroke-dashoffset="' + (-offset).toFixed(2) + '" transform="rotate(-90 ' + cx + ' ' + cy + ')"/>';
      offset += len;
      return circle;
    }).join("");

    const svg =
      '<svg width="' + size + '" height="' + size + '" viewBox="0 0 ' + size + ' ' + size + '" role="img" aria-label="Donut breakdown">' +
      '<circle cx="' + cx + '" cy="' + cy + '" r="' + rad + '" fill="none" stroke="var(--surface)" stroke-width="' + strokeW + '"/>' +
      segs +
      '<text x="' + cx + '" y="' + (cy - 2) + '" text-anchor="middle" font-family="ui-monospace, monospace" font-size="18" font-weight="650" fill="var(--ink)">' + escapeHtml(centerLabel) + '</text>' +
      '<text x="' + cx + '" y="' + (cy + 16) + '" text-anchor="middle" font-size="11" fill="var(--muted)">' + escapeHtml(unit) + '</text>' +
      '</svg>';

    const legend = entries.slice(0, 8).map((e, i) => {
      const pct = ((e.value / total) * 100).toFixed(1);
      const color = palette[i % palette.length];
      const valDisp = STATE.donutMode === "area" ? fmtNum(e.value, 1) + " m²" : String(e.value);
      return (
        '<div class="legend-row">' +
          '<div class="legend-left"><span class="legend-swatch" style="background:' + color + '"></span><span class="legend-name">' + escapeHtml(e.label) + '</span></div>' +
          '<span class="legend-val">' + escapeHtml(valDisp) + ' (' + pct + '%)</span>' +
        '</div>'
      );
    }).join("");

    $("donutChartHost").innerHTML = '<div class="chart-svg-box">' + svg + '</div><div class="chart-legend">' + legend + '</div>';
  }

  // ---- Inline Zero-Dependency SVG Vertical Bar Chart ----
  function renderBarChart() {
    const r = STATE.stats;
    if (!r) return;
    const sec = r.sections || {};
    let entries = [];
    if (STATE.barMode === "ffe") {
      $("barTitle").textContent = "FF&E by Category";
      $("barSub").textContent = "Placed piece counts by furniture category";
      const byCat = (sec.ffe && sec.ffe.by_category) || {};
      entries = Object.entries(byCat).map(([k, v]) => ({ label: k, value: Number(v || 0) }));
    } else {
      $("barTitle").textContent = "Rooms by Type";
      $("barSub").textContent = "Room count per functional zone";
      const byType = (sec.space_and_area && sec.space_and_area.room_counts_by_type && sec.space_and_area.room_counts_by_type.value) || {};
      entries = Object.entries(byType).map(([k, v]) => ({ label: k, value: Number(v || 0) }));
    }
    entries = entries.filter(e => e.value > 0).sort((a, b) => b.value - a.value).slice(0, 7);
    if (!entries.length) {
      $("barChartHost").innerHTML = '<div class="muted">No items detected for this chart yet.</div>';
      return;
    }

    const w = 460, h = 210, padL = 22, padR = 12, padT = 26, padB = 38;
    const plotW = w - padL - padR;
    const plotH = h - padT - padB;
    const maxV = Math.max(...entries.map(e => e.value), 1);
    const slotW = plotW / entries.length;
    const barW = Math.min(44, Math.max(18, slotW * 0.56));

    const dark = isDarkTheme();
    const grid = [0.25, 0.5, 0.75, 1.0].map(f => {
      const y = (padT + plotH * (1 - f)).toFixed(1);
      return '<line x1="' + padL + '" y1="' + y + '" x2="' + (w - padR) + '" y2="' + y + '" stroke="var(--border)" stroke-width="1"/>';
    }).join("");

    const bars = entries.map((e, i) => {
      const bh = Math.max(4, (e.value / maxV) * plotH);
      const x = padL + i * slotW + (slotW - barW) / 2;
      const y = padT + plotH - bh;
      const fill = dark
        ? (i === 0 ? "#F5F5F7" : (i === 1 ? "#CFCFD8" : "#9696A4"))
        : (i === 0 ? "#111111" : (i === 1 ? "#2E2E34" : "#71717A"));
      const shortLbl = e.label.length > 11 ? e.label.slice(0, 10) + "…" : e.label;
      return (
        '<rect x="' + x.toFixed(1) + '" y="' + y.toFixed(1) + '" width="' + barW.toFixed(1) + '" height="' + bh.toFixed(1) + '" rx="5" fill="' + fill + '"/>' +
        '<text x="' + (x + barW / 2).toFixed(1) + '" y="' + (y - 6).toFixed(1) + '" text-anchor="middle" font-family="ui-monospace, monospace" font-size="11" font-weight="600" fill="var(--ink)">' + escapeHtml(e.value) + '</text>' +
        '<text x="' + (x + barW / 2).toFixed(1) + '" y="' + (h - 14) + '" text-anchor="middle" font-size="10.5" fill="var(--muted)">' + escapeHtml(shortLbl) + '</text>'
      );
    }).join("");

    const svg =
      '<svg width="100%" viewBox="0 0 ' + w + ' ' + h + '" style="max-height:215px" role="img" aria-label="Category bar chart">' +
      grid +
      '<line x1="' + padL + '" y1="' + (padT + plotH) + '" x2="' + (w - padR) + '" y2="' + (padT + plotH) + '" stroke="var(--border-strong)" stroke-width="1"/>' +
      bars +
      '</svg>';
    $("barChartHost").innerHTML = svg;
  }

  // ---- Metric Tile Helper for Detail Tabs ----
  function metricTile(label, metric, displayOverride) {
    const valText = displayOverride !== undefined
      ? displayOverride
      : metricValStr(metric, metric && metric.unit && metric.unit !== "ratio" ? metric.unit : "");
    return (
      '<div class="metric-tile">' +
        '<div class="kpi-top"><span class="kpi-label">' + escapeHtml(label) + '</span>' + confBadge(metric && metric.confidence) + '</div>' +
        '<div class="metric-tile-val">' + escapeHtml(valText) + '</div>' +
        provDetails(metric) +
      '</div>'
    );
  }

  function kvRows(obj, unitSuffix) {
    const entries = Object.entries(obj || {});
    if (!entries.length) return '<tr><td colspan="2" class="muted">No records detected</td></tr>';
    return entries.map(([k, v]) =>
      '<tr><td>' + escapeHtml(k) + '</td><td class="num">' + escapeHtml(v) + (unitSuffix ? " " + escapeHtml(unitSuffix) : "") + '</td></tr>'
    ).join("");
  }

  // ---- 8-Tab Detail Switcher ----
  function renderStatsDetailTab() {
    const r = STATE.stats;
    if (!r) return;
    const sec = r.sections || {};
    const host = $("statsTabContent");
    const t = STATE.statsTab;

    if (t === "space") {
      const sa = sec.space_and_area || {};
      const rooms = sa.rooms || [];
      const roomRows = rooms.length
        ? rooms.map(rm =>
            '<tr>' +
              '<td><strong>' + escapeHtml(rm.label) + '</strong></td>' +
              '<td>' + escapeHtml(rm.level || "—") + '</td>' +
              '<td><span class="badge badge-neutral">' + escapeHtml(rm.function) + '</span></td>' +
              '<td class="num">' + escapeHtml(fmtNum(rm.area_m2, 2)) + ' m²</td>' +
              '<td class="num">' + escapeHtml(rm.ceiling_height_m != null ? fmtNum(rm.ceiling_height_m, 2) + " m" : "—") + '</td>' +
              '<td class="num">' + escapeHtml(rm.volume_m3 != null ? fmtNum(rm.volume_m3, 1) + " m³" : "—") + '</td>' +
              '<td>' + escapeHtml(rm.source_type || "—") + '</td>' +
            '</tr>'
          ).join("")
        : '<tr><td colspan="7" class="muted">No Space PIOs or area polygons detected.</td></tr>';

      host.innerHTML =
        '<div class="banner">' + escapeHtml(sa.area_standard_note || ("Standard: " + (sa.area_standard || ""))) + '</div>' +
        '<div class="metric-grid">' +
          metricTile("Gross Floor Area (GFA)", sa.gfa_m2) +
          metricTile("Net Usable Area (NUA)", sa.nua_m2) +
          metricTile("NUA / GFA Efficiency", sa.nua_gfa_ratio, sa.nua_gfa_ratio && sa.nua_gfa_ratio.value != null ? (sa.nua_gfa_ratio.value * 100).toFixed(1) + "%" : "Needs Data") +
        '</div>' +
        '<div class="tbl-wrap"><table class="studio-tbl"><thead><tr>' +
          '<th>Room</th><th>Level</th><th>Function</th><th>Area</th><th>Height</th><th>Volume</th><th>Source</th>' +
        '</tr></thead><tbody>' + roomRows + '</tbody></table></div>';
      return;
    }

    if (t === "capacity") {
      const cap = sec.capacity_and_density || {};
      const wr = cap.workplace_ratios || {};
      const sbt = (cap.seats_by_type && cap.seats_by_type.value) || {};
      host.innerHTML =
        '<div class="metric-grid">' +
          metricTile("Total Planned Seats", cap.total_seats) +
          metricTile("Area per Seat", cap.m2_per_seat) +
          metricTile("Area per Planned FTE", cap.m2_per_fte) +
          metricTile("Seats per Meeting Room", wr.seats_per_meeting_room) +
          metricTile("Phone Booths / 100 Seats", wr.phone_booths_per_100) +
          metricTile("Desk-Sharing Ratio", wr.desk_sharing_ratio) +
          metricTile("Code Occupant Load (Statutory)", cap.code_occupant_load) +
        '</div>' +
        '<div class="tbl-wrap"><table class="studio-tbl"><thead><tr><th>Seat Type</th><th>Count</th></tr></thead><tbody>' +
        kvRows(sbt, "seats") + '</tbody></table></div>';
      return;
    }

    if (t === "ffe") {
      const ffe = sec.ffe || {};
      const prods = ffe.products || [];
      const flags = ffe.room_completeness_flags || [];
      const flagsHtml = flags.length
        ? '<div class="banner warn"><strong>Room Completeness Flags:</strong> ' + flags.map(f => escapeHtml(f.room + " — " + f.issue)).join(" · ") + '</div>'
        : "";
      const prodRows = prods.length
        ? prods.slice(0, 40).map(p =>
            '<tr><td><strong>' + escapeHtml(p.product) + '</strong></td>' +
            '<td>' + escapeHtml(p.category) + '</td>' +
            '<td class="num">' + escapeHtml(p.count) + '</td>' +
            '<td>' + escapeHtml(p.manufacturer || "—") + '</td>' +
            '<td class="mono">' + escapeHtml(p.product_id || "—") + '</td>' +
            '<td class="num">' + escapeHtml(p.unit_price != null ? fmtNum(p.unit_price, 2) : "—") + '</td></tr>'
          ).join("")
        : '<tr><td colspan="6" class="muted">No FF&amp;E items detected.</td></tr>';

      host.innerHTML =
        flagsHtml +
        '<div class="metric-grid">' +
          metricTile("Total Pieces", ffe.total_pieces) +
          metricTile("Unique Products", ffe.unique_products) +
          metricTile("Complexity Ratio", ffe.complexity_ratio) +
          metricTile("Furniture Density", ffe.furniture_per_m2) +
          metricTile("Total Priced Cost", ffe.total_cost) +
          metricTile("Status Breakdown", ffe.status_breakdown, ffe.status_breakdown && ffe.status_breakdown.value ? JSON.stringify(ffe.status_breakdown.value) : "Needs Data") +
        '</div>' +
        '<div class="tbl-wrap"><table class="studio-tbl"><thead><tr>' +
          '<th>Product</th><th>Category</th><th>Qty</th><th>Manufacturer</th><th>Product ID</th><th>Unit Price</th>' +
        '</tr></thead><tbody>' + prodRows + '</tbody></table></div>';
      return;
    }

    if (t === "finishes") {
      const fin = sec.finishes_partitions_openings || {};
      const parts = (fin.partition_lengths_m && fin.partition_lengths_m.value) || {};
      const doors = (fin.doors_by_type && fin.doors_by_type.value) || {};
      const fAreas = (fin.finish_areas_m2 && fin.finish_areas_m2.value) || {};
      const finFlat = {};
      ["floor", "wall", "ceiling"].forEach(k => {
        Object.entries(fAreas[k] || {}).forEach(([name, area]) => { finFlat[k + ": " + name] = area; });
      });
      host.innerHTML =
        '<div class="metric-grid">' +
          metricTile("Total Wall Area", fin.wall_area_m2) +
          metricTile("Skirting / Trim Length", fin.skirting_trim_length_m) +
          metricTile("Glazing Area", fin.glazing_area_m2) +
        '</div>' +
        '<div class="grid-3">' +
          '<div class="tbl-wrap"><table class="studio-tbl"><thead><tr><th>Partition Type</th><th>Length (m)</th></tr></thead><tbody>' + kvRows(parts, "m") + '</tbody></table></div>' +
          '<div class="tbl-wrap"><table class="studio-tbl"><thead><tr><th>Door Type</th><th>Count</th></tr></thead><tbody>' + kvRows(doors, "") + '</tbody></table></div>' +
          '<div class="tbl-wrap"><table class="studio-tbl"><thead><tr><th>Surface Finish</th><th>Area (m²)</th></tr></thead><tbody>' + kvRows(finFlat, "m²") + '</tbody></table></div>' +
        '</div>';
      return;
    }

    if (t === "mep") {
      const mep = sec.lighting_power_data || {};
      const lums = mep.luminaires_by_type || {};
      const outlets = (mep.outlets_by_kind && mep.outlets_by_kind.value) || {};
      host.innerHTML =
        '<div class="metric-grid">' +
          metricTile("Luminaires", mep.luminaire_count) +
          metricTile("Lighting Power Density", mep.lighting_w_per_m2) +
          metricTile("Outlets per Seat", mep.outlets_per_seat) +
          metricTile("Illuminance Records", mep.illuminance, mep.illuminance && mep.illuminance.value ? mep.illuminance.value.length + " readings" : "Needs Data") +
        '</div>' +
        '<div class="grid-2">' +
          '<div class="tbl-wrap"><table class="studio-tbl"><thead><tr><th>Luminaire Type</th><th>Count</th></tr></thead><tbody>' + kvRows(lums, "") + '</tbody></table></div>' +
          '<div class="tbl-wrap"><table class="studio-tbl"><thead><tr><th>Outlet Kind</th><th>Count</th></tr></thead><tbody>' + kvRows(outlets, "pts") + '</tbody></table></div>' +
        '</div>';
      return;
    }

    if (t === "sustainability") {
      const sus = sec.sustainability || {};
      const rvn = (sus.reused_vs_new && sus.reused_vs_new.value) || {};
      const rvnText = rvn.reused_pct != null ? (rvn.reused + " reused / " + rvn.new + " new (" + rvn.reused_pct + "%)") : "Needs Data";
      host.innerHTML =
        '<div class="metric-grid">' +
          metricTile("Embodied Carbon (Total)", sus.gwp_total_kg_co2e) +
          metricTile("Embodied Carbon / m²", sus.gwp_per_m2) +
          metricTile("EPD Coverage", sus.epd_coverage_pct) +
          metricTile("Certified Materials %", sus.certification_pct) +
          metricTile("Reused vs New", sus.reused_vs_new, rvnText) +
        '</div>';
      return;
    }

    if (t === "health") {
      const mh = sec.model_health || {};
      const gs = mh.geometry_sanity || {};
      const hy = mh.hygiene || {};
      const fsize = hy.file_size_bytes != null ? (hy.file_size_bytes / (1024 * 1024)).toFixed(2) + " MB" : "—";
      host.innerHTML =
        '<div class="banner row" style="justify-content:space-between;">' +
          '<span>Want full rule-by-rule findings, schedule completeness &amp; one-click zoom to objects?</span>' +
          '<button class="btn btn-sm btn-primary" type="button" id="btnJumpHealth">Open Full Model Health Check →</button>' +
        '</div>' +
        '<div class="metric-grid">' +
          metricTile("Data Completeness", mh.data_completeness_pct) +
          metricTile("Non-Default Class %", mh.non_default_class_pct) +
          metricTile("FF&E Product ID %", mh.product_id_pct) +
          metricTile("Finish Tagged %", mh.finish_tagged_pct) +
        '</div>' +
        '<div class="grid-2">' +
          '<div class="tbl-wrap"><table class="studio-tbl"><thead><tr><th>Geometry Sanity Check</th><th>Value</th></tr></thead><tbody>' +
            '<tr><td>Unnamed rooms</td><td class="num">' + escapeHtml(mh.unnamed_rooms || 0) + '</td></tr>' +
            '<tr><td>Zero-area rooms</td><td class="num">' + escapeHtml(gs.zero_area_rooms || 0) + '</td></tr>' +
            '<tr><td>Overlapping space pairs</td><td class="num">' + escapeHtml((gs.overlapping_spaces || []).length) + '</td></tr>' +
            '<tr><td>FF&amp;E outside any room</td><td class="num">' + escapeHtml(gs.ffe_outside_any_room || 0) + '</td></tr>' +
            '<tr><td>Room sum vs GFA gap</td><td class="num">' + escapeHtml(gs.room_sum_vs_gfa_gap_m2 != null ? gs.room_sum_vs_gfa_gap_m2 + " m²" : "—") + '</td></tr>' +
            '<tr><td>Duplicate room numbers</td><td class="num">' + escapeHtml((mh.duplicate_room_numbers || []).join(", ") || "None") + '</td></tr>' +
          '</tbody></table></div>' +
          '<div class="tbl-wrap"><table class="studio-tbl"><thead><tr><th>Model Hygiene</th><th>Value</th></tr></thead><tbody>' +
            '<tr><td>Total layer objects</td><td class="num">' + escapeHtml(hy.total_objects || 0) + '</td></tr>' +
            '<tr><td>Objects on None class</td><td class="num">' + escapeHtml(mh.default_class_objects || 0) + '</td></tr>' +
            '<tr><td>File size</td><td class="num">' + escapeHtml(fsize) + '</td></tr>' +
            '<tr><td>Symbols (used / defined)</td><td class="num">' + escapeHtml((hy.used_symbols_count || 0) + " / " + (hy.defined_symbols_count || 0)) + '</td></tr>' +
            '<tr><td>Unused symbols</td><td class="num">' + escapeHtml(hy.unused_symbols_count || 0) + '</td></tr>' +
            '<tr><td>Non-standard classes</td><td class="num">' + escapeHtml(hy.non_standard_classes_count || 0) + '</td></tr>' +
          '</tbody></table></div>' +
        '</div>';
      return;
    }

    if (t === "history") {
      const vd = sec.version_delta || {};
      const hist = (vd.history || []).slice().reverse();
      const rows = hist.length
        ? hist.map(s => {
            const h = s.headline || {};
            return (
              '<tr>' +
                '<td><strong>' + escapeHtml(s.label || ("v" + s.version)) + '</strong></td>' +
                '<td class="mono">' + escapeHtml(s.timestamp || "—") + '</td>' +
                '<td class="num">' + escapeHtml(h.gfa_m2 != null ? h.gfa_m2 + " m²" : "—") + '</td>' +
                '<td class="num">' + escapeHtml(h.nua_m2 != null ? h.nua_m2 + " m²" : "—") + '</td>' +
                '<td class="num">' + escapeHtml(h.total_seats != null ? h.total_seats : "—") + '</td>' +
                '<td class="num">' + escapeHtml(h.room_count != null ? h.room_count : "—") + '</td>' +
                '<td class="num">' + escapeHtml(h.ffe_pieces != null ? h.ffe_pieces : "—") + '</td>' +
                '<td class="num">' + escapeHtml(h.completeness_pct != null ? h.completeness_pct + "%" : "—") + '</td>' +
              '</tr>'
            );
          }).join("")
        : '<tr><td colspan="8" class="muted">No snapshots saved for this document yet. Click <strong>Save Snapshot</strong> above to record a baseline.</td></tr>';

      host.innerHTML =
        '<div class="banner ' + (vd.has_previous ? "ok" : "") + '"><strong>Latest Delta:</strong> ' + escapeHtml(vd.summary || "No prior snapshot") + '</div>' +
        '<div class="tbl-wrap"><table class="studio-tbl"><thead><tr>' +
          '<th>Version</th><th>Timestamp</th><th>GFA</th><th>NUA</th><th>Seats</th><th>Rooms</th><th>FF&amp;E</th><th>Complete</th>' +
        '</tr></thead><tbody>' + rows + '</tbody></table></div>';
    }
  }

  // ---- Statistics Event Bindings ----
  $("areaStdSeg").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-std]");
    if (!btn) return;
    STATE.areaStandard = btn.dataset.std;
    $("areaStdSeg").querySelectorAll("button").forEach(b => b.classList.toggle("active", b === btn));
    loadStats(false);
  });

  $("donutModeSeg").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-mode]");
    if (!btn) return;
    STATE.donutMode = btn.dataset.mode;
    $("donutModeSeg").querySelectorAll("button").forEach(b => b.classList.toggle("active", b === btn));
    renderDonutChart();
  });

  $("barModeSeg").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-mode]");
    if (!btn) return;
    STATE.barMode = btn.dataset.mode;
    $("barModeSeg").querySelectorAll("button").forEach(b => b.classList.toggle("active", b === btn));
    renderBarChart();
  });

  $("statsTabSeg").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-tab]");
    if (!btn) return;
    STATE.statsTab = btn.dataset.tab;
    $("statsTabSeg").querySelectorAll("button").forEach(b => b.classList.toggle("active", b === btn));
    renderStatsDetailTab();
  });

  $("statsTabContent").addEventListener("click", (e) => {
    if (e.target && e.target.id === "btnJumpHealth") switchSection("health");
  });

  $("btnStatsRefresh").addEventListener("click", () => withBusy($("btnStatsRefresh"), "Loading…", async () => {
    await loadStats(false);
    if (STATE.stats) $("btnStatsRefresh").textContent = "Refresh";
  }));
  $("btnStatsSnapshot").addEventListener("click", () => withBusy($("btnStatsSnapshot"), "Saving…", () => loadStats(true)));
  $("btnStatsCopyNote").addEventListener("click", async () => {
    const txt = (STATE.stats && STATE.stats.markdown_summary) || "";
    if (!txt) { showToast("Load statistics first"); return; }
    try {
      await navigator.clipboard.writeText(txt);
      showToast("Markdown summary copied");
    } catch (_) {
      showToast("Copy blocked by browser");
    }
  });

  // ---- Viewport & Camera + RFI Capture & Export ----
  const RFI_STORAGE_KEY = "vw_mcp_rfi_v1";

  function loadRfiPrefs() {
    try {
      const raw = window.localStorage.getItem(RFI_STORAGE_KEY);
      if (!raw) return;
      const p = JSON.parse(raw);
      if (p && typeof p === "object") {
        if (p.rfi_id) $("rfiId").value = p.rfi_id;
        if (typeof p.title === "string") $("rfiTitle").value = p.title;
        if (typeof p.note === "string") $("rfiNote").value = p.note;
        if (p.output_dir) $("rfiOutDir").value = p.output_dir;
        if (typeof p.stamp_png === "boolean") $("rfiStampPng").checked = p.stamp_png;
        if (typeof p.save_md === "boolean") $("rfiSaveMd").checked = p.save_md;
      }
    } catch (_) {}
  }

  function saveRfiPrefs() {
    try {
      window.localStorage.setItem(RFI_STORAGE_KEY, JSON.stringify({
        rfi_id: $("rfiId").value.trim() || "RFI-001",
        title: $("rfiTitle").value,
        note: $("rfiNote").value,
        output_dir: $("rfiOutDir").value.trim() || "~/Desktop/VW_RFIs",
        stamp_png: $("rfiStampPng").checked,
        save_md: $("rfiSaveMd").checked
      }));
    } catch (_) {}
  }

  function incrementRfiId(currentId) {
    const s = String(currentId || "RFI-001").trim();
    const m = s.match(/^(.*?)(\d+)$/);
    if (!m) return s + "-002";
    const prefix = m[1];
    const digits = m[2];
    const next = String(parseInt(digits, 10) + 1).padStart(digits.length, "0");
    return prefix + next;
  }

  function wrapCanvasText(ctx, text, maxWidth) {
    const lines = [];
    const paragraphs = String(text || "").split(/\r?\n/);
    for (let pi = 0; pi < paragraphs.length; pi++) {
      const para = paragraphs[pi].trim();
      if (!para) {
        if (lines.length) lines.push("");
        continue;
      }
      const words = para.split(/\s+/);
      let line = "";
      for (let wi = 0; wi < words.length; wi++) {
        const test = line ? (line + " " + words[wi]) : words[wi];
        if (ctx.measureText(test).width > maxWidth && line) {
          lines.push(line);
          line = words[wi];
        } else {
          line = test;
        }
      }
      if (line) lines.push(line);
    }
    return lines;
  }

  function stampRfiOnPng(rawB64, meta) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => {
        try {
          const w = Math.max(img.naturalWidth || img.width || 800, 320);
          const h = Math.max(img.naturalHeight || img.height || 600, 240);
          const padX = Math.max(20, Math.round(w * 0.025));
          const padY = 18;
          const titleSize = Math.max(15, Math.min(22, Math.round(w * 0.016)));
          const metaSize = Math.max(11, Math.min(14, Math.round(w * 0.011)));
          const noteSize = Math.max(13, Math.min(16, Math.round(w * 0.0125)));
          const noteLineH = Math.round(noteSize * 1.45);

          const measureCanvas = document.createElement("canvas");
          const mctx = measureCanvas.getContext("2d");
          mctx.font = noteSize + 'px -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", sans-serif';
          const noteLines = meta.note ? wrapCanvasText(mctx, meta.note, w - padX * 2) : [];

          const headerBlockH = titleSize + 8 + metaSize + 10;
          const noteBlockH = noteLines.length ? (noteLines.length * noteLineH + 8) : 0;
          const footerH = padY * 2 + headerBlockH + noteBlockH;

          const canvas = document.createElement("canvas");
          canvas.width = w;
          canvas.height = h + footerH;
          const ctx = canvas.getContext("2d");

          // Draw original viewport capture
          ctx.drawImage(img, 0, 0, w, h);

          // Architectural crisp white footer strip + coral accent top rule
          ctx.fillStyle = "#FFFFFF";
          ctx.fillRect(0, h, w, footerH);
          ctx.fillStyle = "#111111";
          ctx.fillRect(0, h, w, 3);

          // Row 1: RFI ID + Title (left) & Timestamp (right)
          let y = h + padY + titleSize;
          const headLeft = meta.title ? (meta.rfi_id + "  ·  " + meta.title) : meta.rfi_id;
          ctx.fillStyle = "#18181B";
          ctx.font = "600 " + titleSize + 'px -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", sans-serif';
          ctx.textAlign = "left";
          ctx.fillText(headLeft, padX, y, w - padX * 2 - 180);

          ctx.fillStyle = "#71717A";
          ctx.font = "500 " + metaSize + "px ui-monospace, SFMono-Regular, Menlo, monospace";
          ctx.textAlign = "right";
          ctx.fillText(meta.timestamp, w - padX, y);

          // Row 2: Document / Layer / View / Render metadata
          y += metaSize + 8;
          ctx.textAlign = "left";
          ctx.fillStyle = "#71717A";
          ctx.font = "500 " + metaSize + "px ui-monospace, SFMono-Regular, Menlo, monospace";
          const metaLine =
            "Doc: " + meta.doc_name +
            "  ·  Layer: " + meta.active_layer +
            "  ·  View: " + meta.view +
            "  ·  Render: " + meta.render_mode;
          ctx.fillText(metaLine, padX, y, w - padX * 2);

          // Subtle separator before wrapped note
          if (noteLines.length) {
            y += 10;
            ctx.fillStyle = "#EAEAE7";
            ctx.fillRect(padX, y, w - padX * 2, 1);
            y += noteSize + 10;
            ctx.fillStyle = "#27272A";
            ctx.font = "400 " + noteSize + 'px -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", sans-serif';
            for (let i = 0; i < noteLines.length; i++) {
              ctx.fillText(noteLines[i], padX, y);
              y += noteLineH;
            }
          }

          const dataUrl = canvas.toDataURL("image/png");
          const idx = dataUrl.indexOf(",");
          resolve(idx >= 0 ? dataUrl.slice(idx + 1) : dataUrl);
        } catch (err) {
          reject(err);
        }
      };
      img.onerror = () => reject(new Error("Could not decode PNG for RFI stamping"));
      img.src = "data:image/png;base64," + rawB64;
    });
  }

  // ---- Interactive RFI Markup Overlay ----
  const MARKUP = {
    tool: "none",
    color: "#111111",
    sizeScale: 1,
    strokes: [],
    active: null,
    history: []
  };

  function updateMarkupBtns() {
    const n = MARKUP.strokes.length;
    $("btnMarkupUndo").disabled = n === 0;
    $("btnMarkupClear").disabled = n === 0;
    const c = $("rfiMarkupCanvas");
    if (c) c.classList.toggle("drawing", MARKUP.tool !== "none");
    const capSaveBtn = $("btnRfiCaptureAndSave");
    if (capSaveBtn && !capSaveBtn.disabled) {
      capSaveBtn.textContent = n > 0
        ? ("Save Marked-Up RFI (" + n + ")")
        : "Capture & Save RFI";
    }
  }

  function drawStroke(ctx, s, w, h) {
    ctx.save();
    ctx.strokeStyle = s.color || "#111111";
    ctx.fillStyle = s.color || "#111111";
    const mul = Number(s.sizeScale || 1);
    const lw = Math.max(2, Math.min(14, Math.round(Math.min(w, h) * 0.005 * mul)));
    ctx.lineWidth = lw;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";

    if (s.tool === "free" && s.pts && s.pts.length >= 1) {
      if (s.pts.length === 1) {
        ctx.beginPath();
        ctx.arc(s.pts[0][0] * w, s.pts[0][1] * h, lw / 2, 0, Math.PI * 2);
        ctx.fill();
      } else {
        ctx.beginPath();
        ctx.moveTo(s.pts[0][0] * w, s.pts[0][1] * h);
        for (let i = 1; i < s.pts.length; i++) ctx.lineTo(s.pts[i][0] * w, s.pts[i][1] * h);
        ctx.stroke();
      }
    } else if (s.tool === "box") {
      const x1 = s.x1 * w, y1 = s.y1 * h, x2 = s.x2 * w, y2 = s.y2 * h;
      ctx.strokeRect(Math.min(x1, x2), Math.min(y1, y2), Math.abs(x2 - x1), Math.abs(y2 - y1));
    } else if (s.tool === "circle") {
      const cx = ((s.x1 + s.x2) / 2) * w, cy = ((s.y1 + s.y2) / 2) * h;
      const rx = Math.abs(s.x2 - s.x1) * w / 2, ry = Math.abs(s.y2 - s.y1) * h / 2;
      ctx.beginPath();
      ctx.ellipse(cx, cy, Math.max(1, rx), Math.max(1, ry), 0, 0, Math.PI * 2);
      ctx.stroke();
    } else if (s.tool === "arrow") {
      const x1 = s.x1 * w, y1 = s.y1 * h, x2 = s.x2 * w, y2 = s.y2 * h;
      const angle = Math.atan2(y2 - y1, x2 - x1);
      const head = Math.max(12, lw * 4.2);
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x2, y2);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(x2, y2);
      ctx.lineTo(x2 - head * Math.cos(angle - Math.PI / 6), y2 - head * Math.sin(angle - Math.PI / 6));
      ctx.lineTo(x2 - head * Math.cos(angle + Math.PI / 6), y2 - head * Math.sin(angle + Math.PI / 6));
      ctx.closePath();
      ctx.fill();
    } else if (s.tool === "text" && s.text) {
      const x = s.x * w, y = s.y * h;
      const fs = Math.max(14, Math.min(34, Math.round(Math.min(w, h) * 0.022 * mul)));
      ctx.font = "600 " + fs + 'px -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", sans-serif';
      const padX = Math.round(fs * 0.55);
      const padY = Math.round(fs * 0.35);
      const tw = ctx.measureText(s.text).width;
      const bx = Math.max(4, Math.min(w - tw - padX * 2 - 4, x - tw / 2 - padX));
      const by = Math.max(4, Math.min(h - fs - padY * 2 - 4, y - fs / 2 - padY));
      const bw = tw + padX * 2;
      const bh = fs + padY * 2;
      ctx.fillStyle = s.color || "#111111";
      ctx.beginPath();
      if (ctx.roundRect) ctx.roundRect(bx, by, bw, bh, 6);
      else ctx.rect(bx, by, bw, bh);
      ctx.fill();
      ctx.fillStyle = "#FFFFFF";
      ctx.textBaseline = "middle";
      ctx.textAlign = "left";
      ctx.fillText(s.text, bx + padX, by + bh / 2);
    }
    ctx.restore();
  }

  function redrawMarkupOverlay() {
    const canvas = $("rfiMarkupCanvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    MARKUP.strokes.forEach(s => drawStroke(ctx, s, canvas.width, canvas.height));
    if (MARKUP.active) drawStroke(ctx, MARKUP.active, canvas.width, canvas.height);
    updateMarkupBtns();
  }

  function mountViewportPreview(b64, resetMarkup) {
    if (resetMarkup) MARKUP.strokes = [];
    MARKUP.active = null;
    $("vpStage").innerHTML =
      '<div class="vp-canvas-wrap">' +
        '<img id="vpPreviewImg" src="data:image/png;base64,' + escapeHtml(b64) + '" alt="Vectorworks viewport" draggable="false">' +
        '<canvas id="rfiMarkupCanvas" class="vp-markup-canvas' + (MARKUP.tool !== "none" ? " drawing" : "") + '"></canvas>' +
      '</div>';
    const img = $("vpPreviewImg");
    const canvas = $("rfiMarkupCanvas");
    const syncSize = () => {
      canvas.width = img.naturalWidth || img.clientWidth || 800;
      canvas.height = img.naturalHeight || img.clientHeight || 600;
      redrawMarkupOverlay();
    };
    if (img.complete && img.naturalWidth) syncSize();
    else img.onload = syncSize;

    const relPt = (ev) => {
      const rect = canvas.getBoundingClientRect();
      return [
        Math.max(0, Math.min(1, (ev.clientX - rect.left) / Math.max(1, rect.width))),
        Math.max(0, Math.min(1, (ev.clientY - rect.top) / Math.max(1, rect.height)))
      ];
    };
    canvas.addEventListener("pointerdown", (ev) => {
      if (MARKUP.tool === "none") return;
      ev.preventDefault();
      const [x, y] = relPt(ev);
      if (MARKUP.tool === "text") {
        const txt = window.prompt("Callout text label:", "CHECK CLEARANCE");
        if (txt && txt.trim()) {
          MARKUP.strokes.push({ tool: "text", color: MARKUP.color, sizeScale: MARKUP.sizeScale, x: x, y: y, text: txt.trim() });
          redrawMarkupOverlay();
        }
        return;
      }
      try { canvas.setPointerCapture(ev.pointerId); } catch (_) {}
      if (MARKUP.tool === "free") {
        MARKUP.active = { tool: "free", color: MARKUP.color, sizeScale: MARKUP.sizeScale, pts: [[x, y]] };
      } else {
        MARKUP.active = { tool: MARKUP.tool, color: MARKUP.color, sizeScale: MARKUP.sizeScale, x1: x, y1: y, x2: x, y2: y };
      }
      redrawMarkupOverlay();
    });
    canvas.addEventListener("pointermove", (ev) => {
      if (!MARKUP.active) return;
      const [x, y] = relPt(ev);
      if (MARKUP.active.tool === "free") MARKUP.active.pts.push([x, y]);
      else { MARKUP.active.x2 = x; MARKUP.active.y2 = y; }
      redrawMarkupOverlay();
    });
    const finishStroke = () => {
      if (!MARKUP.active) return;
      MARKUP.strokes.push(MARKUP.active);
      MARKUP.active = null;
      redrawMarkupOverlay();
    };
    canvas.addEventListener("pointerup", finishStroke);
    canvas.addEventListener("pointercancel", finishStroke);
    canvas.addEventListener("lostpointercapture", finishStroke);
    updateMarkupBtns();
  }

  function compositeMarkupOnPng(rawB64, strokes) {
    if (!strokes || !strokes.length) return Promise.resolve(rawB64);
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => {
        try {
          const w = img.naturalWidth || img.width || 800;
          const h = img.naturalHeight || img.height || 600;
          const c = document.createElement("canvas");
          c.width = w;
          c.height = h;
          const ctx = c.getContext("2d");
          ctx.drawImage(img, 0, 0, w, h);
          strokes.forEach(s => drawStroke(ctx, s, w, h));
          const url = c.toDataURL("image/png");
          const idx = url.indexOf(",");
          resolve(idx >= 0 ? url.slice(idx + 1) : url);
        } catch (err) { reject(err); }
      };
      img.onerror = () => reject(new Error("Could not decode PNG for markup"));
      img.src = "data:image/png;base64," + rawB64;
    });
  }

  $("markupToolSeg").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-tool]");
    if (!btn) return;
    MARKUP.tool = btn.dataset.tool;
    $("markupToolSeg").querySelectorAll("button").forEach(b => b.classList.toggle("active", b === btn));
    updateMarkupBtns();
  });
  if ($("markupSizeSeg")) {
    $("markupSizeSeg").addEventListener("click", (e) => {
      const btn = e.target.closest("button[data-size]");
      if (!btn) return;
      MARKUP.sizeScale = Number(btn.dataset.size) || 1;
      $("markupSizeSeg").querySelectorAll("button").forEach(b => b.classList.toggle("active", b === btn));
    });
  }
  const _markupColorInp = $("markupColorInput");
  if (_markupColorInp) {
    try {
      const savedCol = localStorage.getItem("vw_rfi_markup_color");
      if (savedCol && /^#[0-9a-fA-F]{6}$/.test(savedCol)) {
        _markupColorInp.value = savedCol;
        MARKUP.color = savedCol;
        if ($("markupColorHex")) $("markupColorHex").textContent = savedCol.toUpperCase();
      }
    } catch (_) {}
    const _applyMarkupColor = () => {
      const c = (_markupColorInp.value || "#111111").toUpperCase();
      MARKUP.color = c;
      if ($("markupColorHex")) $("markupColorHex").textContent = c;
      try { localStorage.setItem("vw_rfi_markup_color", c); } catch (_) {}
    };
    _markupColorInp.addEventListener("input", _applyMarkupColor);
    _markupColorInp.addEventListener("change", _applyMarkupColor);
  }
  $("btnMarkupUndo").addEventListener("click", () => { MARKUP.strokes.pop(); redrawMarkupOverlay(); });
  $("btnMarkupClear").addEventListener("click", () => { MARKUP.strokes = []; redrawMarkupOverlay(); });

  async function captureViewport(updateVps) {
    $("vpPreviewMeta").textContent = "Capturing from Vectorworks…";
    const data = await postJson("/api/capture", { update_viewports: !!updateVps });
    if (!data.ok) {
      $("vpPreviewMeta").textContent = (data.error && data.error.message) || "Capture failed";
      return null;
    }
    if (data.base64) {
      STATE.lastCaptureB64 = data.base64;
      STATE.lastCaptureMeta = (data.width || "?") + " × " + (data.height || "?") + " px · " + (data.path || "memory");
      mountViewportPreview(data.base64, true);
      $("vpPreviewMeta").textContent = STATE.lastCaptureMeta;
      addLog("Captured viewport PNG");
      return data.base64;
    }
    return null;
  }

  async function exportRfi(captureFresh) {
    saveRfiPrefs();
    let base64Png = STATE.lastCaptureB64;
    // Never wipe markups the user already drew on the current capture when clicking Capture & Save RFI.
    const hasMarkups = MARKUP.strokes.length > 0 && !!base64Png;
    const shouldRecapture = captureFresh && !hasMarkups;
    if (shouldRecapture) {
      $("rfiResultHost").innerHTML = '<div class="banner">Capturing fresh viewport from Vectorworks…</div>';
      base64Png = await captureViewport(false);
    }
    if (!base64Png) {
      const msg = captureFresh ? "Viewport capture failed — is Vectorworks 2026 running?" : "No capture loaded yet — click Capture & Save RFI or Capture Now first.";
      $("rfiResultHost").innerHTML = '<div class="banner warn">' + escapeHtml(msg) + '</div>';
      return;
    }

    const rfiId = $("rfiId").value.trim() || "RFI-001";
    const title = $("rfiTitle").value.trim();
    const note = $("rfiNote").value.trim();
    const outDir = $("rfiOutDir").value.trim() || "~/Desktop/VW_RFIs";
    const stampPng = $("rfiStampPng").checked;
    const saveMd = $("rfiSaveMd").checked;

    const hi = (STATE.status && STATE.status.host_info) || {};
    const li = (STATE.status && STATE.status.layers_info) || {};
    const docName = hi.doc_name || "Untitled.vwx";
    const activeLayer = li.active_layer || "—";
    const nowStr = new Date().toLocaleString([], { hour12: false });

    const strokesToBake = MARKUP.strokes.slice();
    let finalB64 = base64Png;
    if (strokesToBake.length) {
      try {
        finalB64 = await compositeMarkupOnPng(finalB64, strokesToBake);
      } catch (err) {
        $("rfiResultHost").innerHTML = '<div class="banner warn">Markup compositing failed: ' + escapeHtml(err) + '</div>';
        return;
      }
    }
    if (stampPng) {
      try {
        finalB64 = await stampRfiOnPng(finalB64, {
          rfi_id: rfiId,
          title: title,
          note: note,
          doc_name: docName,
          active_layer: activeLayer,
          view: STATE.lastView,
          render_mode: STATE.lastRenderMode,
          timestamp: nowStr
        });
      } catch (err) {
        $("rfiResultHost").innerHTML = '<div class="banner warn">Canvas stamping failed: ' + escapeHtml(err) + '</div>';
        return;
      }
    }

    $("rfiResultHost").innerHTML = '<div class="banner">Saving RFI to ' + escapeHtml(outDir) + '…</div>';
    const res = await postJson("/api/rfi/export", {
      png_base64: finalB64,
      rfi_id: rfiId,
      title: title,
      note: note,
      output_dir: outDir,
      doc_name: docName,
      active_layer: activeLayer,
      view: STATE.lastView,
      render_mode: STATE.lastRenderMode,
      save_markdown: saveMd
    });

    if (!res.ok) {
      $("rfiResultHost").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "RFI export failed") + '</div>';
      addLog("RFI export failed: " + rfiId);
      return;
    }

    const kb = res.png_size_bytes ? (res.png_size_bytes / 1024).toFixed(1) + " KB" : "—";
    const mkNote = strokesToBake.length ? (" · " + strokesToBake.length + " markup(s) included") : "";
    $("rfiResultHost").innerHTML =
      '<div class="banner ok" style="display:flex;gap:14px;align-items:flex-start;flex-wrap:wrap;">' +
        '<div style="flex:1;min-width:220px;">' +
          '<div><strong>Saved ' + escapeHtml(res.rfi_id) + '</strong> (' + escapeHtml(kb) + escapeHtml(mkNote) + ')</div>' +
          '<div class="mono" style="font-size:11.5px;margin-top:4px;">PNG: ' + escapeHtml(res.png_path) + '</div>' +
          (res.md_path ? '<div class="mono" style="font-size:11.5px;">MD:  ' + escapeHtml(res.md_path) + '</div>' : '') +
        '</div>' +
        '<img src="data:image/png;base64,' + escapeHtml(finalB64) + '" alt="Saved RFI preview" style="max-width:220px;max-height:140px;border-radius:6px;border:1px solid var(--border);background:#fff;">' +
      '</div>';

    // Record in session RFI history strip (last 5)
    MARKUP.history.unshift({ id: res.rfi_id, title: title || "", b64: finalB64, markups: strokesToBake.length });
    if (MARKUP.history.length > 5) MARKUP.history.pop();
    if ($("rfiHistoryHost")) {
      $("rfiHistoryHost").innerHTML =
        '<div class="lbl mt-12">Session RFI History (' + MARKUP.history.length + ')</div>' +
        '<div class="rfi-history-strip">' +
          MARKUP.history.map(item =>
            '<div class="rfi-hist-item">' +
              '<img src="data:image/png;base64,' + escapeHtml(item.b64) + '" alt="' + escapeHtml(item.id) + '">' +
              '<div class="mono" style="font-weight:600;">' + escapeHtml(item.id) + '</div>' +
              '<div class="muted" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">' + escapeHtml(item.title || (item.markups ? (item.markups + " markup(s)") : "Saved")) + '</div>' +
            '</div>'
          ).join("") +
        '</div>';
    }

    // Auto-increment RFI ID for next capture
    $("rfiId").value = incrementRfiId(rfiId);
    saveRfiPrefs();
    updateMarkupBtns();
    showToast("Saved " + res.rfi_id);
    addLog("Exported RFI " + res.rfi_id + " -> " + res.filename);
  }

  ["rfiId", "rfiTitle", "rfiNote", "rfiOutDir", "rfiStampPng", "rfiSaveMd"].forEach(id => {
    $(id).addEventListener("change", saveRfiPrefs);
    $(id).addEventListener("input", saveRfiPrefs);
  });
  loadRfiPrefs();

  $("btnRfiCaptureAndSave").addEventListener("click", async () => {
    await withBusy($("btnRfiCaptureAndSave"), "Saving…", () => exportRfi(true));
    updateMarkupBtns();
  });
  $("btnRfiSaveCurrent").addEventListener("click", async () => {
    await withBusy($("btnRfiSaveCurrent"), "Saving…", () => exportRfi(false));
    updateMarkupBtns();
  });

  $("btnCaptureNow").addEventListener("click", () => withBusy($("btnCaptureNow"), "Capturing…", () => captureViewport(false)));
  $("btnCaptureWithVp").addEventListener("click", () => withBusy($("btnCaptureWithVp"), "Updating…", () => captureViewport(true)));

  async function switchActiveLayer(andCapture) {
    const layer = $("vcActiveLayer").value;
    if (!layer) { showToast("Select a layer first"); return; }
    const res = await postJson("/api/layer/show", { layer: layer, select_all: false, fit: true });
    if (!res.ok) {
      showToast((res.error && res.error.message) || "Layer switch failed");
      return;
    }
    if (STATE.status && STATE.status.layers_info) STATE.status.layers_info.active_layer = layer;
    showToast("Layer: " + layer);
    addLog("Switched active layer -> " + layer);
    if (andCapture) await captureViewport(false);
  }

  $("btnVcSwitchLayer").addEventListener("click", () => withBusy($("btnVcSwitchLayer"), "Switching…", () => switchActiveLayer(false)));
  $("btnVcSwitchCapture").addEventListener("click", () => withBusy($("btnVcSwitchCapture"), "Capturing…", () => switchActiveLayer(true)));

  $("vcSavedViews").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-saved-view]");
    if (!btn) return;
    const name = btn.dataset.savedView;
    withBusy(btn, "…", async () => {
      const res = await postJson("/api/saved-view", { name: name });
      if (!res.ok) {
        showToast((res.error && res.error.message) || "Could not restore saved view");
        return;
      }
      showToast("Saved View: " + name);
      addLog("Restored saved view: " + name);
      await loadStatus(true);
    });
  });
  $("btnFitObjects").addEventListener("click", () => withBusy($("btnFitObjects"), "Fitting…", async () => {
    const res = await postJson("/api/view", { fit_to_objects: true });
    showToast(res.ok ? "Fit to Objects" : "Fit failed");
    addLog("Fit to Objects");
  }));

  $("viewSeg").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-view]");
    if (!btn) return;
    $("viewSeg").querySelectorAll("button").forEach(b => b.classList.toggle("active", b === btn));
    STATE.lastView = btn.textContent || btn.dataset.view;
    const res = await postJson("/api/view", { view: btn.dataset.view, fit_to_objects: true });
    showToast(res.ok ? "View: " + btn.textContent : "View change failed");
    addLog("Set view: " + btn.dataset.view);
  });

  $("renderSeg").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-render]");
    if (!btn) return;
    $("renderSeg").querySelectorAll("button").forEach(b => b.classList.toggle("active", b === btn));
    STATE.lastRenderMode = btn.textContent || btn.dataset.render;
    const res = await postJson("/api/view", { render_mode: btn.dataset.render });
    showToast(res.ok ? "Render: " + btn.textContent : "Render mode failed");
    addLog("Set render mode: " + btn.dataset.render);
  });

  // ---- Publish Sheets ----
  const PUB_STORAGE_KEY = "vw_mcp_pub_v1";

  function loadPubPrefs() {
    try {
      const raw = window.localStorage.getItem(PUB_STORAGE_KEY);
      if (!raw) return;
      const p = JSON.parse(raw);
      if (p && typeof p === "object") {
        if (p.output_dir) $("pubOutDir").value = p.output_dir;
        if (typeof p.prefix_doc === "boolean") {
          STATE.pubPrefixDoc = p.prefix_doc;
          $("pubPrefixSeg").querySelectorAll("button").forEach(b =>
            b.classList.toggle("active", (b.dataset.prefix === "1") === STATE.pubPrefixDoc)
          );
        }
        if (typeof p.update_vps === "boolean") $("pubUpdateVps").checked = p.update_vps;
      }
    } catch (_) {}
  }

  function savePubPrefs() {
    try {
      window.localStorage.setItem(PUB_STORAGE_KEY, JSON.stringify({
        output_dir: $("pubOutDir").value.trim() || "~/Desktop/VW_Exports",
        prefix_doc: STATE.pubPrefixDoc,
        update_vps: $("pubUpdateVps").checked
      }));
    } catch (_) {}
  }

  $("pubOutDir").addEventListener("input", savePubPrefs);
  $("pubOutDir").addEventListener("change", savePubPrefs);
  $("pubUpdateVps").addEventListener("change", savePubPrefs);
  loadPubPrefs();

  $("pubSheetList").addEventListener("change", updatePubCount);
  $("btnPubSelectAll").addEventListener("click", () => {
    document.querySelectorAll("#pubSheetList .sheet-item").forEach(lbl => {
      if (!lbl.classList.contains("hidden")) {
        const c = lbl.querySelector(".pub-chk");
        if (c) c.checked = true;
      }
    });
    updatePubCount();
  });
  $("btnPubSelectNone").addEventListener("click", () => {
    document.querySelectorAll(".pub-chk").forEach(c => { c.checked = false; });
    updatePubCount();
  });

  // Sheet search filter & Saved Publish Sets
  $("pubSearch").addEventListener("input", () => {
    const q = $("pubSearch").value.trim().toLowerCase();
    document.querySelectorAll("#pubSheetList .sheet-item").forEach(lbl => {
      const txt = (lbl.textContent || "").toLowerCase();
      lbl.classList.toggle("hidden", !!q && !txt.includes(q));
    });
  });

  const PUB_SETS_KEY = "vw_mcp_pub_sets_v1";
  function loadPubSets() {
    try {
      const raw = window.localStorage.getItem(PUB_SETS_KEY);
      const obj = raw ? JSON.parse(raw) : {};
      return (obj && typeof obj === "object") ? obj : {};
    } catch (_) { return {}; }
  }
  function savePubSets(sets) {
    try { window.localStorage.setItem(PUB_SETS_KEY, JSON.stringify(sets || {})); } catch (_) {}
  }
  function renderPubSets() {
    const sets = loadPubSets();
    const names = Object.keys(sets).sort();
    const prev = $("pubSetSel").value;
    $("pubSetSel").innerHTML = '<option value="">Saved sets…</option>' +
      names.map(nm => '<option value="' + escapeHtml(nm) + '">' + escapeHtml(nm) + ' (' + (sets[nm] || []).length + ')</option>').join("");
    if (prev && sets[prev]) $("pubSetSel").value = prev;
    $("btnPubSetDel").disabled = !$("pubSetSel").value;
  }
  renderPubSets();

  $("pubSetSel").addEventListener("change", () => {
    const name = $("pubSetSel").value;
    $("btnPubSetDel").disabled = !name;
    if (!name) return;
    const sets = loadPubSets();
    const chosen = new Set(sets[name] || []);
    document.querySelectorAll(".pub-chk").forEach(c => { c.checked = chosen.has(c.value); });
    updatePubCount();
    showToast("Applied set: " + name);
  });
  $("btnPubSetSave").addEventListener("click", () => {
    const sheets = Array.from(document.querySelectorAll(".pub-chk:checked")).map(c => c.value);
    if (!sheets.length) { showToast("Select sheets first"); return; }
    const name = window.prompt("Name for this Publish Set (e.g. Client PDF Set):", $("pubSetSel").value || "");
    if (!name || !name.trim()) return;
    const clean = name.trim();
    const sets = loadPubSets();
    sets[clean] = sheets;
    savePubSets(sets);
    renderPubSets();
    $("pubSetSel").value = clean;
    $("btnPubSetDel").disabled = false;
    showToast("Saved set: " + clean);
  });
  $("btnPubSetDel").addEventListener("click", () => {
    const name = $("pubSetSel").value;
    if (!name) return;
    const sets = loadPubSets();
    delete sets[name];
    savePubSets(sets);
    renderPubSets();
    showToast("Deleted set: " + name);
  });

  // ---- CAD / BIM / 3D Export ----
  STATE.cadFormat = "dwg";
  function updateCadExportUi() {
    const f = STATE.cadFormat;
    const isDwg = f === "dwg" || f === "dxf";
    const isStl = f === "stl";
    const isIfc = f === "ifc";
    $("cadDwgVerWrap").classList.toggle("hidden", !isDwg);
    $("cadDwgLayerWrap").classList.toggle("hidden", !isDwg);
    $("cadSelOnlyWrap").classList.toggle("hidden", !isDwg);
    $("cadStlScopeWrap").classList.toggle("hidden", !isStl);
    $("cadStlQualWrap").classList.toggle("hidden", !isStl);
    $("cadIfcNote").classList.toggle("hidden", !isIfc);
    $("btnExportCad").textContent = "Export " + f.toUpperCase();
  }
  updateCadExportUi();

  $("cadFmtSeg").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-fmt]");
    if (!btn) return;
    STATE.cadFormat = btn.dataset.fmt;
    $("cadFmtSeg").querySelectorAll("button").forEach(b => b.classList.toggle("active", b === btn));
    updateCadExportUi();
  });

  $("btnExportCad").addEventListener("click", () => withBusy($("btnExportCad"), "Exporting…", async () => {
    savePubPrefs();
    const fmt = STATE.cadFormat;
    const outDir = $("pubOutDir").value.trim() || "~/Desktop/VW_Exports";
    $("cadResultHost").innerHTML = '<div class="banner">Exporting ' + fmt.toUpperCase() + ' to ' + escapeHtml(outDir) + '…</div>';
    const payload = {
      format: fmt,
      output_dir: outDir,
      filename: $("cadFilename").value.trim() || null
    };
    if (fmt === "dwg" || fmt === "dxf") {
      payload.version = $("cadDwgVersion").value;
      payload.layer = $("cadDwgLayer").value || null;
      payload.selected_only = $("cadSelectedOnly").checked;
    } else if (fmt === "stl") {
      payload.scope = $("cadStlScope").value;
      payload.quality = Number($("cadStlQuality").value || 50);
    }
    const res = await postJson("/api/export/cad", payload);
    if (!res.ok) {
      const msg = (res.error && res.error.message) || "Export failed.";
      const hint = (res.error && res.error.hint) ? (" — " + res.error.hint) : "";
      $("cadResultHost").innerHTML = '<div class="banner warn">' + escapeHtml(msg + hint) + '</div>';
      showToast("Export failed");
      addLog("Export " + fmt.toUpperCase() + " failed: " + msg);
      return;
    }
    const sz = res.size_bytes ? (res.size_bytes >= 1048576 ? (res.size_bytes / 1048576).toFixed(2) + " MB" : (res.size_bytes / 1024).toFixed(1) + " KB") : "—";
    $("cadResultHost").innerHTML =
      '<div class="banner ok"><strong>Exported ' + escapeHtml(res.filename) + '</strong> (' + escapeHtml(sz) + ')<div class="mono" style="font-size:11.5px;margin-top:3px;">' + escapeHtml(res.path) + '</div></div>';
    showToast("Exported " + res.filename);
    addLog("Exported " + fmt.toUpperCase() + ": " + res.filename);
  }));
  $("pubPrefixSeg").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-prefix]");
    if (!btn) return;
    STATE.pubPrefixDoc = btn.dataset.prefix === "1";
    $("pubPrefixSeg").querySelectorAll("button").forEach(b => b.classList.toggle("active", b === btn));
    savePubPrefs();
  });

  $("btnPublishSheets").addEventListener("click", () => withBusy($("btnPublishSheets"), "Publishing…", async () => {
    savePubPrefs();
    const sheets = Array.from(document.querySelectorAll(".pub-chk:checked")).map(c => c.value);
    if (!sheets.length) { showToast("Select at least one sheet"); return; }
    $("pubResultHost").innerHTML = '<div class="banner">Publishing ' + sheets.length + ' sheet(s)…</div>';
    const res = await postJson("/api/publish-sheets", {
      sheets: sheets,
      output_dir: $("pubOutDir").value.trim(),
      prefix_doc: STATE.pubPrefixDoc,
      update_viewports: $("pubUpdateVps").checked
    });
    const rows = (res.published || []).map(it =>
      '<tr><td>' + escapeHtml(it.sheet) + '</td><td class="mono">' + escapeHtml(it.filename || it.path) + '</td>' +
      '<td class="num">' + escapeHtml(it.size_bytes ? (it.size_bytes / 1024).toFixed(1) + " KB" : "—") + '</td>' +
      '<td>' + (it.ok ? '<span class="badge badge-high">OK</span>' : '<span class="badge badge-low">' + escapeHtml(it.error || "Failed") + '</span>') + '</td></tr>'
    ).join("");
    const errSummary = (!res.ok && res.error && res.error.message) ? (" — " + res.error.message) : "";
    $("pubResultHost").innerHTML =
      '<div class="banner ' + (res.ok ? "ok" : "warn") + '">Published ' + escapeHtml(res.succeeded || 0) + ' / ' + sheets.length +
      (res.output_dir ? ' to ' + escapeHtml(res.output_dir) : '') + escapeHtml(errSummary) + '</div>' +
      (rows ? '<div class="tbl-wrap"><table class="studio-tbl"><thead><tr><th>Sheet</th><th>File</th><th>Size</th><th>Status</th></tr></thead><tbody>' + rows + '</tbody></table></div>' : "");
    addLog("Publish sheets: " + (res.succeeded || 0) + " ok, " + (res.failed || 0) + " failed");
  }));

  $("btnPublishDwgs").addEventListener("click", () => withBusy($("btnPublishDwgs"), "Exporting DWGs…", async () => {
    savePubPrefs();
    const sheets = Array.from(document.querySelectorAll(".pub-chk:checked")).map(c => c.value);
    if (!sheets.length) { showToast("Select at least one sheet"); return; }
    $("pubResultHost").innerHTML = '<div class="banner">Exporting ' + sheets.length + ' sheet(s) as DWG…</div>';
    const res = await postJson("/api/publish-dwgs", {
      sheets: sheets,
      output_dir: $("pubOutDir").value.trim(),
      prefix_doc: STATE.pubPrefixDoc,
      version: $("cadDwgVersion").value
    });
    const rows = (res.published || []).map(it =>
      '<tr><td>' + escapeHtml(it.sheet) + '</td><td class="mono">' + escapeHtml(it.filename || it.path) + '</td>' +
      '<td class="num">' + escapeHtml(it.size_bytes ? (it.size_bytes / 1024).toFixed(1) + " KB" : "—") + '</td>' +
      '<td>' + (it.ok ? '<span class="badge badge-high">OK</span>' : '<span class="badge badge-low">' + escapeHtml(it.error || "Failed") + '</span>') + '</td></tr>'
    ).join("");
    $("pubResultHost").innerHTML =
      '<div class="banner ' + (res.ok ? "ok" : "warn") + '">Exported ' + escapeHtml(res.succeeded || 0) + ' / ' + sheets.length + ' DWG(s) to ' + escapeHtml(res.output_dir || "") + '</div>' +
      (rows ? '<div class="tbl-wrap"><table class="studio-tbl"><thead><tr><th>Sheet</th><th>File</th><th>Size</th><th>Status</th></tr></thead><tbody>' + rows + '</tbody></table></div>' : "");
    showToast("Batch DWG: " + (res.succeeded || 0) + " / " + sheets.length);
    addLog("Batch DWG: " + (res.succeeded || 0) + " ok, " + (res.failed || 0) + " failed");
  }));

  // ---- Clean Drawing (D/DOCK) ----
  function buildDdockOptHtml(d) {
    const parts = ['<option value="__skip__">— Skip (Leave As-Is) —</option>'];
    const groups = d.standard_class_groups;
    if (groups && typeof groups === "object" && Object.keys(groups).length) {
      Object.entries(groups).forEach(([grp, subs]) => {
        const opts = (subs || []).map(sub => {
          const full = grp + "-" + sub;
          return '<option value="' + escapeHtml(full) + '">' + escapeHtml(full) + '</option>';
        }).join("");
        parts.push('<optgroup label="' + escapeHtml(grp) + '">' + opts + '</optgroup>');
      });
    } else {
      (d.standard_classes || []).forEach(c => {
        parts.push('<option value="' + escapeHtml(c) + '">' + escapeHtml(c) + '</option>');
      });
    }
    return parts.join("");
  }

  function renderCleanTable() {
    const d = STATE.cleanData;
    if (!d) return;
    const stdOpts = buildDdockOptHtml(d);

    $("cleanSummaryPills").innerHTML =
      '<span class="badge badge-neutral num">' + escapeHtml(d.total_classes || 0) + ' total</span>' +
      '<span class="badge badge-high num">' + escapeHtml(d.existing_standard_count || 0) + ' D/DOCK</span>' +
      '<span class="badge badge-accent num">' + escapeHtml((d.non_standard || []).length) + ' non-standard</span>';

    const items = d.non_standard || [];
    if (!items.length) {
      $("cleanTableBody").innerHTML = '<tr><td colspan="5" class="muted">All classes comply with D/DOCK NL-SfB standards.</td></tr>';
      return;
    }
    $("cleanTableBody").innerHTML = items.map((it, idx) =>
      '<tr>' +
        '<td class="mono"><strong>' + escapeHtml(it.source) + '</strong></td>' +
        '<td class="num">' + escapeHtml(it.layer_count) + ' / ' + escapeHtml(it.symdef_count) + '</td>' +
        '<td>' + confBadge(it.confidence) + '</td>' +
        '<td class="muted">' + escapeHtml(it.reason) + '</td>' +
        '<td><select class="clean-map-sel" data-idx="' + idx + '" data-src="' + escapeHtml(it.source) + '">' + stdOpts + '</select></td>' +
      '</tr>'
    ).join("");
    items.forEach((it, idx) => {
      const sel = document.querySelector('.clean-map-sel[data-idx="' + idx + '"]');
      if (sel) sel.value = it.suggested_target || "__skip__";
    });
  }

  $("btnCleanScan").addEventListener("click", () => withBusy($("btnCleanScan"), "Scanning…", async () => {
    $("cleanResultHost").innerHTML = "";
    const res = await postJson("/api/clean-drawing/analyze", {});
    if (!res.ok) {
      $("cleanResultHost").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Scan failed") + '</div>';
      return;
    }
    STATE.cleanData = res;
    renderCleanTable();
    addLog("D/DOCK scan: " + (res.non_standard || []).length + " non-standard classes");
  }));

  $("btnCleanAutoHigh").addEventListener("click", () => {
    if (!STATE.cleanData) return;
    (STATE.cleanData.non_standard || []).forEach((it, idx) => {
      const sel = document.querySelector('.clean-map-sel[data-idx="' + idx + '"]');
      if (sel) sel.value = it.confidence === "high" ? (it.suggested_target || "__skip__") : "__skip__";
    });
  });
  $("btnCleanReset").addEventListener("click", renderCleanTable);
  $("btnCleanSkipAll").addEventListener("click", () => {
    document.querySelectorAll(".clean-map-sel").forEach(s => { s.value = "__skip__"; });
  });
  $("cleanFilter").addEventListener("input", () => {
    const q = $("cleanFilter").value.trim().toLowerCase();
    document.querySelectorAll("#cleanTableBody tr").forEach(tr => {
      const sel = tr.querySelector(".clean-map-sel");
      if (!sel) return;
      const txt = (tr.textContent || "").toLowerCase() + " " + (sel.value || "").toLowerCase();
      tr.classList.toggle("hidden", !!q && !txt.includes(q));
    });
  });

  async function runCleanDrawing(dryRun) {
    const mapping = {};
    document.querySelectorAll(".clean-map-sel").forEach(sel => {
      if (sel.value && sel.value !== "__skip__") mapping[sel.dataset.src] = sel.value;
    });
    const keys = Object.keys(mapping);
    if (!keys.length) { showToast("No non-skip mappings selected"); return; }
    if (!dryRun && !window.confirm("Apply D/DOCK reclass to " + keys.length + " class(es)? (Single undo step in Vectorworks)")) return;
    const res = await postJson("/api/clean-drawing/run", {
      mapping: mapping,
      dry_run: dryRun,
      ensure_standard_classes: $("cleanEnsureStd").checked,
      enforce_by_class: $("cleanEnforceByClass").checked
    });
    if (!res.ok) {
      $("cleanResultHost").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Cleanup failed") + '</div>';
      return;
    }
    $("cleanResultHost").innerHTML =
      '<div class="banner ok">' + (dryRun ? "Dry-run preview" : "Applied cleanup") + ' for ' + escapeHtml(res.mapped_count) + ' class mapping(s).</div>' +
      '<pre class="code-out">' + escapeHtml(JSON.stringify(res, null, 2)) + '</pre>';
    addLog("Clean drawing (" + (dryRun ? "dry-run" : "applied") + "): " + keys.length + " classes");
  }

  $("btnCleanPreview").addEventListener("click", () => withBusy($("btnCleanPreview"), "Previewing…", () => runCleanDrawing(true)));
  $("btnCleanApply").addEventListener("click", () => withBusy($("btnCleanApply"), "Applying…", () => runCleanDrawing(false)));

  // ---- Find & Replace Text ----
  async function runFindReplace(dryRun, btn) {
    const findStr = $("txtFind").value;
    const replStr = $("txtReplace").value;
    if (!findStr) { showToast("Enter text to find"); return; }
    if (!dryRun && !window.confirm('Replace "' + findStr + '" with "' + replStr + '"? (Single undo step in Vectorworks)')) return;
    return withBusy(btn, dryRun ? "Scanning…" : "Replacing…", async () => {
      const res = await postJson("/api/replace-text", {
        find: findStr,
        replace: replStr,
        layer: $("txtLayer").value || null,
        exact_match: $("txtExact").checked,
        dry_run: dryRun
      });
      if (!res.ok) {
        $("txtResultHost").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Replace text failed") + '</div>';
        return;
      }
      const hits = res.changed != null ? res.changed : (res.replaced || 0);
      const scanned = res.texts_scanned != null ? res.texts_scanned : (res.texts || "?");
      $("txtResultHost").innerHTML =
        '<div class="banner ok"><strong>' + (dryRun ? "Preview:" : "Applied:") + '</strong> ' + escapeHtml(hits) + ' matching text block(s) out of ' + escapeHtml(scanned) + ' scanned.</div>' +
        '<details class="prov"><summary>Details</summary><pre class="code-out mt-12">' + escapeHtml(JSON.stringify(res, null, 2)) + '</pre></details>';
      showToast((dryRun ? "Found " : "Replaced ") + hits + " text block(s)");
      addLog("Replace text (" + (dryRun ? "preview" : "apply") + "): " + hits + " hit(s)");
    });
  }
  $("btnTxtPreview").addEventListener("click", () => runFindReplace(true, $("btnTxtPreview")));
  $("btnTxtApply").addEventListener("click", () => runFindReplace(false, $("btnTxtApply")));

  // ---- Create Sheets (Manual & Excel/CSV Import) ----
  const PAGE_SIZE_OPTIONS = ["A0", "A1", "A2", "A3", "A4", "ARCH C", "ARCH D", "ARCH E", "Custom"];

  function blankSheetRow() {
    return {
      selected: true,
      code: "",
      name: "",
      page_size: "A1",
      page_width_mm: 841,
      page_height_mm: 594,
      orientation: "landscape",
      scale: "",
      dpi: 300
    };
  }

  function updateCsCount() {
    const sel = STATE.sheetRows.filter(r => r.selected).length;
    const total = STATE.sheetRows.length;
    $("csCountBadge").textContent = sel + " of " + total + " sheet" + (total === 1 ? "" : "s") + " selected";
    $("csCheckAll").checked = total > 0 && sel === total;
  }

  function renderSheetRows() {
    const tbody = $("csTableBody");
    if (!STATE.sheetRows.length) {
      tbody.innerHTML = '<tr><td colspan="8" class="muted">No rows queued. Click <strong>+ Add Row</strong> or upload an Excel/CSV drawing list.</td></tr>';
      updateCsCount();
      return;
    }
    tbody.innerHTML = STATE.sheetRows.map((row, idx) => {
      const psOpts = PAGE_SIZE_OPTIONS.map(sz =>
        '<option value="' + escapeHtml(sz) + '"' + (row.page_size === sz ? " selected" : "") + '>' + escapeHtml(sz) + '</option>'
      ).join("");
      const isCustom = row.page_size === "Custom";
      const customHtml = isCustom
        ? '<div class="custom-dim-row">' +
            '<input type="number" data-cs-field="page_width_mm" data-idx="' + idx + '" value="' + escapeHtml(row.page_width_mm || "") + '" placeholder="W mm" min="10">' +
            '<span class="muted">×</span>' +
            '<input type="number" data-cs-field="page_height_mm" data-idx="' + idx + '" value="' + escapeHtml(row.page_height_mm || "") + '" placeholder="H mm" min="10">' +
          '</div>'
        : "";
      const scaleVal = (row.scale !== null && row.scale !== undefined && row.scale !== "") ? row.scale : "";
      return (
        '<tr>' +
          '<td><input type="checkbox" data-cs-field="selected" data-idx="' + idx + '"' + (row.selected ? " checked" : "") + '></td>' +
          '<td><input type="text" class="mono" data-cs-field="code" data-idx="' + idx + '" value="' + escapeHtml(row.code || "") + '" placeholder="A-101"></td>' +
          '<td><input type="text" data-cs-field="name" data-idx="' + idx + '" value="' + escapeHtml(row.name || "") + '" placeholder="Ground Floor Plan"></td>' +
          '<td><select data-cs-field="page_size" data-idx="' + idx + '">' + psOpts + '</select>' + customHtml + '</td>' +
          '<td><select data-cs-field="orientation" data-idx="' + idx + '">' +
            '<option value="landscape"' + (row.orientation !== "portrait" ? " selected" : "") + '>Landscape</option>' +
            '<option value="portrait"' + (row.orientation === "portrait" ? " selected" : "") + '>Portrait</option>' +
          '</select></td>' +
          '<td><input type="text" class="mono" data-cs-field="scale" data-idx="' + idx + '" value="' + escapeHtml(scaleVal) + '" placeholder="1:50"></td>' +
          '<td><input type="number" class="mono" data-cs-field="dpi" data-idx="' + idx + '" value="' + escapeHtml(row.dpi != null ? row.dpi : 300) + '" min="36" max="2400"></td>' +
          '<td><button type="button" class="btn-icon" data-cs-del="' + idx + '" title="Remove row">×</button></td>' +
        '</tr>'
      );
    }).join("");
    updateCsCount();
  }

  // Initialize with 1 ready-to-fill manual row
  STATE.sheetRows = [blankSheetRow()];
  renderSheetRows();

  $("csModeSeg").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-mode]");
    if (!btn) return;
    $("csModeSeg").querySelectorAll("button").forEach(b => b.classList.toggle("active", b === btn));
    $("csImportPane").classList.toggle("hidden", btn.dataset.mode !== "import");
  });

  $("csExistsSeg").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-exists]");
    if (!btn) return;
    STATE.sheetIfExists = btn.dataset.exists;
    $("csExistsSeg").querySelectorAll("button").forEach(b => b.classList.toggle("active", b === btn));
  });

  $("csCreateVp").addEventListener("change", () => {
    $("csVpOpts").classList.toggle("hidden", !$("csCreateVp").checked);
  });

  $("btnCsVpLayersAll").addEventListener("click", () => {
    document.querySelectorAll(".cs-vp-layer-chk").forEach(c => { c.checked = true; });
  });
  $("btnCsVpLayersNone").addEventListener("click", () => {
    document.querySelectorAll(".cs-vp-layer-chk").forEach(c => { c.checked = false; });
  });

  $("btnCsAddRow").addEventListener("click", () => {
    STATE.sheetRows.push(blankSheetRow());
    renderSheetRows();
  });

  $("btnCsClear").addEventListener("click", () => {
    STATE.sheetRows = [blankSheetRow()];
    $("csDetectedBar").innerHTML = "";
    $("csParseAlert").innerHTML = "";
    $("csResultHost").innerHTML = "";
    renderSheetRows();
  });

  $("csCheckAll").addEventListener("change", () => {
    const chk = $("csCheckAll").checked;
    STATE.sheetRows.forEach(r => { r.selected = chk; });
    renderSheetRows();
  });

  $("csTableBody").addEventListener("input", (e) => {
    const el = e.target;
    const field = el.dataset.csField;
    if (!field || field === "selected" || field === "page_size" || field === "orientation") return;
    const idx = Number(el.dataset.idx);
    if (!STATE.sheetRows[idx]) return;
    STATE.sheetRows[idx][field] = el.value;
  });

  $("csTableBody").addEventListener("change", (e) => {
    const el = e.target;
    const field = el.dataset.csField;
    if (!field) return;
    const idx = Number(el.dataset.idx);
    const row = STATE.sheetRows[idx];
    if (!row) return;
    if (field === "selected") {
      row.selected = el.checked;
      updateCsCount();
    } else if (field === "page_size") {
      row.page_size = el.value;
      if (STD_SIZES_MM[el.value]) {
        const pair = STD_SIZES_MM[el.value];
        const port = row.orientation === "portrait";
        row.page_width_mm = port ? pair[1] : pair[0];
        row.page_height_mm = port ? pair[0] : pair[1];
      }
      renderSheetRows();
    } else if (field === "orientation") {
      row.orientation = el.value;
      if (STD_SIZES_MM[row.page_size]) {
        const pair = STD_SIZES_MM[row.page_size];
        const port = row.orientation === "portrait";
        row.page_width_mm = port ? pair[1] : pair[0];
        row.page_height_mm = port ? pair[0] : pair[1];
      }
    } else {
      row[field] = el.value;
    }
  });

  $("csTableBody").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-cs-del]");
    if (!btn) return;
    const idx = Number(btn.dataset.csDel);
    STATE.sheetRows.splice(idx, 1);
    renderSheetRows();
  });

  function readFileAsBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => {
        const res = String(reader.result || "");
        const comma = res.indexOf(",");
        resolve(comma >= 0 ? res.slice(comma + 1) : res);
      };
      reader.onerror = () => reject(new Error("Could not read file"));
      reader.readAsDataURL(file);
    });
  }

  async function handleDrawingListFile(file) {
    if (!file) return;
    $("csParseAlert").innerHTML = '<div class="banner">Parsing ' + escapeHtml(file.name) + '…</div>';
    $("csDetectedBar").innerHTML = "";
    try {
      const b64 = await readFileAsBase64(file);
      const res = await postJson("/api/sheets/parse", { filename: file.name, content_base64: b64 });
      if (!res.ok) {
        const msg = (res.error && res.error.message) || "Failed to parse drawing list.";
        $("csParseAlert").innerHTML = '<div class="banner warn">' + escapeHtml(msg) + '</div>';
        addLog("Parse drawing list failed (" + file.name + "): " + msg);
        return;
      }
      const det = res.detected_columns || {};
      $("csDetectedBar").innerHTML = Object.entries(det).map(([field, col]) =>
        '<span class="badge badge-neutral">' + escapeHtml(field) + ' ← ' + escapeHtml(col) + '</span>'
      ).join("");
      const warns = res.warnings || [];
      $("csParseAlert").innerHTML = warns.length
        ? '<div class="banner warn">' + warns.map(w => escapeHtml(w)).join("<br>") + '</div>'
        : '<div class="banner ok">Loaded ' + escapeHtml((res.rows || []).length) + ' row(s) from <strong>' + escapeHtml(file.name) + '</strong>. Review or edit below, then click Create Sheets.</div>';
      STATE.sheetRows = (res.rows || []).length ? res.rows : [blankSheetRow()];
      renderSheetRows();
      addLog("Parsed drawing list " + file.name + ": " + (res.rows || []).length + " row(s)");
    } catch (err) {
      $("csParseAlert").innerHTML = '<div class="banner warn">' + escapeHtml(err) + '</div>';
    }
  }

  $("csDropzone").addEventListener("click", () => $("csFileInput").click());
  $("csDropzone").addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("csFileInput").click(); }
  });
  $("csFileInput").addEventListener("change", (e) => {
    const f = e.target.files && e.target.files[0];
    if (f) handleDrawingListFile(f);
    e.target.value = "";
  });
  $("csDropzone").addEventListener("dragover", (e) => {
    e.preventDefault();
    $("csDropzone").classList.add("dragover");
  });
  $("csDropzone").addEventListener("dragleave", () => $("csDropzone").classList.remove("dragover"));
  $("csDropzone").addEventListener("drop", (e) => {
    e.preventDefault();
    $("csDropzone").classList.remove("dragover");
    const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    if (f) handleDrawingListFile(f);
  });

  async function downloadSheetTemplate(fmt, btn) {
    return withBusy(btn, "Preparing…", async () => {
      try {
        const resp = await fetch("/api/sheets/template?format=" + encodeURIComponent(fmt), {
          headers: { "X-VW-Panel-Token": PANEL_TOKEN }
        });
        if (!resp.ok) {
          let msg = "Could not download template (HTTP " + resp.status + ")";
          try {
            const errJson = await resp.json();
            if (errJson && errJson.error && errJson.error.message) msg = errJson.error.message;
          } catch (_) {}
          $("csParseAlert").innerHTML = '<div class="banner warn">' + escapeHtml(msg) + '</div>';
          showToast("Template unavailable");
          return;
        }
        const blob = await resp.blob();
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = "drawing-list-template." + fmt;
        a.click();
        showToast("Downloaded " + fmt.toUpperCase() + " template");
      } catch (err) {
        $("csParseAlert").innerHTML = '<div class="banner warn">' + escapeHtml(err) + '</div>';
      }
    });
  }

  $("btnCsTplXlsx").addEventListener("click", () => downloadSheetTemplate("xlsx", $("btnCsTplXlsx")));
  $("btnCsTplCsv").addEventListener("click", () => downloadSheetTemplate("csv", $("btnCsTplCsv")));

  $("btnCreateSheets").addEventListener("click", () => withBusy($("btnCreateSheets"), "Creating…", async () => {
    const selected = STATE.sheetRows.filter(r => r.selected && String(r.code || "").trim());
    if (!selected.length) {
      showToast("Enter at least one Drawing Code");
      $("csResultHost").innerHTML = '<div class="banner warn">Enter a Drawing Code in at least one selected row before creating sheets.</div>';
      return;
    }
    const payload = {
      sheets: selected.map(r => {
        const out = {
          code: String(r.code || "").trim(),
          name: String(r.name || "").trim(),
          page_size: r.page_size || "A1",
          orientation: r.orientation || "landscape",
          dpi: Number(r.dpi || 300)
        };
        if (r.page_size === "Custom") {
          out.page_width_mm = Number(r.page_width_mm);
          out.page_height_mm = Number(r.page_height_mm);
        }
        if (r.scale !== null && r.scale !== undefined && String(r.scale).trim() !== "") {
          out.scale = String(r.scale).trim();
        }
        return out;
      }),
      if_exists: STATE.sheetIfExists,
      title_block_style: $("csTitleBlock").value || null,
      create_viewport: $("csCreateVp").checked,
      vp_view: $("csVpView").value,
      vp_render_mode: $("csVpRender").value,
      vp_auto_crop: $("csVpAutoCrop").checked
    };
    if (payload.create_viewport) {
      const layers = Array.from(document.querySelectorAll(".cs-vp-layer-chk:checked")).map(c => c.value);
      if (layers.length) payload.visible_layers = layers;
    }

    $("csResultHost").innerHTML = '<div class="banner">Creating ' + selected.length + ' sheet layer(s) in Vectorworks…</div>';
    const res = await postJson("/api/sheets/create", payload);
    if (!res.ok) {
      const msg = (res.error && res.error.message) || "Sheet creation failed.";
      $("csResultHost").innerHTML = '<div class="banner warn">' + escapeHtml(msg) + '</div>';
      showToast("Create sheets failed");
      addLog("Create sheets failed: " + msg);
      return;
    }

    const items = res.sheets || [];
    const statusBadge = (st) => {
      if (st === "created") return '<span class="badge badge-high">Created</span>';
      if (st === "updated") return '<span class="badge badge-accent">Updated</span>';
      if (st === "skipped") return '<span class="badge badge-neutral">Skipped</span>';
      return '<span class="badge badge-low">Error</span>';
    };
    const rowsHtml = items.map(it => {
      const szTxt = it.page_size
        ? (it.page_size + (it.page_width_mm && it.page_height_mm ? " (" + Math.round(it.page_width_mm) + "×" + Math.round(it.page_height_mm) + " mm)" : ""))
        : "—";
      const notes = [];
      if (it.error) notes.push(it.error);
      if (it.title_block_placed) notes.push("Title Block placed");
      if (it.viewport_uuid) notes.push("Starter VP created");
      if (it.warnings && it.warnings.length) notes.push(it.warnings.join("; "));
      const note = notes.join(" · ");
      return (
        '<tr>' +
          '<td class="mono"><strong>' + escapeHtml(it.code) + '</strong></td>' +
          '<td>' + escapeHtml(it.name || it.sheet_title || "—") + '</td>' +
          '<td>' + statusBadge(it.status) + '</td>' +
          '<td class="mono">' + escapeHtml(szTxt) + '</td>' +
          '<td class="num">' + escapeHtml(it.dpi ? (it.dpi + " DPI") : "—") + '</td>' +
          '<td class="muted">' + escapeHtml(note) + '</td>' +
        '</tr>'
      );
    }).join("");

    const summary =
      (res.created || 0) + " created · " + (res.updated || 0) + " updated · " +
      (res.skipped || 0) + " skipped" + ((res.failed || 0) ? (" · " + res.failed + " failed") : "");
    $("csResultHost").innerHTML =
      '<div class="banner ' + ((res.failed || 0) ? "warn" : "ok") + '"><strong>Sheet Setup Complete:</strong> ' + escapeHtml(summary) + '</div>' +
      (rowsHtml ? '<div class="tbl-wrap"><table class="studio-tbl"><thead><tr><th>Code</th><th>Title</th><th>Status</th><th>Page Size</th><th>DPI</th><th>Notes</th></tr></thead><tbody>' + rowsHtml + '</tbody></table></div>' : "");

    showToast("Sheets: " + summary);
    addLog("Create sheets: " + summary);
    await loadStatus(true);
  }));

  // ---- Existing Sheets Table, Bulk DPI Fix & Drawing Register Export ----
  function esRowState(sh) {
    const ed = STATE.existingEdits[sh.name];
    return {
      code: sh.name,
      name: ed && ed.name !== undefined ? ed.name : (sh.sheet_title || ""),
      page_size: ed && ed.page_size !== undefined ? ed.page_size : (sh.page_size || "A1"),
      page_width_mm: ed && ed.page_width_mm !== undefined ? ed.page_width_mm : sh.page_width_mm,
      page_height_mm: ed && ed.page_height_mm !== undefined ? ed.page_height_mm : sh.page_height_mm,
      orientation: ed && ed.orientation !== undefined ? ed.orientation : (sh.orientation || "landscape"),
      dpi: ed && ed.dpi !== undefined ? ed.dpi : (sh.dpi || 72),
      dirty: !!ed
    };
  }

  function updateEsButtons() {
    const dirtyCount = Object.keys(STATE.existingEdits).length;
    const saveBtn = $("btnEsSave");
    saveBtn.disabled = dirtyCount === 0;
    saveBtn.textContent = dirtyCount > 0 ? ("Save " + dirtyCount + " Change" + (dirtyCount === 1 ? "" : "s")) : "Save Changes";

    const lowDpi = STATE.existingSheets.filter(s => typeof s.dpi === "number" && s.dpi > 0 && s.dpi < 300);
    const fixBtn = $("btnEsFixDpi");
    fixBtn.disabled = lowDpi.length === 0;
    fixBtn.textContent = lowDpi.length > 0 ? ("Fix " + lowDpi.length + " Low-DPI → 300") : "All Sheets ≥300 DPI";

    const missingTbb = STATE.existingSheets.filter(s => !s.has_title_block);
    const tbbBtn = $("btnEsAddTbb");
    if (tbbBtn) {
      const hasStyle = STATE.titleBlockStyles.length > 0;
      tbbBtn.disabled = missingTbb.length === 0 || !hasStyle;
      tbbBtn.textContent = missingTbb.length > 0
        ? (hasStyle ? ("Add TBB to " + missingTbb.length + " Sheet" + (missingTbb.length === 1 ? "" : "s")) : "No TBB Style in Doc")
        : "All Sheets Have TBB";
    }
  }

  function renderExistingSheets() {
    const tbody = $("esTableBody");
    if (!tbody) return;
    const all = STATE.existingSheets || [];
    $("esCountBadge").textContent = all.length + " sheet" + (all.length === 1 ? "" : "s");
    updateEsButtons();

    const q = ($("esFilter") ? $("esFilter").value : "").trim().toLowerCase();
    const filtered = q
      ? all.filter(s => s.name.toLowerCase().includes(q) || String(s.sheet_title || "").toLowerCase().includes(q))
      : all;

    if (!filtered.length) {
      tbody.innerHTML = '<tr><td colspan="7" class="muted">' +
        (all.length ? "No sheets match that filter." : "No sheet layers detected in this document.") + '</td></tr>';
      return;
    }

    tbody.innerHTML = filtered.map(sh => {
      const cur = esRowState(sh);
      const psOpts = PAGE_SIZE_OPTIONS.map(sz =>
        '<option value="' + escapeHtml(sz) + '"' + (cur.page_size === sz ? " selected" : "") + '>' + escapeHtml(sz) + '</option>'
      ).join("");
      const isCustom = cur.page_size === "Custom";
      const customHtml = isCustom
        ? '<div class="custom-dim-row">' +
            '<input type="number" data-es-field="page_width_mm" data-code="' + escapeHtml(sh.name) + '" value="' + escapeHtml(cur.page_width_mm || "") + '" placeholder="W" min="10">' +
            '<span class="muted">×</span>' +
            '<input type="number" data-es-field="page_height_mm" data-code="' + escapeHtml(sh.name) + '" value="' + escapeHtml(cur.page_height_mm || "") + '" placeholder="H" min="10">' +
          '</div>'
        : "";
      const lowDpiCls = Number(cur.dpi) < 300 ? " dpi-low" : "";
      const vpBadge = '<span class="badge badge-neutral num">' + escapeHtml(typeof sh.viewport_count === "number" ? sh.viewport_count : 0) + ' VP</span>';
      const tbbBadge = sh.has_title_block
        ? '<span class="badge badge-high" title="' + escapeHtml(sh.title_block_style || "Title Block") + '">TBB</span>'
        : '<span class="badge badge-unavailable">No TBB</span>';
      return (
        '<tr class="' + (cur.dirty ? "es-dirty" : "") + '" data-es-row="' + escapeHtml(sh.name) + '">' +
          '<td class="mono"><strong>' + escapeHtml(sh.name) + '</strong></td>' +
          '<td><input type="text" data-es-field="name" data-code="' + escapeHtml(sh.name) + '" value="' + escapeHtml(cur.name) + '" placeholder="Sheet title"></td>' +
          '<td><select data-es-field="page_size" data-code="' + escapeHtml(sh.name) + '">' + psOpts + '</select>' + customHtml + '</td>' +
          '<td><select data-es-field="orientation" data-code="' + escapeHtml(sh.name) + '">' +
            '<option value="landscape"' + (cur.orientation !== "portrait" ? " selected" : "") + '>Landscape</option>' +
            '<option value="portrait"' + (cur.orientation === "portrait" ? " selected" : "") + '>Portrait</option>' +
          '</select></td>' +
          '<td><input type="number" class="mono' + lowDpiCls + '" data-es-field="dpi" data-code="' + escapeHtml(sh.name) + '" value="' + escapeHtml(cur.dpi) + '" min="36" max="2400"></td>' +
          '<td><div class="row" style="gap:4px;">' + vpBadge + tbbBadge + '</div></td>' +
          '<td><button type="button" class="btn btn-sm" data-es-open="' + escapeHtml(sh.name) + '">Open</button></td>' +
        '</tr>'
      );
    }).join("");
  }

  function recordEsEdit(code, field, value) {
    const sh = STATE.existingSheets.find(s => s.name === code);
    if (!sh) return;
    if (!STATE.existingEdits[code]) {
      STATE.existingEdits[code] = esRowState(sh);
    }
    const ed = STATE.existingEdits[code];
    ed[field] = value;
    if (field === "page_size" && STD_SIZES_MM[value]) {
      const pair = STD_SIZES_MM[value];
      const port = ed.orientation === "portrait";
      ed.page_width_mm = port ? pair[1] : pair[0];
      ed.page_height_mm = port ? pair[0] : pair[1];
    } else if (field === "orientation" && STD_SIZES_MM[ed.page_size]) {
      const pair = STD_SIZES_MM[ed.page_size];
      const port = value === "portrait";
      ed.page_width_mm = port ? pair[1] : pair[0];
      ed.page_height_mm = port ? pair[0] : pair[1];
    }
    const tr = document.querySelector('tr[data-es-row="' + CSS.escape(code) + '"]');
    if (tr) tr.classList.add("es-dirty");
    updateEsButtons();
  }

  $("esFilter").addEventListener("input", renderExistingSheets);

  $("esTableBody").addEventListener("input", (e) => {
    const el = e.target;
    const field = el.dataset.esField;
    const code = el.dataset.code;
    if (!field || !code || field === "page_size" || field === "orientation") return;
    recordEsEdit(code, field, el.value);
    if (field === "dpi") {
      el.classList.toggle("dpi-low", Number(el.value) < 300);
    }
  });

  $("esTableBody").addEventListener("change", (e) => {
    const el = e.target;
    const field = el.dataset.esField;
    const code = el.dataset.code;
    if (!field || !code) return;
    recordEsEdit(code, field, el.value);
    if (field === "page_size") renderExistingSheets();
  });

  $("esTableBody").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-es-open]");
    if (!btn) return;
    const code = btn.dataset.esOpen;
    await withBusy(btn, "…", async () => {
      const res = await postJson("/api/layer/show", { layer: code, select_all: false, fit: true });
      if (res.ok) {
        showToast("Switched to " + code);
        addLog("Switched to sheet " + code);
      } else {
        showToast((res.error && res.error.message) || "Could not switch sheet");
      }
    });
  });

  async function applyExistingSheetUpdates(sheetsPayload, btn, busyLbl, logPrefix) {
    return withBusy(btn, busyLbl, async () => {
      $("esResultHost").innerHTML = '<div class="banner">Updating ' + sheetsPayload.length + ' sheet(s) in Vectorworks…</div>';
      const res = await postJson("/api/sheets/create", {
        sheets: sheetsPayload,
        if_exists: "update",
        create_viewport: false
      });
      if (!res.ok) {
        const msg = (res.error && res.error.message) || "Update failed.";
        $("esResultHost").innerHTML = '<div class="banner warn">' + escapeHtml(msg) + '</div>';
        showToast("Sheet update failed");
        return;
      }
      const msg = (res.updated || 0) + " sheet(s) updated" + ((res.failed || 0) ? (" · " + res.failed + " failed") : "");
      $("esResultHost").innerHTML = '<div class="banner ' + ((res.failed || 0) ? "warn" : "ok") + '"><strong>' + escapeHtml(logPrefix) + ':</strong> ' + escapeHtml(msg) + ' (single undo step)</div>';
      showToast(msg);
      addLog(logPrefix + ": " + msg);
      await loadStatus(true);
    });
  }

  $("btnEsSave").addEventListener("click", () => {
    const edits = Object.values(STATE.existingEdits);
    if (!edits.length) return;
    const payload = edits.map(ed => {
      const out = {
        code: ed.code,
        name: String(ed.name || "").trim(),
        page_size: ed.page_size || "A1",
        orientation: ed.orientation || "landscape",
        dpi: Number(ed.dpi || 300)
      };
      if (ed.page_size === "Custom") {
        out.page_width_mm = Number(ed.page_width_mm);
        out.page_height_mm = Number(ed.page_height_mm);
      }
      return out;
    });
    applyExistingSheetUpdates(payload, $("btnEsSave"), "Saving…", "Updated existing sheets");
  });

  $("btnEsFixDpi").addEventListener("click", () => {
    const lowDpi = STATE.existingSheets.filter(s => typeof s.dpi === "number" && s.dpi > 0 && s.dpi < 300);
    if (!lowDpi.length) return;
    const payload = lowDpi.map(s => {
      const out = {
        code: s.name,
        name: s.sheet_title || "",
        page_size: s.page_size || "A1",
        orientation: s.orientation || "landscape",
        dpi: 300
      };
      if (s.page_size === "Custom" && s.page_width_mm && s.page_height_mm) {
        out.page_width_mm = s.page_width_mm;
        out.page_height_mm = s.page_height_mm;
      }
      return out;
    });
    applyExistingSheetUpdates(payload, $("btnEsFixDpi"), "Fixing DPI…", "Raised low-DPI sheets to 300 DPI");
  });

  $("btnEsAddTbb").addEventListener("click", () => {
    const missing = STATE.existingSheets.filter(s => !s.has_title_block);
    const style = $("csTitleBlock").value || STATE.titleBlockStyles[0] || "";
    if (!missing.length || !style) { showToast("No missing title blocks or no style found"); return; }
    withBusy($("btnEsAddTbb"), "Placing TBB…", async () => {
      $("esResultHost").innerHTML = '<div class="banner">Placing Title Block "' + escapeHtml(style.trim()) + '" on ' + missing.length + ' sheet(s)…</div>';
      const payload = missing.map(s => ({
        code: s.name,
        name: s.sheet_title || "",
        page_size: s.page_size || "A1",
        orientation: s.orientation || "landscape",
        dpi: s.dpi || 300
      }));
      const res = await postJson("/api/sheets/create", {
        sheets: payload,
        if_exists: "update",
        title_block_style: style,
        create_viewport: false
      });
      if (!res.ok) {
        $("esResultHost").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Failed placing title blocks") + '</div>';
        return;
      }
      const placedCnt = (res.sheets || []).filter(x => x.title_block_placed).length;
      $("esResultHost").innerHTML = '<div class="banner ok"><strong>Title Blocks Added:</strong> Placed "' + escapeHtml(style.trim()) + '" on ' + placedCnt + ' sheet(s) (single undo step).</div>';
      showToast("Placed Title Block on " + placedCnt + " sheet(s)");
      addLog("Added Title Block to " + placedCnt + " sheet(s)");
      await loadStatus(true);
    });
  });

  async function downloadDrawingRegister(fmt, btn) {
    return withBusy(btn, "Exporting…", async () => {
      try {
        const resp = await fetch("/api/sheets/register?format=" + encodeURIComponent(fmt), {
          headers: { "X-VW-Panel-Token": PANEL_TOKEN }
        });
        if (!resp.ok) {
          let msg = "Could not export Drawing Register (HTTP " + resp.status + ")";
          try {
            const errJson = await resp.json();
            if (errJson && errJson.error && errJson.error.message) msg = errJson.error.message;
          } catch (_) {}
          $("esResultHost").innerHTML = '<div class="banner warn">' + escapeHtml(msg) + '</div>';
          showToast("Export unavailable");
          return;
        }
        const blob = await resp.blob();
        const cd = resp.headers.get("content-disposition") || "";
        const m = cd.match(/filename="([^"]+)"/);
        const fname = m ? m[1] : ("drawing-register." + fmt);
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = fname;
        a.click();
        showToast("Exported " + fname);
        addLog("Exported Drawing Register (" + fmt.toUpperCase() + "): " + fname);
      } catch (err) {
        $("esResultHost").innerHTML = '<div class="banner warn">' + escapeHtml(err) + '</div>';
      }
    });
  }

  $("btnEsExportXlsx").addEventListener("click", () => downloadDrawingRegister("xlsx", $("btnEsExportXlsx")));
  $("btnEsExportCsv").addEventListener("click", () => downloadDrawingRegister("csv", $("btnEsExportCsv")));

  // ---- Batch Title Block Data Editor ----
  const TBB_PROJ_MAP = [
    ["tbbProjName", "Project Name"],
    ["tbbProjNum", "Project Number"],
    ["tbbProjAddr", "Project Address"],
    ["tbbProjDate", "Project Date"]
  ];
  const TBB_SHEET_MAP = [
    ["tbbStatus", "Status"],
    ["tbbDate", "Date"],
    ["tbbDrawnBy", "Drawn By"],
    ["tbbCheckedBy", "Checked By"],
    ["tbbCheckDate", "Check Date"]
  ];

  $("btnTbbLoad").addEventListener("click", () => withBusy($("btnTbbLoad"), "Loading…", async () => {
    const res = await api("/api/title-blocks/get");
    if (!res.ok) {
      $("tbbResultHost").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Could not read Title Blocks") + '</div>';
      return;
    }
    const pd = res.project_data || {};
    const sd = res.sheet_data_common || {};
    const mixed = new Set(res.mixed_fields || []);
    TBB_PROJ_MAP.forEach(([id, fld]) => { $(id).value = pd[fld] != null ? pd[fld] : ""; });
    TBB_SHEET_MAP.forEach(([id, fld]) => {
      $(id).value = sd[fld] != null ? sd[fld] : "";
      $(id).placeholder = mixed.has(fld) ? "(mixed across sheets — enter to unify)" : "Leave blank to keep";
    });
    $("tbbDataSub").textContent = "Loaded from " + (res.sheets_with_tbb || 0) + " of " + (res.sheet_total || 0) + " sheet(s) with Title Block Borders";
    $("tbbResultHost").innerHTML = "";
    showToast("Loaded Title Block data");
    addLog("Loaded Title Block data (" + (res.sheets_with_tbb || 0) + " sheets)");
  }));

  $("btnTbbApply").addEventListener("click", () => withBusy($("btnTbbApply"), "Updating…", async () => {
    const project_data = {};
    const sheet_data = {};
    TBB_PROJ_MAP.forEach(([id, fld]) => { const v = $(id).value.trim(); if (v) project_data[fld] = v; });
    TBB_SHEET_MAP.forEach(([id, fld]) => { const v = $(id).value.trim(); if (v) sheet_data[fld] = v; });
    if (!Object.keys(project_data).length && !Object.keys(sheet_data).length) {
      showToast("Fill in at least one field to update");
      return;
    }
    const res = await postJson("/api/title-blocks/update", { project_data: project_data, sheet_data: sheet_data });
    if (!res.ok) {
      $("tbbResultHost").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Title Block update failed") + '</div>';
      return;
    }
    $("tbbResultHost").innerHTML = '<div class="banner ok"><strong>Updated ' + escapeHtml(res.updated || 0) + ' Title Block(s)</strong> (single undo step in Vectorworks).</div>';
    showToast("Updated " + (res.updated || 0) + " Title Block(s)");
    addLog("Batch updated Title Blocks on " + (res.updated || 0) + " sheet(s)");
  }));

  // ---- Viewports & Auto-Update ----
  $("btnCvLayersAll").addEventListener("click", () => {
    document.querySelectorAll(".cv-layer-chk").forEach(c => { c.checked = true; });
  });
  $("btnCvLayersNone").addEventListener("click", () => {
    document.querySelectorAll(".cv-layer-chk").forEach(c => { c.checked = false; });
  });

  function applyAutoUpdateUi(au) {
    if (!au || typeof au !== "object") return;
    const en = !!au.enabled;
    $("auEnabled").checked = en;
    $("auEnabledLabel").textContent = en ? "Active" : "Disabled";
    if (au.interval_sec != null) {
      const clamped = Math.max(15, Math.min(300, Math.round(Number(au.interval_sec))));
      $("auInterval").value = String(clamped);
      $("auIntervalVal").textContent = clamped + "s";
    }
    if (au.max_per_tick != null) $("auMaxTick").value = String(au.max_per_tick);
    if (au.only_out_of_date != null) $("auOnlyOod").checked = !!au.only_out_of_date;
    const st = au.stats || {};
    const ticks = st.total_ticks != null ? st.total_ticks : (au.ticks || 0);
    const updated = st.total_updated != null ? st.total_updated : (au.total_updated || 0);
    $("auStatsBox").textContent =
      (en ? "Active" : "Disabled") + " · Interval " + (au.interval_sec || 60) + "s · Ticks: " + ticks +
      " · Updated: " + updated;
  }

  $("auInterval").addEventListener("input", () => {
    $("auIntervalVal").textContent = $("auInterval").value + "s";
  });
  $("auEnabled").addEventListener("change", () => {
    $("auEnabledLabel").textContent = $("auEnabled").checked ? "Active" : "Disabled";
  });

  async function saveAutoUpdate(runNow) {
    const res = await postJson("/api/auto-update", {
      enabled: $("auEnabled").checked,
      interval_sec: Number($("auInterval").value),
      sheet_layer: $("auSheet").value,
      max_per_tick: Number($("auMaxTick").value || 4),
      only_out_of_date: $("auOnlyOod").checked,
      run_now: !!runNow
    });
    if (res.ok) {
      applyAutoUpdateUi(res);
      showToast(runNow ? "Auto-update tick complete" : "Auto-update saved");
      addLog("Auto-update " + (runNow ? "ticked" : "saved"));
    } else {
      showToast((res.error && res.error.message) || "Auto-update error");
    }
  }

  $("btnAuSave").addEventListener("click", () => withBusy($("btnAuSave"), "Saving…", () => saveAutoUpdate(false)));
  $("btnAuRunNow").addEventListener("click", () => withBusy($("btnAuRunNow"), "Running…", () => saveAutoUpdate(true)));
  $("btnUpdateAllVps").addEventListener("click", () => withBusy($("btnUpdateAllVps"), "Updating…", async () => {
    const res = await postJson("/api/update-viewports", {});
    showToast(res.ok ? "Updated viewports" : ((res.error && res.error.message) || "Update failed"));
    addLog("Update all viewports: " + JSON.stringify(res));
  }));

  $("btnCreateViewport").addEventListener("click", () => withBusy($("btnCreateViewport"), "Creating…", async () => {
    const sheet = $("cvSheet").value;
    if (!sheet) { showToast("Select a sheet layer"); return; }
    const visLayers = Array.from(document.querySelectorAll(".cv-layer-chk:checked")).map(c => c.value);
    const payload = {
      sheet_layer: sheet,
      scale: Number($("cvScale").value || 50),
      view: $("cvView").value,
      render_mode: $("cvRender").value,
      drawing_number: $("cvDrawNo").value.trim() || null,
      drawing_title: $("cvDrawTitle").value.trim() || null,
      auto_crop: $("cvAutoCrop").checked,
      update: $("cvUpdateNow").checked
    };
    if (visLayers.length) payload.visible_layers = visLayers;

    const res = await postJson("/api/create-viewport", payload);
    if (!res.ok) {
      const msg = (res.error && res.error.message) || "Create viewport failed";
      $("cvResultHost").innerHTML = '<div class="banner warn">' + escapeHtml(msg) + '</div>';
      showToast("Create viewport failed");
      addLog("Create viewport failed on " + sheet + ": " + msg);
      return;
    }
    const label = res.name || res.uuid || "Viewport";
    const layerInfo = visLayers.length ? (" · Layers: " + visLayers.join(", ")) : "";
    $("cvResultHost").innerHTML =
      '<div class="banner ok"><strong>Created ' + escapeHtml(label) + '</strong> on <strong>' + escapeHtml(sheet) + '</strong> at 1:' + escapeHtml(payload.scale) + escapeHtml(layerInfo) + '</div>' +
      '<details class="prov"><summary>Details</summary><pre class="code-out mt-12">' + escapeHtml(JSON.stringify(res, null, 2)) + '</pre></details>';
    showToast("Viewport created");
    addLog("Create viewport on " + sheet);
    await loadStatus(true);
    if ($("vlSheet")) {
      $("vlSheet").value = sheet;
      await loadSheetViewports(sheet, true);
    }
  }));

  // ---- Live Sheet Viewports Inspector ----
  function fmtVpLabel(s) {
    return String(s || "").replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase());
  }

  async function loadSheetViewports(sheetName, quiet) {
    const sheet = sheetName || ($("vlSheet") ? $("vlSheet").value : "");
    const tbody = $("vlTableBody");
    if (!tbody) return;
    if (!sheet) {
      $("vlOodBadge").textContent = "0 viewports";
      tbody.innerHTML = '<tr><td colspan="5" class="muted">Select a sheet layer to inspect its viewports.</td></tr>';
      return;
    }
    if (!quiet) tbody.innerHTML = '<tr><td colspan="5" class="muted">Loading viewports on ' + escapeHtml(sheet) + '…</td></tr>';
    const res = await postJson("/api/viewports/list", { layer: sheet });
    if (!res.ok) {
      const msg = (res.error && res.error.message) || "Could not load viewports";
      tbody.innerHTML = '<tr><td colspan="5" class="muted">' + escapeHtml(msg) + '</td></tr>';
      return;
    }
    const vps = res.viewports || [];
    const oodCount = vps.filter(v => v.out_of_date).length;
    $("vlOodBadge").className = "badge num " + (oodCount > 0 ? "badge-accent" : "badge-neutral");
    $("vlOodBadge").textContent = vps.length + " VP" + (vps.length === 1 ? "" : "s") + (oodCount > 0 ? (" · " + oodCount + " out of date") : "");
    if (!vps.length) {
      tbody.innerHTML = '<tr><td colspan="5" class="muted">No viewports on <strong>' + escapeHtml(sheet) + '</strong> yet.</td></tr>';
      return;
    }
    tbody.innerHTML = vps.map(vp => {
      const subParts = [];
      if (vp.drawing_number) subParts.push("#" + vp.drawing_number);
      if (vp.drawing_title) subParts.push(vp.drawing_title);
      const scaleTxt = vp.scale ? ("1:" + (Math.abs(vp.scale - Math.round(vp.scale)) < 1e-4 ? Math.round(vp.scale) : vp.scale)) : "—";
      const vrTxt = [fmtVpLabel(vp.view), fmtVpLabel(vp.render_mode)].filter(Boolean).join(" · ") || "—";
      const statusHtml = vp.out_of_date
        ? '<span class="badge badge-accent">Out of Date</span>'
        : '<span class="badge badge-high">Up to Date</span>';
      return (
        '<tr>' +
          '<td><strong>' + escapeHtml(vp.name || "Viewport") + '</strong>' +
            (subParts.length ? '<div class="hl-detail">' + escapeHtml(subParts.join(" · ")) + '</div>' : '') +
          '</td>' +
          '<td class="mono">' + escapeHtml(scaleTxt) + '</td>' +
          '<td>' + escapeHtml(vrTxt) + '</td>' +
          '<td>' + statusHtml + '</td>' +
          '<td><div class="row" style="gap:6px;">' +
            '<button type="button" class="btn btn-sm" data-vl-update="' + escapeHtml(vp.uuid) + '">Update</button>' +
            '<button type="button" class="btn btn-sm" data-vl-zoom="' + escapeHtml(vp.uuid) + '">Zoom</button>' +
          '</div></td>' +
        '</tr>'
      );
    }).join("");
  }

  $("vlSheet").addEventListener("change", () => loadSheetViewports($("vlSheet").value, false));
  $("btnVlRefresh").addEventListener("click", () => withBusy($("btnVlRefresh"), "…", () => loadSheetViewports($("vlSheet").value, false)));
  $("btnVlUpdateSheet").addEventListener("click", () => withBusy($("btnVlUpdateSheet"), "Updating…", async () => {
    const sheet = $("vlSheet").value;
    if (!sheet) { showToast("Select a sheet layer"); return; }
    const res = await postJson("/api/update-viewports", { layer: sheet });
    showToast(res.ok ? ("Updated viewports on " + sheet) : ((res.error && res.error.message) || "Update failed"));
    addLog("Updated viewports on " + sheet);
    await loadSheetViewports(sheet, true);
  }));

  $("vlTableBody").addEventListener("click", (e) => {
    const upd = e.target.closest("button[data-vl-update]");
    if (upd) {
      const uuid = upd.dataset.vlUpdate;
      const sheet = $("vlSheet").value;
      withBusy(upd, "…", async () => {
        const res = await postJson("/api/update-viewports", { uuids: [uuid] });
        showToast(res.ok ? "Viewport updated" : ((res.error && res.error.message) || "Update failed"));
        addLog("Updated viewport " + uuid);
        await loadSheetViewports(sheet, true);
      });
      return;
    }
    const zm = e.target.closest("button[data-vl-zoom]");
    if (zm) {
      const uuid = zm.dataset.vlZoom;
      const sheet = $("vlSheet").value;
      withBusy(zm, "…", async () => {
        const res = await postJson("/api/viewports/focus", { layer: sheet, uuid: uuid });
        showToast(res.ok ? "Zoomed to viewport" : ((res.error && res.error.message) || "Focus failed"));
        addLog("Focused viewport on " + sheet);
      });
    }
  });

  // ---- Audits & Console ----
  document.querySelectorAll("button[data-audit]").forEach(btn => {
    btn.addEventListener("click", () => withBusy(btn, "Running…", async () => {
      const kind = btn.dataset.audit;
      const params = kind === "vp_list" ? { layer: $("auditSheetSel").value } : {};
      $("auditOutput").textContent = "Running " + kind + "…";
      const res = await postJson("/api/audit", { kind: kind, params: params });
      $("auditOutput").textContent = JSON.stringify(res, null, 2);
      addLog("Audit " + kind + ": " + (res.ok ? "ok" : "error"));
    }));
  });

  $("btnRunPython").addEventListener("click", () => withBusy($("btnRunPython"), "Running…", async () => {
    $("pyOutput").textContent = "Executing…";
    const res = await postJson("/api/python", {
      code: $("pyCode").value,
      wrap_undo: $("pyWrapUndo").checked
    });
    $("pyOutput").textContent = JSON.stringify(res, null, 2);
    addLog("Executed Python snippet");
  }));

  $("btnAuditCopy").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText($("auditOutput").textContent || "");
      showToast("Audit JSON copied");
    } catch (_) {
      showToast("Copy blocked by browser");
    }
  });

  const PY_SNIPPETS = {
    doc_info: 'import vs\nresult = {"file": vs.GetFName(), "active_layer": vs.GetLName(vs.ActLayer()), "active_class": vs.ActiveClass()}',
    layer_counts: 'import vs\ncounts = {}\nh = vs.FLayer()\nwhile h:\n    n = 0\n    o = vs.FInLayer(h)\n    while o:\n        n += 1\n        o = vs.NextObj(o)\n    counts[vs.GetLName(h)] = n\n    h = vs.NextLayer(h)\nresult = counts',
    unused_syms: 'import vs\nlist_id, num = vs.BuildResourceList(16, 0, "")\nresult = [vs.GetNameFromResourceList(list_id, i) for i in range(1, num + 1)]',
    zero_lines: 'import vs\nzero = []\nh = vs.FLayer()\nwhile h:\n    o = vs.FInLayer(h)\n    while o:\n        if vs.GetTypeN(o) == 2 and vs.HLength(o) < 1e-4:\n            zero.append({"layer": vs.GetLName(h), "uuid": vs.GetObjectUuid(o)})\n        o = vs.NextObj(o)\n    h = vs.NextLayer(h)\nresult = {"count": len(zero), "lines": zero[:50]}'
  };
  $("pySnippetSel").addEventListener("change", () => {
    const k = $("pySnippetSel").value;
    if (k && PY_SNIPPETS[k]) $("pyCode").value = PY_SNIPPETS[k];
  });

  $("btnClearLog").addEventListener("click", () => {
    STATE.logs = [];
    $("activityLog").textContent = "Cleared.";
  });

  // ---- Drawing & Auto-Dimensioning ----
  const AD = {
    loaded: false,
    mode: "viewports",
    detail: "rooms",
    viewports: [],
    designLayers: [],
    standards: [],
    dimClasses: [],
    activeStandard: ""
  };

  const AD_DETAIL_HINTS = {
    overall: "Outer perimeter width & height dimensions only.",
    rooms: "Outer perimeter + structural wall/bay chains + Space room clear dimensions.",
    detailed: "Walls & rooms + door/window opening chains + major fixture/furniture dimensions."
  };

  function updateAdSelectedBadge() {
    const chks = document.querySelectorAll(".ad-target-chk");
    const checked = Array.from(chks).filter(c => c.checked && !c.disabled).length;
    $("adSelectedBadge").textContent = checked + " of " + chks.length + " selected";
  }

  function renderAdTargetList() {
    const host = $("adTargetList");
    if (AD.mode === "viewports") {
      $("adTargetLabel").textContent = "Select Sheet Viewports (every checked drawing gets its own scale & centered annotation dimensions)";
      if (!AD.viewports.length) {
        host.innerHTML = '<div class="muted">No sheet viewports found in this document — switch to Design Layer mode above or create viewports first.</div>';
        $("adSelectedBadge").textContent = "0 selected";
        return;
      }
      host.innerHTML = AD.viewports.map((vp, idx) => {
        const scTxt = vp.scale ? ("1:" + (Math.abs(vp.scale - Math.round(vp.scale)) < 1e-4 ? Math.round(vp.scale) : vp.scale)) : "1:50";
        const lbl = vp.sheet + " — " + (vp.drawing_number ? ("#" + vp.drawing_number + " ") : "") + (vp.drawing_title || vp.name);
        return (
          '<label class="layer-pick-item">' +
            '<input type="checkbox" class="ad-target-chk" data-ad-vp-idx="' + idx + '" checked>' +
            '<span style="flex:1;">' + escapeHtml(lbl) + '</span>' +
            '<span class="badge badge-neutral mono">' + escapeHtml(scTxt) + '</span>' +
            '<span class="muted" style="font-size:11px;">' + escapeHtml(vp.existing_dims || 0) + ' dims</span>' +
          '</label>'
        );
      }).join("");
    } else {
      $("adTargetLabel").textContent = "Select Design Layer(s) to Auto-Dimension (each layer uses its native layer scale)";
      if (!AD.designLayers.length) {
        host.innerHTML = '<div class="muted">No design layers found.</div>';
        $("adSelectedBadge").textContent = "0 selected";
        return;
      }
      const activeName = (STATE.status && STATE.status.layers_info && STATE.status.layers_info.active_layer) || "";
      host.innerHTML = AD.designLayers.map((dl, idx) => {
        const scTxt = dl.scale ? ("1:" + (Math.abs(dl.scale - Math.round(dl.scale)) < 1e-4 ? Math.round(dl.scale) : dl.scale)) : "1:50";
        const isChecked = !dl.reserved && (dl.name === activeName || (dl.wall_count > 0 && idx < 1 && !activeName));
        return (
          '<label class="layer-pick-item"' + (dl.reserved ? ' style="opacity:0.55;"' : '') + '>' +
            '<input type="checkbox" class="ad-target-chk" value="' + escapeHtml(dl.name) + '"' + (dl.reserved ? ' disabled' : (isChecked ? ' checked' : '')) + '>' +
            '<span style="flex:1;">' + escapeHtml(dl.name) + (dl.reserved ? ' <span class="badge badge-low">Reserved</span>' : '') + '</span>' +
            '<span class="badge badge-neutral mono">' + escapeHtml(scTxt) + '</span>' +
            '<span class="muted" style="font-size:11px;">' + escapeHtml(dl.wall_count || 0) + ' walls · ' + escapeHtml(dl.object_count || 0) + ' objs</span>' +
          '</label>'
        );
      }).join("");
    }
    host.querySelectorAll(".ad-target-chk").forEach(c => c.addEventListener("change", updateAdSelectedBadge));
    updateAdSelectedBadge();
  }

  async function loadAutoDimContext(quiet) {
    const res = await api("/api/drawing/dim-context");
    if (!res.ok) {
      if (!quiet) {
        $("adResultHost").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Could not load dimension standards") + '</div>';
      }
      return;
    }
    AD.loaded = true;
    AD.viewports = res.viewports || [];
    AD.designLayers = res.design_layers || [];
    AD.standards = res.standards || [];
    AD.dimClasses = res.dim_classes || ["Dimension"];
    AD.activeStandard = res.active_standard || "";

    const stdSel = $("adDimStd");
    const prevStd = stdSel.value;
    stdSel.innerHTML =
      '<option value="auto">Auto (' + escapeHtml(AD.activeStandard || "Active Document Standard") + ')</option>' +
      AD.standards.map(s => {
        const tag = s.custom ? " (Studio Custom)" : "";
        return '<option value="' + escapeHtml(s.name) + '">' + escapeHtml(s.name + tag) + '</option>';
      }).join("");
    if (prevStd && Array.from(stdSel.options).some(o => o.value === prevStd)) stdSel.value = prevStd;

    const clsSel = $("adDimClass");
    const prevCls = clsSel.value;
    clsSel.innerHTML =
      '<option value="auto">Auto (' + escapeHtml(AD.dimClasses[0] || "Dimension") + ')</option>' +
      AD.dimClasses.map(cl => '<option value="' + escapeHtml(cl) + '">' + escapeHtml(cl) + '</option>').join("");
    if (prevCls && Array.from(clsSel.options).some(o => o.value === prevCls)) clsSel.value = prevCls;

    renderAdTargetList();
    if (!quiet) {
      showToast("Loaded " + AD.standards.length + " dim standards · " + AD.viewports.length + " VPs");
      addLog("Loaded Drawing dim context (active standard: " + (AD.activeStandard || "default") + ")");
    }
  }

  $("adModeSeg").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-mode]");
    if (!btn) return;
    AD.mode = btn.dataset.mode;
    $("adModeSeg").querySelectorAll("button").forEach(b => b.classList.toggle("active", b === btn));
    renderAdTargetList();
  });

  $("adDetailSeg").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-detail]");
    if (!btn) return;
    AD.detail = btn.dataset.detail;
    $("adDetailSeg").querySelectorAll("button").forEach(b => b.classList.toggle("active", b === btn));
    $("adDetailHint").textContent = AD_DETAIL_HINTS[AD.detail] || "";
    renderAdDiagram();
  });

  function renderAdDiagram() {
    const host = $("adDiagramHost");
    if (!host) return;
    const sides = new Set(Array.from(document.querySelectorAll(".ad-side-chk:checked")).map(c => c.value));
    const tiers = AD.detail === "overall" ? 1 : (AD.detail === "rooms" ? 2 : 3);
    const hasRooms = AD.detail !== "overall";
    const hasFix = AD.detail === "detailed";
    const onCol = "var(--accent)";
    const offCol = "var(--border-strong)";

    function hTier(y, active, segs) {
      const col = active ? onCol : offCol;
      const op = active ? "1" : "0.35";
      let out = '<line x1="56" y1="' + y + '" x2="144" y2="' + y + '" stroke="' + col + '" stroke-width="1.5" opacity="' + op + '"/>';
      const pts = segs === 1 ? [56, 144] : (segs === 2 ? [56, 98, 144] : [56, 78, 98, 122, 144]);
      pts.forEach(px => {
        out += '<line x1="' + px + '" y1="' + (y - 3) + '" x2="' + px + '" y2="' + (y + 3) + '" stroke="' + col + '" stroke-width="1.5" opacity="' + op + '"/>';
      });
      if (active && segs === 1) {
        out += '<rect x="92" y="' + (y - 4) + '" width="16" height="8" rx="2" fill="var(--canvas)"/>' +
               '<circle cx="100" cy="' + y + '" r="2" fill="' + onCol + '"/>';
      }
      return out;
    }

    function vTier(x, active, segs) {
      const col = active ? onCol : offCol;
      const op = active ? "1" : "0.35";
      let out = '<line x1="' + x + '" y1="48" x2="' + x + '" y2="122" stroke="' + col + '" stroke-width="1.5" opacity="' + op + '"/>';
      const pts = segs === 1 ? [48, 122] : (segs === 2 ? [48, 86, 122] : [48, 66, 86, 104, 122]);
      pts.forEach(py => {
        out += '<line x1="' + (x - 3) + '" y1="' + py + '" x2="' + (x + 3) + '" y2="' + py + '" stroke="' + col + '" stroke-width="1.5" opacity="' + op + '"/>';
      });
      if (active && segs === 1) {
        out += '<rect x="' + (x - 4) + '" y="81" width="8" height="8" rx="2" fill="var(--canvas)"/>' +
               '<circle cx="' + x + '" cy="85" r="2" fill="' + onCol + '"/>';
      }
      return out;
    }

    let svg = '<svg class="ad-diagram-svg" viewBox="0 0 200 170" role="img" aria-label="Auto-dimension chains diagram">';
    // Floor plan outline + interior partitions
    svg += '<rect x="56" y="48" width="88" height="74" fill="var(--card)" stroke="var(--ink)" stroke-width="2" rx="2"/>';
    svg += '<line x1="98" y1="48" x2="98" y2="122" stroke="var(--ink-2)" stroke-width="1.2"/>';
    svg += '<line x1="98" y1="86" x2="144" y2="86" stroke="var(--ink-2)" stroke-width="1.2"/>';
    if (hasRooms) {
      svg += '<line x1="60" y1="98" x2="94" y2="98" stroke="' + onCol + '" stroke-width="1" stroke-dasharray="2 2"/>';
      svg += '<line x1="102" y1="68" x2="140" y2="68" stroke="' + onCol + '" stroke-width="1" stroke-dasharray="2 2"/>';
    }
    if (hasFix) {
      svg += '<rect x="64" y="56" width="24" height="16" fill="var(--accent-soft)" stroke="' + onCol + '" stroke-width="1" rx="1"/>';
      svg += '<rect x="108" y="94" width="26" height="18" fill="var(--accent-soft)" stroke="' + onCol + '" stroke-width="1" rx="1"/>';
    }
    // Top hit zone + chains
    svg += '<g class="ad-side-hit" data-ad-diag-side="top"><rect x="48" y="6" width="104" height="36" fill="transparent"/>';
    if (tiers >= 3) svg += hTier(36, sides.has("top"), 3);
    if (tiers >= 2) svg += hTier(26, sides.has("top"), 2);
    svg += hTier(16, sides.has("top"), 1);
    svg += '<text x="100" y="10" text-anchor="middle" font-size="8.5" font-weight="600" fill="' + (sides.has("top") ? onCol : 'var(--muted)') + '">TOP</text></g>';

    // Bottom hit zone + chains
    svg += '<g class="ad-side-hit" data-ad-diag-side="bottom"><rect x="48" y="128" width="104" height="36" fill="transparent"/>';
    if (tiers >= 3) svg += hTier(134, sides.has("bottom"), 3);
    if (tiers >= 2) svg += hTier(144, sides.has("bottom"), 2);
    svg += hTier(154, sides.has("bottom"), 1);
    svg += '<text x="100" y="166" text-anchor="middle" font-size="8.5" font-weight="600" fill="' + (sides.has("bottom") ? onCol : 'var(--muted)') + '">BOTTOM</text></g>';

    // Right hit zone + chains
    svg += '<g class="ad-side-hit" data-ad-diag-side="right"><rect x="150" y="42" width="44" height="86" fill="transparent"/>';
    if (tiers >= 3) svg += vTier(156, sides.has("right"), 3);
    if (tiers >= 2) svg += vTier(166, sides.has("right"), 2);
    svg += vTier(176, sides.has("right"), 1);
    svg += '<text x="189" y="88" text-anchor="middle" font-size="8" font-weight="600" fill="' + (sides.has("right") ? onCol : 'var(--muted)') + '">R</text></g>';

    // Left hit zone + chains
    svg += '<g class="ad-side-hit" data-ad-diag-side="left"><rect x="6" y="42" width="44" height="86" fill="transparent"/>';
    if (tiers >= 3) svg += vTier(44, sides.has("left"), 3);
    if (tiers >= 2) svg += vTier(34, sides.has("left"), 2);
    svg += vTier(24, sides.has("left"), 1);
    svg += '<text x="11" y="88" text-anchor="middle" font-size="8" font-weight="600" fill="' + (sides.has("left") ? onCol : 'var(--muted)') + '">L</text></g>';

    svg += '</svg>';
    host.innerHTML = svg;
    const activeNames = ["top", "right", "bottom", "left"].filter(s => sides.has(s)).map(s => s[0].toUpperCase() + s.slice(1));
    if ($("adDiagramSub")) {
      $("adDiagramSub").textContent = (activeNames.length ? activeNames.join(" + ") : "No sides") + " · " + tiers + " tier" + (tiers === 1 ? "" : "s") + (hasRooms ? " + rooms" : "");
    }
  }

  document.querySelectorAll(".ad-side-chk").forEach(c => c.addEventListener("change", renderAdDiagram));
  if ($("adDiagramHost")) {
    $("adDiagramHost").addEventListener("click", (e) => {
      const g = e.target.closest("[data-ad-diag-side]");
      if (!g) return;
      const side = g.dataset.adDiagSide;
      const chk = document.querySelector('.ad-side-chk[value="' + side + '"]');
      if (chk) { chk.checked = !chk.checked; renderAdDiagram(); }
    });
    renderAdDiagram();
  }
  if ($("adClearExisting")) {
    $("adClearExisting").addEventListener("change", () => {
      if ($("adClearWrap")) $("adClearWrap").classList.toggle("armed", $("adClearExisting").checked);
    });
  }

  $("btnAdSelectAll").addEventListener("click", () => {
    document.querySelectorAll(".ad-target-chk").forEach(c => { if (!c.disabled) c.checked = true; });
    updateAdSelectedBadge();
  });
  $("btnAdSelectNone").addEventListener("click", () => {
    document.querySelectorAll(".ad-target-chk").forEach(c => { c.checked = false; });
    updateAdSelectedBadge();
  });
  $("btnAdRefresh").addEventListener("click", () => withBusy($("btnAdRefresh"), "Refreshing…", () => loadAutoDimContext(false)));

  async function runAutoDimension(dryRun) {
    const sides = Array.from(document.querySelectorAll(".ad-side-chk:checked")).map(c => c.value);
    if (!sides.length) {
      $("adResultHost").innerHTML = '<div class="banner warn">Select at least one dimension side (Top, Right, Bottom, or Left).</div>';
      return;
    }
    const payload = {
      mode: AD.mode,
      detail_level: AD.detail,
      sides: sides,
      dim_standard: $("adDimStd").value || "auto",
      dim_class: $("adDimClass").value || "auto",
      min_segment_mm: Number($("adMinSeg").value || 150),
      include_openings: $("adIncludeOpenings") ? $("adIncludeOpenings").checked : false,
      stagger_short: $("adStaggerShort") ? $("adStaggerShort").checked : true,
      clear_existing: $("adClearExisting").checked,
      dry_run: !!dryRun
    };
    if (AD.mode === "viewports") {
      const checkedIdxs = Array.from(document.querySelectorAll(".ad-target-chk:checked")).map(c => Number(c.dataset.adVpIdx));
      if (!checkedIdxs.length) {
        $("adResultHost").innerHTML = '<div class="banner warn">Select at least one sheet viewport to dimension.</div>';
        return;
      }
      payload.viewports = checkedIdxs.map(i => AD.viewports[i]).filter(Boolean).map(v => ({ sheet: v.sheet, viewport: v.uuid || v.name }));
    } else {
      const layers = Array.from(document.querySelectorAll(".ad-target-chk:checked")).map(c => c.value).filter(Boolean);
      if (!layers.length) {
        $("adResultHost").innerHTML = '<div class="banner warn">Select at least one design layer to dimension.</div>';
        return;
      }
      payload.layers = layers;
    }

    $("adResultHost").innerHTML = '<div class="banner">' + (dryRun ? "Analyzing geometry and building dimension plan…" : "Auto-dimensioning selected targets in Vectorworks…") + '</div>';
    const res = await postJson("/api/drawing/auto-dimension", payload);
    if (!res.ok) {
      $("adResultHost").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Auto-dimension failed") + '</div>';
      return;
    }
    const targets = res.targets || [];
    const summaryText = dryRun
      ? ("Preview: " + (res.total_planned || 0) + " centered dimension(s) planned across " + targets.length + " target(s) · Style: " + escapeHtml(res.dim_standard) + " · Class: " + escapeHtml(res.dim_class))
      : ("Created " + (res.total_created || 0) + " centered dimension(s)" + (res.total_cleared ? (" (replaced " + res.total_cleared + ")") : "") + " · Style: " + escapeHtml(res.dim_standard) + " · Class: " + escapeHtml(res.dim_class));

    const rowsHtml = targets.map(t => {
      if (t.error) {
        return '<tr><td><strong>' + escapeHtml(t.target) + '</strong></td><td colspan="4"><span class="badge badge-low">' + escapeHtml(t.error) + '</span></td></tr>';
      }
      const scTxt = t.scale ? ("1:" + (Math.abs(t.scale - Math.round(t.scale)) < 1e-4 ? Math.round(t.scale) : t.scale)) : "—";
      const cats = Object.entries(t.by_category || {}).map(([k, v]) => k.replace(/_/g, " ") + ": " + v).join(" · ") || "—";
      return (
        '<tr>' +
          '<td><strong>' + escapeHtml(t.target) + '</strong></td>' +
          '<td class="mono">' + escapeHtml(scTxt) + '</td>' +
          '<td>' + escapeHtml(cats) + '</td>' +
          '<td class="num">' + escapeHtml(t.planned || 0) + '</td>' +
          '<td class="num">' + (dryRun ? '<span class="badge badge-neutral">Preview</span>' : ('<span class="badge badge-high">' + escapeHtml(t.created || 0) + ' placed</span>')) + '</td>' +
        '</tr>'
      );
    }).join("");

    $("adResultHost").innerHTML =
      '<div class="banner ' + (dryRun ? '' : 'ok') + ' mb-12" style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">' +
        '<strong>' + summaryText + '</strong>' +
        (!dryRun && (res.total_created || 0) > 0 ? '<button type="button" class="btn btn-sm" id="btnAdCapturePreview">Capture Visual Preview</button>' : '') +
      '</div>' +
      (targets.length
        ? '<div class="tbl-wrap"><table class="studio-tbl"><thead><tr><th>Target</th><th>Scale</th><th>Breakdown</th><th>Planned</th><th>Status</th></tr></thead><tbody>' + rowsHtml + '</tbody></table></div>'
        : '');
    const capBtn = $("btnAdCapturePreview");
    if (capBtn) {
      capBtn.addEventListener("click", () => {
        switchSection("viewport");
        withBusy($("btnCaptureNow"), "Capturing…", () => captureViewport(false));
      });
    }

    showToast(dryRun ? ("Planned " + (res.total_planned || 0) + " dimensions") : ("Placed " + (res.total_created || 0) + " centered dimensions"));
    addLog((dryRun ? "Auto-Dim preview: " : "Auto-Dim placed: ") + (dryRun ? res.total_planned : res.total_created) + " dims (" + res.dim_standard + ", " + res.detail_level + ")");
    if (!dryRun) await loadAutoDimContext(true);
  }

  $("btnAdPreview").addEventListener("click", () => withBusy($("btnAdPreview"), "Previewing…", () => runAutoDimension(true)));
  $("btnAdRun").addEventListener("click", () => withBusy($("btnAdRun"), "Dimensioning…", () => runAutoDimension(false)));

  // Auto-Tag v2 (Design Layer + Sheet Viewports + Collision Avoidance + Attach Record) lives in app_upgrades.js

  $("btnDrwOpenFfe").addEventListener("click", () => {
    switchSection("schedules");
    const ffeBtn = $("schKindSeg").querySelector('button[data-kind="ffe"]');
    if (ffeBtn) ffeBtn.click();
  });

  $("btnDrwQuickFfeXlsx").addEventListener("click", () => withBusy($("btnDrwQuickFfeXlsx"), "Building Excel…", async () => {
    $("drwFfeQuickResult").innerHTML = '<div class="banner">Scanning document for FF&amp;E items and building 3-sheet Excel workbook…</div>';
    const docName = (STATE.status && STATE.status.host_info && STATE.status.host_info.doc_name) || "";
    try {
      const resp = await fetch("/api/ffe/export", {
        method: "POST",
        headers: { "X-VW-Panel-Token": PANEL_TOKEN, "Content-Type": "application/json" },
        body: JSON.stringify({ format: "xlsx", include_2d_geometry: true, include_existing: false, doc_name: docName, template: ($("drwFfeTemplate") ? $("drwFfeTemplate").value : "studio_full") })
      });
      if (!resp.ok) {
        let msg = "FF&E Excel export failed (HTTP " + resp.status + ")";
        try { const j = await resp.json(); if (j && j.error && j.error.message) msg = j.error.message; } catch (_) {}
        $("drwFfeQuickResult").innerHTML = '<div class="banner warn">' + escapeHtml(msg) + '</div>';
        return;
      }
      const blob = await resp.blob();
      const cd = resp.headers.get("content-disposition") || "";
      const m = cd.match(/filename="([^"]+)"/);
      const fname = m ? m[1] : "FFE_Schedule.xlsx";
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = fname;
      a.click();
      $("drwFfeQuickResult").innerHTML = '<div class="banner ok"><strong>Downloaded ' + escapeHtml(fname) + '</strong> (3 sheets: FF&amp;E Schedule, By Category, By Room).</div>';
      showToast("Exported " + fname);
      addLog("Exported FF&E Excel: " + fname);
    } catch (err) {
      $("drwFfeQuickResult").innerHTML = '<div class="banner warn">' + escapeHtml(err) + '</div>';
    }
  }));

  // ---- Schedules Explorer ----
  const SCH = {
    kind: "spaces",
    lastSubKind: "spaces",
    spaces: [],
    finishesData: null,
    openings: [],
    ffeData: null,
    boqData: null,
    boqSection: "",
    joineryData: null,
    ffeCategory: "",
    ffeSortCol: "",
    ffeSortDir: 1,
    worksheets: [],
    activeWs: null,
    exportColumns: [],
    exportRows: [],
    exportStem: "schedule",
    stagedEdits: {},   // key -> { kind, row_idx, row_label, source_kind, uuids, sheet_nums, old_code, old_name, orig, changes }
    lastSyncPreview: null,
    loaded: {},        // kind -> true once loaded or restored
    draftDoc: "",
    saveTimer: null
  };

  function _schDocKey() {
    return (STATE.status && STATE.status.host_info && STATE.status.host_info.doc_name) || "default";
  }

  function _schSetSaveStatus(txt) {
    if ($("schSaveStatus")) $("schSaveStatus").textContent = txt || "";
  }

  function _schBuildDraftPayload() {
    return {
      spaces: SCH.spaces || [],
      finishesData: SCH.finishesData || null,
      openings: SCH.openings || [],
      ffeData: SCH.ffeData || null,
      boqData: SCH.boqData || null,
      joineryData: SCH.joineryData || null,
      boqSettings: {
        currency: ($("boqCurrencySel") && $("boqCurrencySel").value) || "€",
        contPct: ($("boqContPct") && $("boqContPct").value) || "10",
        ohPct: ($("boqOhPct") && $("boqOhPct").value) || "0",
        vatPct: ($("boqVatPct") && $("boqVatPct").value) || "21"
      }
    };
  }

  async function saveScheduleDraft(explicit) {
    const doc = _schDocKey();
    const draft = _schBuildDraftPayload();
    // Mirror compact copy (without large base64 images) in localStorage for instant resilience
    try {
      const lite = Object.assign({}, draft);
      if (lite.ffeData && Array.isArray(lite.ffeData.schedule)) {
        lite.ffeData = Object.assign({}, lite.ffeData, {
          schedule: lite.ffeData.schedule.map(r => Object.assign({}, r, { snap_b64: "" }))
        });
      }
      localStorage.setItem("vw_sch_draft:" + doc, JSON.stringify({ saved_at: new Date().toISOString(), ...lite }));
    } catch (_) {}

    const res = await postJson("/api/drafts/schedules", { doc_name: doc, draft: draft });
    const nowStr = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    if (res && res.ok) {
      _schSetSaveStatus("Saved · " + nowStr);
      if (explicit) showToast("Saved schedule & quantities draft (" + doc + ")");
    } else if (explicit) {
      showToast((res && res.error && res.error.message) || "Saved locally (disk save unavailable)");
    }
  }

  function scheduleAutoSave() {
    _schSetSaveStatus("Unsaved…");
    if (SCH.saveTimer) clearTimeout(SCH.saveTimer);
    SCH.saveTimer = setTimeout(() => { saveScheduleDraft(false); }, 900);
  }

  async function restoreScheduleDraftIfNeeded() {
    const doc = _schDocKey();
    if (SCH.draftDoc === doc) return false;
    SCH.draftDoc = doc;
    let draft = null;
    try {
      const resp = await fetch("/api/drafts/schedules?doc=" + encodeURIComponent(doc), {
        headers: { "X-VW-Panel-Token": PANEL_TOKEN }
      });
      if (resp.ok) {
        const j = await resp.json();
        if (j && j.ok && j.exists && j.draft) draft = j.draft;
      }
    } catch (_) {}
    if (!draft) {
      try {
        const raw = localStorage.getItem("vw_sch_draft:" + doc);
        if (raw) draft = JSON.parse(raw);
      } catch (_) {}
    }
    if (!draft) return false;
    if (Array.isArray(draft.spaces) && draft.spaces.length) { SCH.spaces = draft.spaces; SCH.loaded.spaces = true; }
    if (draft.finishesData) { SCH.finishesData = draft.finishesData; SCH.loaded.finishes = true; }
    if (Array.isArray(draft.openings) && draft.openings.length) { SCH.openings = draft.openings; SCH.loaded.openings = true; }
    if (draft.ffeData) { SCH.ffeData = draft.ffeData; SCH.loaded.ffe = true; }
    if (draft.boqData) { SCH.boqData = draft.boqData; SCH.loaded.boq = true; }
    if (draft.joineryData) { SCH.joineryData = draft.joineryData; SCH.loaded.joinery = true; }
    if (draft.boqSettings) {
      if ($("boqCurrencySel") && draft.boqSettings.currency) $("boqCurrencySel").value = draft.boqSettings.currency;
      if ($("boqContPct") && draft.boqSettings.contPct != null) $("boqContPct").value = draft.boqSettings.contPct;
      if ($("boqOhPct") && draft.boqSettings.ohPct != null) $("boqOhPct").value = draft.boqSettings.ohPct;
      if ($("boqVatPct") && draft.boqSettings.vatPct != null) $("boqVatPct").value = draft.boqSettings.vatPct;
    }
    const ts = draft.saved_at ? String(draft.saved_at).slice(11, 16) : "";
    _schSetSaveStatus(ts ? ("Restored · " + ts) : "Draft restored");
    return true;
  }

  function _schSyncToolbarVisibility() {
    const isMainQty = SCH.kind === "boq";
    const isMainRep = SCH.kind === "worksheets";
    const mainKey = isMainQty ? "quantities" : (isMainRep ? "reports" : "schedules");
    if ($("schMainSeg")) {
      $("schMainSeg").querySelectorAll("button[data-main]").forEach(b => b.classList.toggle("active", b.dataset.main === mainKey));
    }
    if ($("schSubTabsWrap")) $("schSubTabsWrap").classList.toggle("hidden", isMainQty || isMainRep);
    if ($("schKindSeg") && !isMainQty && !isMainRep) {
      $("schKindSeg").querySelectorAll("button[data-kind]").forEach(b => b.classList.toggle("active", b.dataset.kind === SCH.kind));
    }
    if ($("schDesignLayerBar")) $("schDesignLayerBar").classList.toggle("hidden", SCH.kind !== "spaces" && SCH.kind !== "finishes");
    if ($("schFfeBar")) $("schFfeBar").classList.toggle("hidden", SCH.kind !== "ffe");
    if ($("btnFfeMakeWs")) $("btnFfeMakeWs").classList.toggle("hidden", SCH.kind !== "ffe");
    if ($("schBoqBar")) $("schBoqBar").classList.toggle("hidden", !isMainQty);
    if ($("schWsBar")) $("schWsBar").classList.toggle("hidden", !isMainRep);
    if ($("btnSchAddRow")) {
      $("btnSchAddRow").classList.toggle("hidden", isMainRep);
      $("btnSchAddRow").textContent = isMainQty ? "+ Add Line" : "+ Add Row";
    }
  }

  function _schSyncCount() {
    let n = 0;
    Object.values(SCH.stagedEdits).forEach(ed => {
      if (ed && ed.changes) n += Object.keys(ed.changes).length;
    });
    return n;
  }

  function updateSyncButtonState() {
    const cnt = _schSyncCount();
    const btnSync = $("btnSchSyncVw");
    const btnDisc = $("btnSchDiscardEdits");
    if (btnSync) {
      btnSync.textContent = "Push to VW (" + cnt + ")";
      btnSync.classList.toggle("hidden", cnt === 0);
      btnSync.classList.toggle("btn-accent", cnt > 0);
    }
    if (btnDisc) btnDisc.classList.toggle("hidden", cnt === 0);
  }

  function stageScheduleEdit(kind, rowIdx, rowObj, field, newVal) {
    const key = kind + ":" + rowIdx;
    let ed = SCH.stagedEdits[key];
    if (!ed) {
      const orig = Object.assign({}, rowObj);
      ed = {
        kind: kind,
        row_idx: rowIdx,
        row_label: rowObj.code || rowObj.item_name || rowObj.name || rowObj.number || ("Row " + (rowIdx + 1)),
        source_kind: rowObj.source_kind || kind,
        uuids: Array.isArray(rowObj.uuids) ? rowObj.uuids.slice() : (rowObj.uuid ? [rowObj.uuid] : []),
        sheet_nums: Array.isArray(rowObj.sheet_nums) ? rowObj.sheet_nums.slice() : [],
        old_code: rowObj.code != null ? String(rowObj.code) : "",
        old_name: rowObj.item_name != null ? String(rowObj.item_name) : (rowObj.name != null ? String(rowObj.name) : ""),
        orig: orig,
        changes: {}
      };
      SCH.stagedEdits[key] = ed;
    }
    const origVal = ed.orig[field];
    const normOrig = origVal == null ? "" : String(origVal).trim();
    const normNew = newVal == null ? "" : String(newVal).trim();
    if (normOrig === normNew) {
      delete ed.changes[field];
      if (!Object.keys(ed.changes).length) delete SCH.stagedEdits[key];
    } else {
      ed.changes[field] = newVal;
    }
    updateSyncButtonState();
  }

  function _boqFormatMoney(val, cur) {
    const c = cur || ($("boqCurrencySel") ? $("boqCurrencySel").value : "€") || "€";
    return c + " " + Number(val || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function _boqComputeTotals() {
    const items = (SCH.boqData && SCH.boqData.items) || [];
    const cur = ($("boqCurrencySel") && $("boqCurrencySel").value) || "€";
    const contPct = Math.max(0, Number(($("boqContPct") && $("boqContPct").value) || 0));
    const ohPct = Math.max(0, Number(($("boqOhPct") && $("boqOhPct").value) || 0));
    const vatPct = Math.max(0, Number(($("boqVatPct") && $("boqVatPct").value) || 0));
    let direct = 0, priced = 0;
    const secMap = {};
    items.forEach(it => {
      const q = Number(it.qty) || 0;
      const w = Number(it.waste_pct) || 0;
      const billQ = Math.round(q * (1 + w / 100) * 100) / 100;
      const hasRate = it.unit_rate != null && it.unit_rate !== "" && !Number.isNaN(Number(it.unit_rate));
      const ur = hasRate ? Number(it.unit_rate) : null;
      const lt = ur != null ? Math.round(billQ * ur * 100) / 100 : 0;
      it._bill_qty = billQ;
      it._line_total = ur != null ? lt : null;
      if (ur != null) { priced++; direct += lt; }
      const s = it.section || "05 Custom";
      if (!secMap[s]) secMap[s] = { section: s, count: 0, priced: 0, subtotal: 0 };
      secMap[s].count++;
      if (ur != null) { secMap[s].priced++; secMap[s].subtotal = Math.round((secMap[s].subtotal + lt) * 100) / 100; }
    });
    direct = Math.round(direct * 100) / 100;
    const cont = Math.round(direct * (contPct / 100) * 100) / 100;
    const oh = Math.round(direct * (ohPct / 100) * 100) / 100;
    const exclVat = Math.round((direct + cont + oh) * 100) / 100;
    const vat = Math.round(exclVat * (vatPct / 100) * 100) / 100;
    const grand = Math.round((exclVat + vat) * 100) / 100;
    const covPct = items.length ? Math.round((100 * priced) / items.length) : 0;
    return { cur, contPct, ohPct, vatPct, direct, cont, oh, exclVat, vat, grand, priced, totalItems: items.length, covPct, sections: Object.values(secMap).sort((a, b) => a.section.localeCompare(b.section)) };
  }

  function recomputeFfeRollups() {
    if (!SCH.ffeData || !Array.isArray(SCH.ffeData.schedule)) return;
    const catMap = {};
    SCH.ffeData.schedule.forEach(r => {
      const uc = r.unit_cost != null && r.unit_cost !== "" && !Number.isNaN(Number(r.unit_cost)) ? Number(r.unit_cost) : null;
      r.unit_cost = uc;
      r.total_cost = uc != null ? Math.round(uc * (Number(r.qty) || 0) * 100) / 100 : null;
      const c = r.category || "Other FF&E";
      if (!catMap[c]) catMap[c] = { category: c, unique_types: 0, total_qty: 0, total_cost: 0 };
      catMap[c].unique_types += 1;
      catMap[c].total_qty += Number(r.qty) || 0;
      if (r.total_cost != null) catMap[c].total_cost = Math.round((catMap[c].total_cost + r.total_cost) * 100) / 100;
    });
    SCH.ffeData.by_category = Object.values(catMap).sort((a, b) => (b.total_qty - a.total_qty) || a.category.localeCompare(b.category));
  }

  function flattenWorksheetTable(wsData) {
    const cols = Number(wsData.cols || 0);
    const headers = [];
    for (let c = 1; c <= cols; c++) headers.push("Col " + c);
    const outRows = [];
    (wsData.table || []).forEach(r => {
      if (r.database) {
        (r.subrows || []).forEach(sr => {
          const arr = new Array(cols).fill("");
          (sr.cells || []).forEach(cell => {
            if (cell.col >= 1 && cell.col <= cols) arr[cell.col - 1] = cell.text != null ? cell.text : (cell.value != null ? String(cell.value) : "");
          });
          outRows.push(arr);
        });
      } else {
        const arr = new Array(cols).fill("");
        (r.cells || []).forEach(cell => {
          if (cell.col >= 1 && cell.col <= cols) arr[cell.col - 1] = cell.text != null ? cell.text : (cell.value != null ? String(cell.value) : "");
        });
        if (arr.some(v => String(v).trim())) outRows.push(arr);
      }
    });
    return { headers: headers, rows: outRows };
  }

  function populateScheduleLayerPickers(extraSheets, sheetChoices) {
    const layers = (STATE.status && STATE.status.layers_info && STATE.status.layers_info.layers) || [];
    const dlSel = $("schDesignLayerSel");
    if (dlSel) {
      const prevDl = dlSel.value || "";
      const designLayers = layers.filter(l => (l.layer_type || l.type) !== "sheet" && !l.reserved);
      dlSel.innerHTML = '<option value="">All Design Layers (Model)</option>' +
        designLayers.map(l => '<option value="' + escapeHtml(l.name) + '"' + (l.name === prevDl ? ' selected' : '') + '>' + escapeHtml(l.name) + '</option>').join("");
    }
    const shSel = $("ffeSheetSel");
    if (shSel) {
      const prevSh = shSel.value;
      const seen = new Map();
      layers.filter(l => (l.layer_type || l.type) === "sheet").forEach(l => {
        if (l.name && !seen.has(l.name)) {
          const st = l.sheet_title || "";
          seen.set(l.name, (st && st !== l.name) ? (l.name + " — " + st) : l.name);
        }
      });
      (sheetChoices || []).forEach(c => {
        if (c && c.name) seen.set(c.name, c.label || c.name);
      });
      (extraSheets || []).forEach(nm => {
        if (nm && !seen.has(nm)) seen.set(nm, nm);
      });
      const sheetEntries = Array.from(seen.entries()).sort((a, b) => {
        const na = /^\d+$/.test(a[0]) ? Number(a[0]) : 9999;
        const nb = /^\d+$/.test(b[0]) ? Number(b[0]) : 9999;
        return (na - nb) || a[0].localeCompare(b[0]);
      });
      const opts = ['<option value="__all_sheets__">All Sheet Layers</option>']
        .concat(sheetEntries.map(([nm, lbl]) => '<option value="' + escapeHtml(nm) + '">' + escapeHtml(lbl) + '</option>'))
        .concat(['<option value="">Design Layers (Model)</option>']);
      shSel.innerHTML = opts.join("");
      if (prevSh !== undefined && Array.from(shSel.options).some(o => o.value === prevSh)) {
        shSel.value = prevSh;
      } else {
        const ffeSheet = sheetEntries.find(([n, lbl]) => /ff&?e|furn|meubil/i.test(n + " " + lbl));
        shSel.value = ffeSheet ? ffeSheet[0] : (sheetEntries.length ? "__all_sheets__" : "");
      }
    }
  }

  function renderSchedules() {
    _schSyncToolbarVisibility();
    populateScheduleLayerPickers();
    const q = $("schSearch").value.trim().toLowerCase();
    const head = $("schTableHead");
    const body = $("schTableBody");
    const sum = $("schSummaryBar");
    if ($("schDataHealthHost")) $("schDataHealthHost").innerHTML = "";
    if ($("schVwReportsBanner")) $("schVwReportsBanner").innerHTML = "";
    if ($("schExtraHost")) $("schExtraHost").innerHTML = "";

    if (SCH.kind === "finishes") {
      const fd = SCH.finishesData;
      const rollup = (fd && fd.rollup) || [];
      const rooms = (fd && fd.rooms) || [];
      const dh = (fd && fd.data_health) || null;
      if (dh && $("schDataHealthHost")) {
        const miss = dh.rooms_missing_finishes || 0;
        $("schDataHealthHost").innerHTML =
          '<div class="data-health-bar">' +
            '<div class="row">' +
              '<span class="badge ' + (dh.completeness_pct >= 80 ? 'badge-high' : 'badge-medium') + ' num">Finish QA: ' + escapeHtml(dh.completeness_pct) + '% complete</span>' +
              '<span>' + escapeHtml(dh.rooms_count) + ' room(s) · ' + escapeHtml(miss) + ' missing finish codes · ' + escapeHtml(rollup.length) + ' material rollup(s)</span>' +
            '</div>' +
            (dh.missing_uuids && dh.missing_uuids.length ? '<button type="button" class="btn btn-sm" id="btnFinSelMissing">Select Rooms Missing Finishes (' + dh.missing_uuids.length + ')</button>' : '') +
          '</div>';
        if ($("btnFinSelMissing")) {
          $("btnFinSelMissing").addEventListener("click", async () => {
            await postJson("/api/health/select", { uuids: dh.missing_uuids, zoom: true });
            showToast("Selected " + dh.missing_uuids.length + " room(s) missing finishes");
          });
        }
      }
      const fRollup = rollup.filter(r => !q || [r.finish_type, r.finish_code, r.rooms].some(v => String(v || "").toLowerCase().includes(q)));
      const fRooms = rooms.filter(r => !q || [r.number, r.name, r.floor_finish, r.wall_finish, r.ceiling_finish, r.baseboard_finish].some(v => String(v || "").toLowerCase().includes(q)));
      const dlInfo = (fd && fd.design_layers_scanned && fd.design_layers_scanned.length) ? (" · " + fd.design_layers_scanned.join(", ")) : "";
      sum.innerHTML =
        '<span class="badge badge-neutral">Source: Design Layers (Model)' + escapeHtml(dlInfo) + '</span>' +
        '<span class="badge badge-accent num">' + fRollup.length + ' finish materials</span>' +
        '<span class="badge badge-neutral num">' + escapeHtml((fd && fd.total_floor_area_m2) || 0) + ' m² floor · ' + escapeHtml((fd && fd.total_wall_area_m2) || 0) + ' m² wall</span>';
      if ($("schExtraHost") && fRollup.length) {
        $("schExtraHost").innerHTML =
          '<div class="lbl mb-12">Material Takeoff Rollup Across Rooms</div>' +
          '<div class="tbl-wrap"><table class="studio-tbl"><thead><tr><th>Surface</th><th>Finish Code</th><th>Rooms</th><th style="width:110px;">Area (m²)</th><th style="width:110px;">Length (m)</th></tr></thead><tbody>' +
          fRollup.map(r =>
            '<tr><td><span class="badge badge-neutral">' + escapeHtml(r.finish_type) + '</span></td>' +
            '<td class="mono"><strong>' + escapeHtml(r.finish_code) + '</strong></td>' +
            '<td>' + escapeHtml(r.rooms_count) + ' · <span class="muted">' + escapeHtml(r.rooms) + '</span></td>' +
            '<td class="num">' + (r.total_area_m2 ? escapeHtml(r.total_area_m2.toFixed(2)) : "—") + '</td>' +
            '<td class="num">' + (r.total_length_m ? escapeHtml(r.total_length_m.toFixed(2)) : "—") + '</td></tr>'
          ).join("") +
          '</tbody></table></div>';
      }
      SCH.exportColumns = ["No.", "Room", "Area (m²)", "Wall Area (m²)", "Floor Finish", "Baseboard", "Wall Finish", "Ceiling Finish"];
      SCH.exportRows = fRooms.map(r => [r.number || "", r.name || "", r.area_m2 != null ? r.area_m2 : "", r.wall_area_m2 != null ? r.wall_area_m2 : "", r.floor_finish || "", r.baseboard_finish || "", r.wall_finish || "", r.ceiling_finish || ""]);
      SCH.exportStem = "room_finishes";
      head.innerHTML = '<tr><th style="width:74px;">No.</th><th style="min-width:140px;">Room</th><th style="width:82px;">Area m²</th><th style="width:86px;">Wall m²</th><th>Floor Finish</th><th>Baseboard</th><th>Wall Finish</th><th>Ceiling Finish</th><th style="width:116px;">Actions</th></tr>';
      body.innerHTML = fRooms.length ? fRooms.map((r) => {
        const origIdx = rooms.indexOf(r);
        return (
          '<tr data-fin-idx="' + origIdx + '">' +
            '<td><input type="text" class="mono sch-edit-inp" data-fin-fld="number" value="' + escapeHtml(r.number || "") + '" placeholder="No."></td>' +
            '<td><input type="text" class="sch-edit-inp" data-fin-fld="name" value="' + escapeHtml(r.name || "") + '" placeholder="Room name…">' +
              (r.missing_finishes && r.missing_finishes.length ? '<div class="plan-sub plan-late">Missing: ' + escapeHtml(r.missing_finishes.join(", ")) + '</div>' : '') + '</td>' +
            '<td><input type="number" step="0.1" class="mono sch-edit-inp" data-fin-fld="area_m2" value="' + escapeHtml(r.area_m2 != null ? r.area_m2 : "") + '"></td>' +
            '<td><input type="number" step="0.1" class="mono sch-edit-inp" data-fin-fld="wall_area_m2" value="' + escapeHtml(r.wall_area_m2 != null ? r.wall_area_m2 : "") + '"></td>' +
            '<td><input type="text" class="sch-edit-inp" data-fin-fld="floor_finish" value="' + escapeHtml(r.floor_finish || "") + '" placeholder="Floor finish…"></td>' +
            '<td><input type="text" class="sch-edit-inp" data-fin-fld="baseboard_finish" value="' + escapeHtml(r.baseboard_finish || "") + '" placeholder="Baseboard…"></td>' +
            '<td><input type="text" class="sch-edit-inp" data-fin-fld="wall_finish" value="' + escapeHtml(r.wall_finish || "") + '" placeholder="Wall finish…"></td>' +
            '<td><input type="text" class="sch-edit-inp" data-fin-fld="ceiling_finish" value="' + escapeHtml(r.ceiling_finish || "") + '" placeholder="Ceiling finish…"></td>' +
            '<td><div class="row" style="gap:4px;">' + (r.uuid
              ? '<button class="btn btn-sm" data-sch-sel="' + escapeHtml(r.uuid) + '">Sel</button><button class="btn btn-sm" data-sch-zoom="' + escapeHtml(r.uuid) + '">Zoom</button>'
              : '<button class="btn btn-sm" data-fin-del="' + origIdx + '" title="Remove manual row">×</button>') + '</div></td>' +
          '</tr>'
        );
      }).join("") : '<tr><td colspan="9"><div class="empty-state"><div class="empty-state-title">' + (fd ? (fRollup.length ? 'Material finishes rolled up from surface classes above' : 'No Space objects or finish surfaces found') : 'Click Load from VW to load Room Finishes, or + Add Row to add manually') + '</div></div></td></tr>';
      return;
    }

    if (SCH.kind === "boq") {
      const bd = SCH.boqData;
      const allItems = (bd && bd.items) || [];
      const vwReports = (bd && bd.vw_reports) || [];
      if ($("schVwReportsBanner") && vwReports.length) {
        $("schVwReportsBanner").innerHTML =
          '<div class="data-health-bar">' +
            '<div class="row" style="flex-wrap:wrap;gap:6px;">' +
              '<span class="badge badge-high">VW Reports Found (' + vwReports.length + ')</span>' +
              '<span>Pull exact quantities directly from reports generated in Vectorworks:</span>' +
              vwReports.slice(0, 6).map(r =>
                '<button type="button" class="btn btn-sm" data-import-vw-rpt="' + escapeHtml(r.name) + '" title="' + escapeHtml(r.rows + '×' + r.cols + (r.placed ? ' · placed on sheet' : ' · in Resource Manager')) + '">+ Import: ' + escapeHtml(r.name) + '</button>'
              ).join("") +
            '</div>' +
          '</div>';
      }
      const tot = _boqComputeTotals();
      const items = allItems.map((it, origIdx) => ({ it, origIdx })).filter(({ it }) => {
        if (SCH.boqSection && (it.section || "05 Custom") !== SCH.boqSection) return false;
        if (!q) return true;
        return [it.section, it.code, it.description, it.unit, it.source].some(v => String(v || "").toLowerCase().includes(q));
      });
      sum.innerHTML =
        '<span class="badge badge-accent num">' + allItems.length + ' quantity line' + (allItems.length === 1 ? '' : 's') + '</span>' +
        '<span class="badge badge-neutral num">' + tot.covPct + '% priced (' + tot.priced + '/' + tot.totalItems + ')</span>' +
        '<button type="button" class="filter-pill' + (!SCH.boqSection ? ' active' : '') + '" data-boq-sec="">All (' + allItems.length + ')</button>' +
        tot.sections.map(s =>
          '<button type="button" class="filter-pill' + (SCH.boqSection === s.section ? ' active' : '') + '" data-boq-sec="' + escapeHtml(s.section) + '">' +
            escapeHtml(s.section) + ' (' + s.count + ')' +
          '</button>'
        ).join("");
      if ($("schExtraHost")) {
        $("schExtraHost").innerHTML =
          '<div class="boq-kpi-strip">' +
            '<div class="boq-kpi"><div class="boq-kpi-lbl">Direct Subtotal</div><div class="boq-kpi-val">' + escapeHtml(_boqFormatMoney(tot.direct, tot.cur)) + '</div></div>' +
            '<div class="boq-kpi"><div class="boq-kpi-lbl">Contingency (' + tot.contPct + '%)</div><div class="boq-kpi-val">' + escapeHtml(_boqFormatMoney(tot.cont, tot.cur)) + '</div></div>' +
            '<div class="boq-kpi"><div class="boq-kpi-lbl">O&amp;P (' + tot.ohPct + '%)</div><div class="boq-kpi-val">' + escapeHtml(_boqFormatMoney(tot.oh, tot.cur)) + '</div></div>' +
            '<div class="boq-kpi"><div class="boq-kpi-lbl">Excl. VAT / BTW</div><div class="boq-kpi-val">' + escapeHtml(_boqFormatMoney(tot.exclVat, tot.cur)) + '</div></div>' +
            '<div class="boq-kpi"><div class="boq-kpi-lbl">VAT / BTW (' + tot.vatPct + '%)</div><div class="boq-kpi-val">' + escapeHtml(_boqFormatMoney(tot.vat, tot.cur)) + '</div></div>' +
            '<div class="boq-kpi boq-kpi-total"><div class="boq-kpi-lbl">Grand Total (Incl. VAT)</div><div class="boq-kpi-val">' + escapeHtml(_boqFormatMoney(tot.grand, tot.cur)) + '</div></div>' +
          '</div>';
      }
      SCH.exportColumns = ["Section", "Code", "Description", "Unit", "Net Qty", "Waste %", "Billable Qty", "Unit Rate", "Line Total", "Source"];
      SCH.exportRows = items.map(({ it }) => [
        it.section || "", it.code || "", it.description || "", it.unit || "pcs",
        it.qty != null ? it.qty : 0, it.waste_pct != null ? it.waste_pct : 0,
        it._bill_qty != null ? it._bill_qty : 0, it.unit_rate != null ? it.unit_rate : "",
        it._line_total != null ? it._line_total : "", it.source || ""
      ]);
      SCH.exportStem = "quantities_takeoff";
      head.innerHTML =
        '<tr>' +
          '<th style="width:136px;">Section</th>' +
          '<th style="width:88px;">Code</th>' +
          '<th style="min-width:210px;">Description</th>' +
          '<th style="width:62px;">Unit</th>' +
          '<th style="width:82px;">Net Qty</th>' +
          '<th style="width:72px;">Waste %</th>' +
          '<th style="width:86px;">Billable</th>' +
          '<th style="width:98px;">Rate (' + escapeHtml(tot.cur) + ')</th>' +
          '<th style="width:110px;">Total (' + escapeHtml(tot.cur) + ')</th>' +
          '<th style="width:52px;"></th>' +
        '</tr>';
      body.innerHTML = items.length ? items.map(({ it, origIdx }) =>
        '<tr data-boq-idx="' + origIdx + '">' +
          '<td><input type="text" class="sch-edit-inp" data-boq-fld="section" value="' + escapeHtml(it.section || "05 Custom") + '" style="font-size:11px;"></td>' +
          '<td><input type="text" class="mono sch-edit-inp" data-boq-fld="code" value="' + escapeHtml(it.code || "") + '" placeholder="Code…"></td>' +
          '<td><input type="text" class="sch-edit-inp" data-boq-fld="description" value="' + escapeHtml(it.description || "") + '" placeholder="Description…">' +
            (it.source ? '<div class="hl-detail">' + escapeHtml(it.source) + '</div>' : '') + '</td>' +
          '<td><input type="text" class="mono sch-edit-inp" data-boq-fld="unit" value="' + escapeHtml(it.unit || "pcs") + '" style="text-align:center;"></td>' +
          '<td><input type="number" step="0.01" min="0" class="mono sch-edit-inp" data-boq-fld="qty" value="' + escapeHtml(it.qty != null ? it.qty : 0) + '"></td>' +
          '<td><input type="number" step="0.5" min="0" max="50" class="mono sch-edit-inp" data-boq-fld="waste_pct" value="' + escapeHtml(it.waste_pct != null ? it.waste_pct : 0) + '"></td>' +
          '<td class="mono num" data-boq-bill>' + escapeHtml(Number(it._bill_qty || 0).toFixed(2)) + '</td>' +
          '<td><input type="number" step="0.01" min="0" class="mono sch-edit-inp" data-boq-fld="unit_rate" value="' + escapeHtml(it.unit_rate != null ? it.unit_rate : "") + '" placeholder="0.00"></td>' +
          '<td class="mono num" data-boq-total><strong>' + (it._line_total != null ? escapeHtml(_boqFormatMoney(it._line_total, tot.cur)) : '<span class="muted">—</span>') + '</strong></td>' +
          '<td><button type="button" class="btn btn-sm" data-boq-del="' + origIdx + '" title="Remove line item">×</button></td>' +
        '</tr>'
      ).join("") : '<tr><td colspan="10"><div class="empty-state"><div class="empty-state-title">' + (bd ? 'No quantity lines match your filter' : 'Quantities not loaded yet') + '</div><div class="empty-state-sub">Click <strong>Load from VW</strong> to extract live quantities (and detect generated Vectorworks Reports) — or click <strong>+ Add Line</strong> to enter items manually.</div></div></td></tr>';
      return;
    }

    if (SCH.kind === "joinery") {
      const jd = SCH.joineryData;
      const allJ = (jd && jd.schedule) || [];
      const items = allJ.map((it, origIdx) => ({ it, origIdx })).filter(({ it }) => !q || [it.code, it.kind, it.item_name, it.rooms, it.door_finish, it.carcass_finish, it.top_finish, it.hardware, it.cutouts].some(v => String(v || "").toLowerCase().includes(q)));
      const totQty = items.reduce((a, x) => a + (Number(x.it.qty) || 0), 0);
      sum.innerHTML =
        '<span class="badge badge-accent num">' + totQty + ' millwork unit(s)</span>' +
        '<span class="badge badge-neutral num">' + items.length + ' unique type(s)</span>';
      SCH.exportColumns = ["Code", "Kind", "Item", "Rooms", "W×D×H", "Qty", "Finishes", "Hardware"];
      SCH.exportRows = items.map(({ it }) => [
        it.code || "", it.kind || "", it.item_name || "", it.rooms || "",
        it.dimensions || ((it.width_mm || 0) + "×" + (it.depth_mm || 0) + (it.height_mm ? ("×" + it.height_mm) : "")),
        it.qty != null ? it.qty : 1,
        it.door_finish || "", it.hardware || ""
      ]);
      SCH.exportStem = "millwork_schedule";
      head.innerHTML = '<tr><th style="width:86px;">Code</th><th style="width:110px;">Type</th><th style="min-width:150px;">Millwork Item</th><th style="width:120px;">Location</th><th style="width:116px;">W×D×H</th><th style="width:62px;">Qty</th><th>Finishes</th><th>Hardware / Notes</th><th style="width:112px;">Actions</th></tr>';
      body.innerHTML = items.length ? items.map(({ it, origIdx }) => {
        const dims = it.dimensions || ((it.width_mm || it.depth_mm) ? ((it.width_mm || 0) + "×" + (it.depth_mm || 0) + (it.height_mm ? ("×" + it.height_mm) : "")) : "");
        const fins = it.door_finish != null ? it.door_finish : ([it.carcass_finish, it.top_finish, it.edge_banding].filter(Boolean).join(" · "));
        const hw = it.hardware != null ? it.hardware : (it.cutouts || "");
        return (
          '<tr data-jn-idx="' + origIdx + '">' +
            '<td><input type="text" class="mono sch-edit-inp" data-jn-fld="code" value="' + escapeHtml(it.code || "") + '" placeholder="MW-01"></td>' +
            '<td><input type="text" class="sch-edit-inp" data-jn-fld="kind" value="' + escapeHtml(it.kind || "") + '" placeholder="Cabinet…"></td>' +
            '<td><input type="text" class="sch-edit-inp" data-jn-fld="item_name" value="' + escapeHtml(it.item_name || "") + '" placeholder="Millwork item…"></td>' +
            '<td><input type="text" class="sch-edit-inp" data-jn-fld="rooms" value="' + escapeHtml(it.rooms || "") + '" placeholder="Room…"></td>' +
            '<td><input type="text" class="mono sch-edit-inp" data-jn-fld="dimensions" value="' + escapeHtml(dims) + '" placeholder="W×D×H"></td>' +
            '<td><input type="number" min="0" step="1" class="mono sch-edit-inp" data-jn-fld="qty" value="' + escapeHtml(it.qty != null ? it.qty : 1) + '"></td>' +
            '<td><input type="text" class="sch-edit-inp" data-jn-fld="door_finish" value="' + escapeHtml(fins || "") + '" placeholder="Finish…"></td>' +
            '<td><input type="text" class="sch-edit-inp" data-jn-fld="hardware" value="' + escapeHtml(hw || "") + '" placeholder="Hardware…"></td>' +
            '<td><div class="row" style="gap:4px;">' + (it.uuids && it.uuids.length
              ? '<button class="btn btn-sm" data-jn-sel="' + origIdx + '">Sel</button><button class="btn btn-sm" data-jn-zoom="' + origIdx + '">Zoom</button>'
              : '<button class="btn btn-sm" data-jn-del="' + origIdx + '" title="Remove manual row">×</button>') + '</div></td>' +
          '</tr>'
        );
      }).join("") : '<tr><td colspan="9"><div class="empty-state"><div class="empty-state-title">' + (jd ? 'No millwork items matched' : 'Click Load from VW to load Millwork, or + Add Row to add manually') + '</div></div></td></tr>';
      return;
    }

    if (SCH.kind === "spaces") {
      const items = SCH.spaces.map((sp, origIdx) => ({ sp, origIdx })).filter(({ sp }) => {
        if (!q) return true;
        return [sp.number, sp.name, sp.layer, sp.class].some(v => String(v || "").toLowerCase().includes(q));
      });
      const totalArea = items.reduce((a, x) => a + (Number(x.sp.area_m2) || 0), 0);
      sum.innerHTML =
        '<span class="badge badge-neutral">Source: Design Layers (Model)</span>' +
        '<span class="badge badge-neutral num">' + items.length + ' room' + (items.length === 1 ? '' : 's') + '</span>' +
        '<span class="badge badge-accent num">' + totalArea.toFixed(1) + ' m² total</span>';
      SCH.exportColumns = ["Number", "Name", "Layer", "Area (m²)", "Perimeter (m)", "Class"];
      SCH.exportRows = items.map(({ sp }) => [sp.number || "", sp.name || "", sp.layer || "", sp.area_m2 != null ? Number(sp.area_m2).toFixed(2) : "", sp.perimeter_m != null ? Number(sp.perimeter_m).toFixed(2) : "", sp.class || ""]);
      SCH.exportStem = "rooms_schedule";
      head.innerHTML = '<tr><th style="width:96px;">No.</th><th style="min-width:170px;">Room Name</th><th>Layer</th><th style="width:104px;">Area (m²)</th><th style="width:104px;">Perimeter (m)</th><th style="width:190px;">Actions</th></tr>';
      body.innerHTML = items.length ? items.map(({ sp, origIdx }) =>
        '<tr data-sch-space="' + escapeHtml(sp.uuid || "") + '" data-sp-idx="' + origIdx + '">' +
          '<td><input type="text" class="mono sch-edit-inp" data-sp-num data-sp-fld="number" value="' + escapeHtml(sp.number || "") + '" placeholder="No."></td>' +
          '<td><input type="text" class="sch-edit-inp" data-sp-name data-sp-fld="name" value="' + escapeHtml(sp.name || "") + '" placeholder="Room name…"></td>' +
          '<td><input type="text" class="sch-edit-inp" data-sp-fld="layer" value="' + escapeHtml(sp.layer || "") + '" placeholder="Layer…"></td>' +
          '<td><input type="number" step="0.1" class="mono sch-edit-inp" data-sp-fld="area_m2" value="' + escapeHtml(sp.area_m2 != null ? Number(sp.area_m2).toFixed(2) : "") + '" placeholder="0.00"></td>' +
          '<td><input type="number" step="0.1" class="mono sch-edit-inp" data-sp-fld="perimeter_m" value="' + escapeHtml(sp.perimeter_m != null ? Number(sp.perimeter_m).toFixed(2) : "") + '" placeholder="0.00"></td>' +
          '<td><div class="row" style="gap:4px;">' + (sp.uuid
            ? '<button class="btn btn-sm btn-primary" data-sch-save-sp="' + escapeHtml(sp.uuid) + '">Save</button>' +
              '<button class="btn btn-sm" data-sch-sel="' + escapeHtml(sp.uuid) + '">Sel</button>' +
              '<button class="btn btn-sm" data-sch-zoom="' + escapeHtml(sp.uuid) + '">Zoom</button>'
            : '<button class="btn btn-sm" data-sp-del="' + origIdx + '" title="Remove manual row">×</button>') + '</div></td>' +
        '</tr>'
      ).join("") : '<tr><td colspan="6" class="muted">No rooms/spaces yet — click <strong>Load from VW</strong> or <strong>+ Add Row</strong>.</td></tr>';
      return;
    }

    if (SCH.kind === "openings") {
      const items = SCH.openings.map((op, origIdx) => ({ op, origIdx })).filter(({ op }) => {
        if (!q) return true;
        return [op.id, op.kind, op.layer, op.class].some(v => String(v || "").toLowerCase().includes(q));
      });
      const doors = items.filter(x => String(x.op.kind || "").toLowerCase().includes("door")).length;
      const wins = items.filter(x => String(x.op.kind || "").toLowerCase().includes("win")).length;
      sum.innerHTML =
        '<span class="badge badge-neutral num">' + items.length + ' openings</span>' +
        '<span class="badge badge-accent num">' + doors + ' doors · ' + wins + ' windows</span>';
      SCH.exportColumns = ["ID", "Kind", "Layer", "Width", "Height", "In Wall", "Class"];
      SCH.exportRows = items.map(({ op }) => [op.id || "", op.kind || "", op.layer || "", op.width != null ? Math.round(op.width) : "", op.height != null ? Math.round(op.height) : "", op.in_wall ? "Yes" : "No", op.class || ""]);
      SCH.exportStem = "openings_schedule";
      head.innerHTML = '<tr><th style="width:90px;">ID</th><th style="width:100px;">Kind</th><th>Layer</th><th style="width:92px;">Width</th><th style="width:92px;">Height</th><th>Wall</th><th style="width:190px;">Actions</th></tr>';
      body.innerHTML = items.length ? items.map(({ op, origIdx }) =>
        '<tr data-sch-opening="' + escapeHtml(op.uuid || "") + '" data-op-idx="' + origIdx + '">' +
          '<td><input type="text" class="mono sch-edit-inp" data-op-id data-op-fld="id" value="' + escapeHtml(op.id || "") + '" placeholder="D-01"></td>' +
          '<td><input type="text" class="sch-edit-inp" data-op-fld="kind" value="' + escapeHtml(op.kind || "door") + '" placeholder="door/window"></td>' +
          '<td><input type="text" class="sch-edit-inp" data-op-fld="layer" value="' + escapeHtml(op.layer || "") + '" placeholder="Layer…"></td>' +
          '<td><input type="number" class="mono sch-edit-inp" data-op-w data-op-fld="width" value="' + escapeHtml(op.width != null ? Math.round(op.width) : "") + '" placeholder="mm"></td>' +
          '<td><input type="number" class="mono sch-edit-inp" data-op-h data-op-fld="height" value="' + escapeHtml(op.height != null ? Math.round(op.height) : "") + '" placeholder="mm"></td>' +
          '<td>' + (op.in_wall ? '<span class="badge badge-high">In Wall</span>' : '<span class="badge badge-neutral">Manual</span>') + '</td>' +
          '<td><div class="row" style="gap:4px;">' + (op.uuid
            ? '<button class="btn btn-sm btn-primary" data-sch-save-op="' + escapeHtml(op.uuid) + '">Save</button>' +
              '<button class="btn btn-sm" data-sch-sel="' + escapeHtml(op.uuid) + '">Sel</button>' +
              '<button class="btn btn-sm" data-sch-zoom="' + escapeHtml(op.uuid) + '">Zoom</button>'
            : '<button class="btn btn-sm" data-op-del="' + origIdx + '" title="Remove manual row">×</button>') + '</div></td>' +
        '</tr>'
      ).join("") : '<tr><td colspan="7" class="muted">No doors or windows yet — click <strong>Load from VW</strong> or <strong>+ Add Row</strong>.</td></tr>';
      return;
    }

    if (SCH.kind === "ffe") {
      const ffe = SCH.ffeData;
      const dh = (ffe && ffe.data_health) || null;
      if (dh && $("schDataHealthHost")) {
        $("schDataHealthHost").innerHTML =
          '<div class="data-health-bar">' +
            '<div class="row">' +
              '<span class="badge ' + (dh.completeness_pct >= 75 ? 'badge-high' : 'badge-medium') + ' num">Data Health: ' + escapeHtml(dh.completeness_pct) + '% tagged</span>' +
              '<span>' + escapeHtml(dh.untagged_count) + ' without records · ' + escapeHtml(dh.missing_sku_count) + ' missing SKU · ' + escapeHtml(dh.unassigned_room_count) + ' outside Spaces</span>' +
            '</div>' +
            '<div class="row" style="gap:6px;">' +
              (dh.untagged_uuids && dh.untagged_uuids.length ? '<button type="button" class="btn btn-sm" id="btnFfeSelUntagged">Sel Untagged</button>' : '') +
              (dh.unassigned_uuids && dh.unassigned_uuids.length ? '<button type="button" class="btn btn-sm" id="btnFfeSelUnassigned">Sel Outside Spaces</button>' : '') +
            '</div>' +
          '</div>';
        if ($("btnFfeSelUntagged")) {
          $("btnFfeSelUntagged").addEventListener("click", async () => {
            await postJson("/api/health/select", { uuids: dh.untagged_uuids, zoom: true });
            showToast("Selected " + dh.untagged_uuids.length + " untagged FF&E item(s)");
          });
        }
        if ($("btnFfeSelUnassigned")) {
          $("btnFfeSelUnassigned").addEventListener("click", async () => {
            await postJson("/api/health/select", { uuids: dh.unassigned_uuids, zoom: true });
            showToast("Selected " + dh.unassigned_uuids.length + " item(s) outside Spaces");
          });
        }
      }
      const allRows = (ffe && ffe.schedule) || [];
      let items = allRows.map((it, origIdx) => ({ it: it, origIdx: origIdx })).filter(({ it }) => {
        if (SCH.ffeCategory && it.category !== SCH.ffeCategory) return false;
        if (!q) return true;
        return [it.code, it.category, it.item_name, it.name, it.description, it.tags, it.placement_location, it.rooms, it.dimensions, it.layer, it.class, it.manufacturer, it.model, it.finish]
          .some(v => String(v || "").toLowerCase().includes(q));
      });
      const col = SCH.ffeSortCol || "";
      const dir = SCH.ffeSortDir || 1;
      if (col) {
        items.sort((a, b) => {
          const va = a.it[col], vb = b.it[col];
          if (col === "qty" || col === "unit_cost" || col === "width_mm") {
            return ((Number(va) || 0) - (Number(vb) || 0)) * dir;
          }
          return String(va || "").localeCompare(String(vb || "")) * dir;
        });
      }
      const totalQty = items.reduce((a, x) => a + (Number(x.it.qty) || 0), 0);
      const cats = (ffe && ffe.by_category) || [];
      const srcLbl = (ffe && ffe.sheet_layer_used)
        ? (ffe.sheet_layer_used === "__all_sheets__" ? "Sheet Layers" : ("Sheet: " + ffe.sheet_layer_used))
        : "Design Layers";
      sum.innerHTML =
        '<span class="badge badge-neutral">Source: ' + escapeHtml(srcLbl) + '</span>' +
        '<span class="badge badge-accent num">' + totalQty + ' FF&amp;E items</span>' +
        '<span class="badge badge-neutral num">' + items.length + ' types</span>' +
        '<button type="button" class="filter-pill' + (!SCH.ffeCategory ? ' active' : '') + '" data-ffe-cat="">All (' + allRows.length + ')</button>' +
        cats.map(c =>
          '<button type="button" class="filter-pill' + (SCH.ffeCategory === c.category ? ' active' : '') + '" data-ffe-cat="' + escapeHtml(c.category) + '">' +
            escapeHtml(c.category) + ' (' + c.total_qty + ')' +
          '</button>'
        ).join("");
      SCH.exportColumns = ["Code", "Name", "Dimensions", "Finishes", "Tags", "Amount (Qty)", "Placement Location", "Unit Price", "Total Price"];
      SCH.exportRows = items.map(({ it }) => {
        const loc = it.placement_location != null ? it.placement_location : (it.rooms || "");
        const dimsTxt = it.dimensions || ((it.width_mm && it.depth_mm) ? (it.width_mm + "×" + it.depth_mm + (it.height_mm ? ("×" + it.height_mm) : "") + " mm") : "");
        return [
          it.code || "",
          it.item_name != null ? it.item_name : (it.name || ""),
          dimsTxt,
          it.finish || "",
          it.tags || "",
          it.qty != null ? it.qty : "",
          loc,
          it.unit_cost != null ? it.unit_cost : "",
          it.total_cost != null ? it.total_cost : ""
        ];
      });
      SCH.exportStem = "ffe_schedule";
      const arrow = (k) => SCH.ffeSortCol === k ? (SCH.ffeSortDir === 1 ? " ↑" : " ↓") : "";
      head.innerHTML =
        '<tr>' +
          '<th style="width:80px;">Snap</th>' +
          '<th class="sortable" data-ffe-sort="code" style="width:92px;">Code' + arrow("code") + '</th>' +
          '<th class="sortable" data-ffe-sort="item_name" style="min-width:155px;">Name' + arrow("item_name") + '</th>' +
          '<th class="sortable" data-ffe-sort="width_mm" style="width:126px;">Dimensions' + arrow("width_mm") + '</th>' +
          '<th style="min-width:130px;">Finishes</th>' +
          '<th style="width:104px;">Tags</th>' +
          '<th class="sortable" data-ffe-sort="qty" style="width:66px;">Amount' + arrow("qty") + '</th>' +
          '<th class="sortable" data-ffe-sort="rooms" style="min-width:136px;">Placement Location' + arrow("rooms") + '</th>' +
          '<th class="sortable" data-ffe-sort="unit_cost" style="width:94px;">Unit Price €' + arrow("unit_cost") + '</th>' +
          '<th style="width:96px;">Actions</th>' +
        '</tr>';
      body.innerHTML = items.length ? items.map(({ it, origIdx }) => {
        const dimsVal = it.dimensions != null && it.dimensions !== ""
          ? it.dimensions
          : ((it.width_mm && it.depth_mm) ? (it.width_mm + "×" + it.depth_mm + (it.height_mm ? ("×" + it.height_mm) : "") + " mm") : "");
        const nameVal = it.item_name != null ? it.item_name : (it.name || "");
        const locVal = it.placement_location != null ? it.placement_location : (it.rooms || "");
        const tagsVal = Array.isArray(it.tags) ? it.tags.join(", ") : (it.tags || "");
        const snapImg = it.snap_b64
          ? '<img src="' + escapeHtml(it.snap_b64) + '" alt="Item snap">'
          : '<span>No snap</span>';
        const hasUuids = it.uuids && it.uuids.length > 0;
        return (
          '<tr data-ffe-idx="' + origIdx + '">' +
            '<td><div class="ffe-snap-cell">' +
              '<div class="ffe-snap-box" data-ffe-img="' + origIdx + '" title="Click to upload/replace item photo">' + snapImg + '</div>' +
              '<div class="ffe-snap-btns">' +
                (hasUuids ? '<button type="button" class="ffe-snap-mini" data-ffe-snap="' + origIdx + '" title="Capture live snap from Vectorworks">Snap</button>' : '') +
                '<button type="button" class="ffe-snap-mini" data-ffe-img="' + origIdx + '" title="Upload image file">Img</button>' +
              '</div>' +
            '</div></td>' +
            '<td><input type="text" class="mono ffe-inline-inp" data-ffe-fld="code" value="' + escapeHtml(it.code || "") + '" placeholder="Code…"></td>' +
            '<td><input type="text" class="ffe-inline-inp" data-ffe-fld="item_name" value="' + escapeHtml(nameVal) + '" placeholder="Name…">' +
              (it.category ? '<div class="hl-detail">' + escapeHtml(it.category) + '</div>' : '') + '</td>' +
            '<td><input type="text" class="mono ffe-inline-inp" data-ffe-fld="dimensions" value="' + escapeHtml(dimsVal) + '" placeholder="W×D×H mm"></td>' +
            '<td><input type="text" class="ffe-inline-inp" data-ffe-fld="finish" value="' + escapeHtml(it.finish || "") + '" placeholder="Finish…"></td>' +
            '<td><input type="text" class="mono ffe-inline-inp" data-ffe-fld="tags" value="' + escapeHtml(tagsVal) + '" placeholder="Tag…"></td>' +
            '<td><input type="number" min="0" step="1" class="mono ffe-inline-inp" data-ffe-fld="qty" value="' + escapeHtml(it.qty != null ? it.qty : "") + '" placeholder="0"></td>' +
            '<td><input type="text" class="ffe-inline-inp" data-ffe-fld="placement_location" value="' + escapeHtml(locVal) + '" placeholder="Room / location…"></td>' +
            '<td><input type="number" step="0.01" class="mono ffe-inline-inp" data-ffe-fld="unit_cost" value="' + escapeHtml(it.unit_cost != null ? it.unit_cost : "") + '" placeholder="0.00"></td>' +
            '<td><div class="row" style="gap:4px;">' + (hasUuids
              ? '<button class="btn btn-sm" data-ffe-sel="' + origIdx + '">Sel</button>' +
                '<button class="btn btn-sm" data-ffe-zoom="' + origIdx + '">Zoom</button>'
              : '<span class="muted" style="font-size:11px;">Manual</span>') + '</div></td>' +
          '</tr>'
        );
      }).join("") : '<tr><td colspan="10"><div class="empty-state"><div class="empty-state-title">' + (ffe ? 'No FF&amp;E items match your filter' : 'FF&amp;E Schedule not loaded yet') + '</div><div class="empty-state-sub">' + (ffe ? 'Clear the search, choose another Sheet Layer, or click + Row to add manually.' : 'Select a Sheet Layer and click Load Schedule to collect FF&amp;E items, tags, dimensions &amp; finishes.') + '</div></div></td></tr>';
      return;
    }

    // VW Reports (Vectorworks Resource Manager Worksheets / Reports)
    if (!SCH.activeWs) {
      sum.innerHTML =
        '<span class="badge badge-neutral">Source: VW Resource Manager</span>' +
        '<span class="badge badge-neutral">' + SCH.worksheets.length + ' VW Report(s)</span>';
      head.innerHTML = "";
      body.innerHTML = '<tr><td class="muted">' + (SCH.worksheets.length ? 'Select a Vectorworks Report above.' : 'No Vectorworks Reports found in this file\'s Resource Manager. Generate one in VW via Tools → Reports → Create Report… (no need to place it on a sheet).') + '</td></tr>';
      SCH.exportColumns = [];
      SCH.exportRows = [];
      return;
    }
    const flat = flattenWorksheetTable(SCH.activeWs);
    const rows = q ? flat.rows.filter(r => r.some(c => String(c).toLowerCase().includes(q))) : flat.rows;
    sum.innerHTML =
      '<span class="badge badge-neutral">Source: VW Resource Manager</span>' +
      '<span class="badge badge-neutral">' + escapeHtml(SCH.activeWs.name) + '</span>' +
      '<span class="badge badge-accent num">' + rows.length + ' rows · ' + flat.headers.length + ' cols</span>';
    SCH.exportColumns = flat.headers;
    SCH.exportRows = rows;
    SCH.exportStem = SCH.activeWs.name || "vw_report";
    head.innerHTML = '<tr>' + flat.headers.map(h => '<th>' + escapeHtml(h) + '</th>').join("") + '</tr>';
    body.innerHTML = rows.length ? rows.map(r =>
      '<tr>' + r.map(c => '<td>' + escapeHtml(c) + '</td>').join("") + '</tr>'
    ).join("") : '<tr><td colspan="' + Math.max(1, flat.headers.length) + '" class="muted">No matching report rows.</td></tr>';
  }

  async function loadScheduleData() {
    $("schAlert").innerHTML = "";
    populateScheduleLayerPickers();
    const selDesignLayer = ($("schDesignLayerSel") && $("schDesignLayerSel").value) || "";
    if (SCH.kind === "finishes") {
      const finPayload = selDesignLayer ? { layers: [selDesignLayer] } : {};
      const res = await postJson("/api/takeoff/room-finishes", finPayload);
      if (!res.ok) {
        $("schAlert").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Failed loading room finishes") + '</div>';
        return;
      }
      SCH.finishesData = res;
      SCH.loaded.finishes = true;
      renderSchedules();
      addLog("Loaded Room Finishes from Design Layers (" + (res.rollup_count || 0) + " materials, " + (res.rooms_count || 0) + " rooms)");
      return;
    }

    if (SCH.kind === "boq") {
      const res = await postJson("/api/boq/load", {
        include_existing: $("ffeIncludeExisting") ? $("ffeIncludeExisting").checked : false
      });
      if (!res.ok) {
        $("schAlert").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Failed loading Quantities") + '</div>';
        return;
      }
      SCH.boqData = res;
      SCH.boqSection = "";
      SCH.loaded.boq = true;
      renderSchedules();
      addLog("Loaded Quantities (" + (res.item_count || 0) + " lines" + ((res.vw_reports && res.vw_reports.length) ? (", " + res.vw_reports.length + " VW Report(s) found") : "") + ")");
      return;
    }

    if (SCH.kind === "joinery") {
      const res = await postJson("/api/joinery/load", {});
      if (!res.ok) {
        $("schAlert").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Failed loading Millwork schedule") + '</div>';
        return;
      }
      SCH.joineryData = res;
      SCH.loaded.joinery = true;
      renderSchedules();
      addLog("Loaded Millwork (" + (res.total_units || 0) + " units, " + (res.unique_types || 0) + " types)");
      return;
    }

    if (SCH.kind === "ffe") {
      const sheetSel = $("ffeSheetSel") ? $("ffeSheetSel").value : "__all_sheets__";
      const res = await postJson("/api/ffe/load", {
        sheet_layer: sheetSel,
        include_2d_geometry: $("ffeInclude2d").checked,
        include_existing: $("ffeIncludeExisting").checked,
        auto_generate_codes: false
      });
      if (!res.ok) {
        $("schAlert").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Failed loading FF&E schedule") + '</div>';
        return;
      }
      SCH.ffeData = res;
      SCH.loaded.ffe = true;
      SCH.stagedEdits = {};
      updateSyncButtonState();
      if (Array.isArray(res.sheet_layers_available) || Array.isArray(res.sheet_layer_choices)) {
        populateScheduleLayerPickers(res.sheet_layers_available, res.sheet_layer_choices);
      }
      renderSchedules();
      addLog("Loaded FF&E schedule (" + (res.total_instances || 0) + " items, " + (res.unique_types || 0) + " unique types)");
      return;
    }

    if (SCH.kind === "worksheets") {
      const res = await postJson("/api/schedules/load", { kind: "worksheets" });
      if (!res.ok) {
        $("schAlert").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Failed loading VW Reports") + '</div>';
        return;
      }
      SCH.worksheets = res.worksheets || [];
      SCH.loaded.worksheets = true;
      $("schWsSel").innerHTML = SCH.worksheets.map(w =>
        '<option value="' + escapeHtml(w.name) + '">' + escapeHtml(w.name) + ' (' + w.rows + '×' + w.cols + (w.placed ? '' : ' · Resource Mgr') + ')</option>'
      ).join("") || '<option value="">No VW Reports found in Resource Manager</option>';
      if (SCH.worksheets.length) {
        const wsRes = await postJson("/api/schedules/load", { kind: "worksheet", name: $("schWsSel").value });
        SCH.activeWs = wsRes.ok ? wsRes : null;
      } else {
        SCH.activeWs = null;
      }
      renderSchedules();
      addLog("Loaded " + SCH.worksheets.length + " VW Report(s)");
      return;
    }

    const spPayload = { kind: SCH.kind };
    if (SCH.kind === "spaces" && selDesignLayer) spPayload.layers = [selDesignLayer];
    const res = await postJson("/api/schedules/load", spPayload);
    if (!res.ok) {
      $("schAlert").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Failed loading schedule") + '</div>';
      return;
    }
    if (SCH.kind === "spaces") { SCH.spaces = res.spaces || []; SCH.loaded.spaces = true; }
    if (SCH.kind === "openings") { SCH.openings = res.openings || []; SCH.loaded.openings = true; }
    renderSchedules();
    addLog("Loaded " + SCH.kind + " schedule (" + (res.count || 0) + ")");
  }

  async function switchScheduleKind(nextKind) {
    await restoreScheduleDraftIfNeeded();
    SCH.kind = nextKind;
    if (nextKind !== "boq" && nextKind !== "worksheets") {
      SCH.lastSubKind = nextKind;
    }
    _schSyncToolbarVisibility();
    // Preserve already-loaded or draft-restored work — NEVER wipe user input on tab switch!
    if (SCH.loaded[SCH.kind]) {
      renderSchedules();
    } else {
      renderSchedules();
      await withBusy($("btnSchLoad"), "Loading…", loadScheduleData);
    }
  }

  if ($("schMainSeg")) {
    $("schMainSeg").addEventListener("click", (e) => {
      const btn = e.target.closest("button[data-main]");
      if (!btn) return;
      const m = btn.dataset.main;
      if (m === "quantities") switchScheduleKind("boq");
      else if (m === "reports") switchScheduleKind("worksheets");
      else switchScheduleKind(SCH.lastSubKind || "spaces");
    });
  }

  $("schKindSeg").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-kind]");
    if (!btn) return;
    switchScheduleKind(btn.dataset.kind);
  });

  if ($("btnSchSaveDraft")) {
    $("btnSchSaveDraft").addEventListener("click", () => withBusy($("btnSchSaveDraft"), "Saving…", () => saveScheduleDraft(true)));
  }

  async function importVwReportIntoQuantities(reportName) {
    if (!reportName) { showToast("Select a VW Report first"); return; }
    const res = await postJson("/api/boq/import-report", { name: reportName });
    if (!res.ok) {
      $("schAlert").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Could not import VW Report") + '</div>';
      return;
    }
    const newItems = res.items || [];
    if (!newItems.length) {
      showToast("No quantity rows detected in '" + reportName + "'");
      return;
    }
    if (!SCH.boqData) SCH.boqData = { items: [], item_count: 0, vw_reports: [] };
    if (!Array.isArray(SCH.boqData.items)) SCH.boqData.items = [];
    // Replace previous import from the same report name to avoid duplicates
    const srcTag = "VW Report: " + reportName;
    SCH.boqData.items = SCH.boqData.items.filter(it => it.source !== srcTag).concat(newItems);
    SCH.boqData.item_count = SCH.boqData.items.length;
    SCH.loaded.boq = true;
    SCH.kind = "boq";
    _schSyncToolbarVisibility();
    renderSchedules();
    scheduleAutoSave();
    showToast("Imported " + newItems.length + " line(s) from VW Report: " + reportName);
    addLog("Imported " + newItems.length + " rows from VW Report '" + reportName + "' into Quantities");
  }

  if ($("schVwReportsBanner")) {
    $("schVwReportsBanner").addEventListener("click", (e) => {
      const btn = e.target.closest("button[data-import-vw-rpt]");
      if (!btn) return;
      withBusy(btn, "Importing…", () => importVwReportIntoQuantities(btn.dataset.importVwRpt));
    });
  }
  if ($("btnWsImportToQty")) {
    $("btnWsImportToQty").addEventListener("click", () => {
      const nm = $("schWsSel") ? $("schWsSel").value : "";
      withBusy($("btnWsImportToQty"), "Importing…", () => importVwReportIntoQuantities(nm));
    });
  }

  function addManualScheduleRow() {
    if (SCH.kind === "boq") {
      if (!SCH.boqData) SCH.boqData = { items: [], item_count: 0 };
      if (!Array.isArray(SCH.boqData.items)) SCH.boqData.items = [];
      SCH.boqData.items.push({
        section: "05 Custom",
        code: "CST-" + String(SCH.boqData.items.length + 1).padStart(2, "0"),
        description: "",
        unit: "ls",
        qty: 1,
        waste_pct: 0,
        unit_rate: null,
        source: "Manual"
      });
      SCH.loaded.boq = true;
      renderSchedules();
      scheduleAutoSave();
      showToast("Added manual quantity line");
      return;
    }
    if (SCH.kind === "ffe") {
      if (!SCH.ffeData) SCH.ffeData = { schedule: [], by_category: [], by_room: [], total_instances: 0, unique_types: 0 };
      if (!Array.isArray(SCH.ffeData.schedule)) SCH.ffeData.schedule = [];
      SCH.ffeData.schedule.push({
        code: "", category: "Manual Entry", item_name: "", description: "",
        rooms: "", placement_location: "", tags: "", dimensions: "", snap_b64: "",
        layer: "", class: "", width_mm: null, depth_mm: null, height_mm: null,
        qty: 1, manufacturer: "", model: "", finish: "", finish_code: "",
        supplier: "", lead_time: "", phase: "", unit_cost: null, total_cost: null,
        notes: "", source_kind: "manual", has_record: false, uuids: []
      });
      SCH.loaded.ffe = true;
      recomputeFfeRollups();
      renderSchedules();
      scheduleAutoSave();
      showToast("Added blank FF&E row");
      return;
    }
    if (SCH.kind === "spaces") {
      SCH.spaces.push({ number: "", name: "", layer: "", area_m2: null, perimeter_m: null, class: "Manual", uuid: "" });
      SCH.loaded.spaces = true;
      renderSchedules();
      scheduleAutoSave();
      showToast("Added blank room row");
      return;
    }
    if (SCH.kind === "finishes") {
      if (!SCH.finishesData) SCH.finishesData = { rooms: [], rollup: [], total_floor_area_m2: 0, total_wall_area_m2: 0 };
      if (!Array.isArray(SCH.finishesData.rooms)) SCH.finishesData.rooms = [];
      SCH.finishesData.rooms.push({ number: "", name: "", area_m2: 0, wall_area_m2: 0, floor_finish: "", baseboard_finish: "", wall_finish: "", ceiling_finish: "", uuid: "" });
      SCH.loaded.finishes = true;
      renderSchedules();
      scheduleAutoSave();
      showToast("Added blank room finish row");
      return;
    }
    if (SCH.kind === "openings") {
      SCH.openings.push({ id: "", kind: "door", layer: "", width: null, height: null, in_wall: false, class: "Manual", uuid: "" });
      SCH.loaded.openings = true;
      renderSchedules();
      scheduleAutoSave();
      showToast("Added blank door/window row");
      return;
    }
    if (SCH.kind === "joinery") {
      if (!SCH.joineryData) SCH.joineryData = { schedule: [], total_units: 0, unique_types: 0 };
      if (!Array.isArray(SCH.joineryData.schedule)) SCH.joineryData.schedule = [];
      SCH.joineryData.schedule.push({ code: "", kind: "Millwork", item_name: "", rooms: "", dimensions: "", width_mm: 0, depth_mm: 0, height_mm: 0, qty: 1, door_finish: "", hardware: "", uuids: [] });
      SCH.loaded.joinery = true;
      renderSchedules();
      scheduleAutoSave();
      showToast("Added blank millwork row");
    }
  }
  if ($("btnSchAddRow")) $("btnSchAddRow").addEventListener("click", addManualScheduleRow);

  if ($("ffeSheetSel")) {
    $("ffeSheetSel").addEventListener("change", () => { if (SCH.kind === "ffe") withBusy($("btnSchLoad"), "Loading…", loadScheduleData); });
  }
  if ($("schDesignLayerSel")) {
    $("schDesignLayerSel").addEventListener("change", () => {
      if (SCH.kind === "spaces" || SCH.kind === "finishes") withBusy($("btnSchLoad"), "Loading…", loadScheduleData);
    });
  }
  $("ffeInclude2d").addEventListener("change", () => { if (SCH.kind === "ffe") withBusy($("btnSchLoad"), "Loading…", loadScheduleData); });
  $("ffeIncludeExisting").addEventListener("change", () => { if (SCH.kind === "ffe") withBusy($("btnSchLoad"), "Loading…", loadScheduleData); });

  let _ffeSnapUploadIdx = -1;
  async function snapFfeRow(origIdx) {
    if (!SCH.ffeData || !SCH.ffeData.schedule) return false;
    const row = SCH.ffeData.schedule[origIdx];
    if (!row || !row.uuids || !row.uuids.length) return false;
    const res = await postJson("/api/ffe/snap-item", { uuid: row.uuids[0], width: 320, height: 240 });
    if (!res.ok || !res.snap_b64) {
      showToast((res.error && res.error.message) || "Snap capture failed");
      return false;
    }
    row.snap_b64 = res.snap_b64;
    renderSchedules();
    return true;
  }

  if ($("btnFfeSnapAll")) {
    $("btnFfeSnapAll").addEventListener("click", () => withBusy($("btnFfeSnapAll"), "Snapping…", async () => {
      if (!SCH.ffeData || !SCH.ffeData.schedule || !SCH.ffeData.schedule.length) {
        showToast("Load the FF&E schedule first");
        return;
      }
      let snapped = 0;
      for (let i = 0; i < SCH.ffeData.schedule.length; i++) {
        const r = SCH.ffeData.schedule[i];
        if (r && r.uuids && r.uuids.length && !r.snap_b64) {
          const ok = await snapFfeRow(i);
          if (ok) snapped++;
        }
      }
      showToast(snapped ? ("Captured " + snapped + " item snap(s)") : "All items already have snaps (or no linked VW objects)");
    }));
  }

  if ($("btnFfeAddRow")) {
    $("btnFfeAddRow").addEventListener("click", () => {
      if (!SCH.ffeData) {
        SCH.ffeData = { schedule: [], by_category: [], by_room: [], total_instances: 0, unique_types: 0 };
      }
      if (!Array.isArray(SCH.ffeData.schedule)) SCH.ffeData.schedule = [];
      SCH.ffeData.schedule.push({
        code: "", category: "Manual Entry", item_name: "", description: "",
        rooms: "", placement_location: "", tags: "", dimensions: "", snap_b64: "",
        layer: "", class: "", width_mm: null, depth_mm: null, height_mm: null,
        qty: 1, manufacturer: "", model: "", finish: "", finish_code: "",
        supplier: "", lead_time: "", phase: "", unit_cost: null, total_cost: null,
        notes: "", source_kind: "manual", has_record: false, uuids: []
      });
      recomputeFfeRollups();
      renderSchedules();
      showToast("Added blank FF&E row");
    });
  }

  if ($("ffeSnapFileInput")) {
    $("ffeSnapFileInput").addEventListener("change", (ev) => {
      const f = ev.target.files && ev.target.files[0];
      if (!f || _ffeSnapUploadIdx < 0 || !SCH.ffeData || !SCH.ffeData.schedule) return;
      const row = SCH.ffeData.schedule[_ffeSnapUploadIdx];
      if (!row) return;
      const reader = new FileReader();
      reader.onload = () => {
        row.snap_b64 = String(reader.result || "");
        renderSchedules();
        showToast("Attached snap photo");
      };
      reader.readAsDataURL(f);
      ev.target.value = "";
    });
  }

  $("btnFfeMakeWs").addEventListener("click", () => withBusy($("btnFfeMakeWs"), "Creating…", async () => {
    if (!SCH.ffeData || !SCH.ffeData.schedule || !SCH.ffeData.schedule.length) {
      showToast("Load the FF&E schedule first");
      return;
    }
    const res = await postJson("/api/ffe/create-worksheet", {
      name: "FF&E Schedule",
      schedule: SCH.ffeData.schedule
    });
    if (!res.ok) {
      $("schAlert").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Could not create Vectorworks worksheet") + '</div>';
      return;
    }
    $("schAlert").innerHTML = '<div class="banner ok"><strong>Created Vectorworks Worksheet: ' + escapeHtml(res.worksheet) + '</strong> (' + escapeHtml(res.rows) + ' FF&amp;E rows).</div>';
    showToast("Created VW Worksheet: " + res.worksheet);
    addLog("Created VW FF&E Worksheet (" + res.rows + " rows)");
  }));

  $("btnSchLoad").addEventListener("click", () => withBusy($("btnSchLoad"), "Loading…", loadScheduleData));
  $("schSearch").addEventListener("input", renderSchedules);
  $("schWsSel").addEventListener("change", async () => {
    const nm = $("schWsSel").value;
    if (!nm) return;
    const wsRes = await postJson("/api/schedules/load", { kind: "worksheet", name: nm });
    SCH.activeWs = wsRes.ok ? wsRes : null;
    renderSchedules();
  });

  $("schSummaryBar").addEventListener("click", (e) => {
    const boqPill = e.target.closest("button[data-boq-sec]");
    if (boqPill && SCH.kind === "boq") {
      SCH.boqSection = boqPill.dataset.boqSec || "";
      renderSchedules();
      return;
    }
    const pill = e.target.closest("button[data-ffe-cat]");
    if (!pill || SCH.kind !== "ffe") return;
    SCH.ffeCategory = pill.dataset.ffeCat || "";
    renderSchedules();
  });

  $("schTableHead").addEventListener("click", (e) => {
    const th = e.target.closest("th[data-ffe-sort]");
    if (!th || SCH.kind !== "ffe") return;
    const col = th.dataset.ffeSort;
    if (SCH.ffeSortCol === col) SCH.ffeSortDir = -SCH.ffeSortDir;
    else { SCH.ffeSortCol = col; SCH.ffeSortDir = 1; }
    renderSchedules();
  });

  $("schTableBody").addEventListener("input", (e) => {
    // 1. Rooms & Spaces inline edit
    const spInp = e.target.closest("[data-sp-fld]");
    if (spInp) {
      const tr = spInp.closest("tr[data-sp-idx]");
      const idx = tr ? Number(tr.dataset.spIdx) : -1;
      const sp = idx >= 0 ? SCH.spaces[idx] : null;
      if (sp) {
        const fld = spInp.dataset.spFld;
        if (fld === "area_m2" || fld === "perimeter_m") {
          sp[fld] = spInp.value.trim() === "" ? null : Number(spInp.value);
        } else {
          sp[fld] = spInp.value;
          if (sp.uuid && (fld === "number" || fld === "name")) {
            stageScheduleEdit("spaces", idx, sp, fld, spInp.value);
            const ed = SCH.stagedEdits["spaces:" + idx];
            spInp.classList.toggle("is-dirty", !!(ed && ed.changes && Object.prototype.hasOwnProperty.call(ed.changes, fld)));
          }
        }
        scheduleAutoSave();
      }
      return;
    }

    // 2. Room Finishes inline edit
    const finInp = e.target.closest("[data-fin-fld]");
    if (finInp && SCH.finishesData && Array.isArray(SCH.finishesData.rooms)) {
      const tr = finInp.closest("tr[data-fin-idx]");
      const idx = tr ? Number(tr.dataset.finIdx) : -1;
      const r = idx >= 0 ? SCH.finishesData.rooms[idx] : null;
      if (r) {
        const fld = finInp.dataset.finFld;
        if (fld === "area_m2" || fld === "wall_area_m2") {
          r[fld] = finInp.value.trim() === "" ? 0 : Number(finInp.value);
        } else {
          r[fld] = finInp.value;
          if (r.uuid && (fld === "floor_finish" || fld === "wall_finish" || fld === "ceiling_finish" || fld === "number" || fld === "name")) {
            stageScheduleEdit("spaces", idx, r, fld, finInp.value);
            const ed = SCH.stagedEdits["spaces:" + idx];
            finInp.classList.toggle("is-dirty", !!(ed && ed.changes && Object.prototype.hasOwnProperty.call(ed.changes, fld)));
          }
        }
        scheduleAutoSave();
      }
      return;
    }

    // 3. Doors & Windows inline edit
    const opInp = e.target.closest("[data-op-fld]");
    if (opInp) {
      const tr = opInp.closest("tr[data-op-idx]");
      const idx = tr ? Number(tr.dataset.opIdx) : -1;
      const op = idx >= 0 ? SCH.openings[idx] : null;
      if (op) {
        const fld = opInp.dataset.opFld;
        if (fld === "width" || fld === "height") {
          op[fld] = opInp.value.trim() === "" ? null : Number(opInp.value);
        } else {
          op[fld] = opInp.value;
          if (op.uuid && fld === "id") {
            stageScheduleEdit("openings", idx, op, "id_tag", opInp.value);
            const ed = SCH.stagedEdits["openings:" + idx];
            opInp.classList.toggle("is-dirty", !!(ed && ed.changes && Object.prototype.hasOwnProperty.call(ed.changes, "id_tag")));
          }
        }
        scheduleAutoSave();
      }
      return;
    }

    // 4. Millwork inline edit
    const jnInp = e.target.closest("[data-jn-fld]");
    if (jnInp && SCH.joineryData && Array.isArray(SCH.joineryData.schedule)) {
      const tr = jnInp.closest("tr[data-jn-idx]");
      const idx = tr ? Number(tr.dataset.jnIdx) : -1;
      const it = idx >= 0 ? SCH.joineryData.schedule[idx] : null;
      if (it) {
        const fld = jnInp.dataset.jnFld;
        it[fld] = fld === "qty" ? Math.max(0, Math.round(Number(jnInp.value) || 0)) : jnInp.value;
        scheduleAutoSave();
      }
      return;
    }

    // 5. Quantities inline edit
    const boqInp = e.target.closest("[data-boq-fld]");
    if (boqInp && SCH.boqData && SCH.boqData.items) {
      const tr = boqInp.closest("tr[data-boq-idx]");
      if (!tr) return;
      const idx = Number(tr.dataset.boqIdx);
      const it = SCH.boqData.items[idx];
      if (!it) return;
      const fld = boqInp.dataset.boqFld;
      if (fld === "qty" || fld === "waste_pct") {
        it[fld] = boqInp.value.trim() === "" ? 0 : Math.max(0, Number(boqInp.value) || 0);
      } else if (fld === "unit_rate") {
        it.unit_rate = boqInp.value.trim() === "" ? null : Number(boqInp.value);
      } else {
        it[fld] = boqInp.value;
      }
      const tot = _boqComputeTotals();
      const billTd = tr.querySelector("[data-boq-bill]");
      const totTd = tr.querySelector("[data-boq-total]");
      if (billTd) billTd.textContent = Number(it._bill_qty || 0).toFixed(2);
      if (totTd) totTd.innerHTML = '<strong>' + (it._line_total != null ? escapeHtml(_boqFormatMoney(it._line_total, tot.cur)) : '<span class="muted">—</span>') + '</strong>';
      if ($("schExtraHost")) {
        $("schExtraHost").innerHTML =
          '<div class="boq-kpi-strip">' +
            '<div class="boq-kpi"><div class="boq-kpi-lbl">Direct Subtotal</div><div class="boq-kpi-val">' + escapeHtml(_boqFormatMoney(tot.direct, tot.cur)) + '</div></div>' +
            '<div class="boq-kpi"><div class="boq-kpi-lbl">Contingency (' + tot.contPct + '%)</div><div class="boq-kpi-val">' + escapeHtml(_boqFormatMoney(tot.cont, tot.cur)) + '</div></div>' +
            '<div class="boq-kpi"><div class="boq-kpi-lbl">O&amp;P (' + tot.ohPct + '%)</div><div class="boq-kpi-val">' + escapeHtml(_boqFormatMoney(tot.oh, tot.cur)) + '</div></div>' +
            '<div class="boq-kpi"><div class="boq-kpi-lbl">Excl. VAT / BTW</div><div class="boq-kpi-val">' + escapeHtml(_boqFormatMoney(tot.exclVat, tot.cur)) + '</div></div>' +
            '<div class="boq-kpi"><div class="boq-kpi-lbl">VAT / BTW (' + tot.vatPct + '%)</div><div class="boq-kpi-val">' + escapeHtml(_boqFormatMoney(tot.vat, tot.cur)) + '</div></div>' +
            '<div class="boq-kpi boq-kpi-total"><div class="boq-kpi-lbl">Grand Total (Incl. VAT)</div><div class="boq-kpi-val">' + escapeHtml(_boqFormatMoney(tot.grand, tot.cur)) + '</div></div>' +
          '</div>';
      }
      scheduleAutoSave();
      return;
    }

    // 6. FF&E inline edit
    const inp = e.target.closest("[data-ffe-fld]");
    if (!inp || !SCH.ffeData || !SCH.ffeData.schedule) return;
    const tr = inp.closest("tr[data-ffe-idx]");
    if (!tr) return;
    const idx = Number(tr.dataset.ffeIdx);
    const row = SCH.ffeData.schedule[idx];
    if (!row) return;
    const fld = inp.dataset.ffeFld;
    let newVal = inp.value;
    if (fld === "unit_cost") {
      newVal = inp.value.trim() === "" ? null : Number(inp.value);
      stageScheduleEdit("ffe", idx, row, fld, newVal);
      row.unit_cost = newVal;
      recomputeFfeRollups();
    } else if (fld === "qty") {
      newVal = inp.value.trim() === "" ? 0 : Math.max(0, Math.round(Number(inp.value) || 0));
      stageScheduleEdit("ffe", idx, row, fld, newVal);
      row.qty = newVal;
      recomputeFfeRollups();
    } else if (fld === "placement_location") {
      stageScheduleEdit("ffe", idx, row, fld, newVal);
      row.placement_location = newVal;
      row.rooms = newVal;
    } else {
      stageScheduleEdit("ffe", idx, row, fld, newVal);
      row[fld] = newVal;
    }
    const ed = SCH.stagedEdits["ffe:" + idx];
    inp.classList.toggle("is-dirty", !!(ed && ed.changes && Object.prototype.hasOwnProperty.call(ed.changes, fld)));
    scheduleAutoSave();
  });

  // BoQ toolbar controls (Currency / Contingency / O&P / VAT / Add Line / Rate Card)
  ["boqCurrencySel", "boqContPct", "boqOhPct", "boqVatPct"].forEach(id => {
    if ($(id)) $(id).addEventListener("input", () => { if (SCH.kind === "boq") renderSchedules(); });
    if ($(id)) $(id).addEventListener("change", () => { if (SCH.kind === "boq") renderSchedules(); });
  });
  if ($("btnBoqAddRow")) {
    $("btnBoqAddRow").addEventListener("click", () => {
      if (!SCH.boqData) SCH.boqData = { items: [], item_count: 0 };
      if (!Array.isArray(SCH.boqData.items)) SCH.boqData.items = [];
      SCH.boqData.items.push({
        section: "05 Custom",
        code: "CST-" + String(SCH.boqData.items.length + 1).padStart(2, "0"),
        description: "",
        unit: "ls",
        qty: 1,
        waste_pct: 0,
        unit_rate: null,
        source: "Manual"
      });
      renderSchedules();
      showToast("Added custom BoQ line item");
    });
  }
  if ($("btnBoqSaveRates")) {
    $("btnBoqSaveRates").addEventListener("click", () => {
      const items = (SCH.boqData && SCH.boqData.items) || [];
      let card = {};
      try { card = JSON.parse(localStorage.getItem("vw_boq_rate_card") || "{}"); } catch (_) {}
      let saved = 0;
      items.forEach(it => {
        if (it.unit_rate != null && it.unit_rate !== "" && !Number.isNaN(Number(it.unit_rate))) {
          if (it.code) { card["code:" + it.code.toLowerCase()] = Number(it.unit_rate); saved++; }
          if (it.description) { card["desc:" + it.description.toLowerCase().slice(0, 60)] = Number(it.unit_rate); }
        }
      });
      try { localStorage.setItem("vw_boq_rate_card", JSON.stringify(card)); } catch (_) {}
      showToast(saved ? ("Saved " + saved + " unit rate(s) to studio rate card") : "Enter at least one unit rate first");
    });
  }
  if ($("btnBoqApplyRates")) {
    $("btnBoqApplyRates").addEventListener("click", () => {
      const items = (SCH.boqData && SCH.boqData.items) || [];
      let card = {};
      try { card = JSON.parse(localStorage.getItem("vw_boq_rate_card") || "{}"); } catch (_) {}
      let applied = 0;
      items.forEach(it => {
        if (it.unit_rate == null || it.unit_rate === "") {
          const byCode = it.code ? card["code:" + it.code.toLowerCase()] : undefined;
          const byDesc = it.description ? card["desc:" + it.description.toLowerCase().slice(0, 60)] : undefined;
          if (byCode != null) { it.unit_rate = byCode; applied++; }
          else if (byDesc != null) { it.unit_rate = byDesc; applied++; }
        }
      });
      renderSchedules();
      showToast(applied ? ("Applied " + applied + " saved rate(s)") : "No matching saved rates found in rate card");
    });
  }

  // Staged Schedule -> Vectorworks Sync Modal
  function closeSchSyncModal() {
    if ($("schSyncModal")) $("schSyncModal").classList.add("hidden");
  }
  if ($("btnSchSyncClose")) $("btnSchSyncClose").addEventListener("click", closeSchSyncModal);
  if ($("btnSchSyncCancel")) $("btnSchSyncCancel").addEventListener("click", closeSchSyncModal);
  if ($("btnSchDiscardEdits")) {
    $("btnSchDiscardEdits").addEventListener("click", () => {
      SCH.stagedEdits = {};
      updateSyncButtonState();
      withBusy($("btnSchLoad"), "Reloading…", loadScheduleData);
      showToast("Discarded staged edits");
    });
  }
  if ($("btnSchSyncVw")) {
    $("btnSchSyncVw").addEventListener("click", () => withBusy($("btnSchSyncVw"), "Previewing…", async () => {
      const editsList = Object.values(SCH.stagedEdits).filter(ed => ed && ed.changes && Object.keys(ed.changes).length);
      if (!editsList.length) { showToast("No staged schedule edits to push"); return; }
      const kind = editsList[0].kind || SCH.kind || "ffe";
      const payload = {
        kind: kind,
        edits: editsList.map(ed => ({
          row_label: ed.row_label,
          source_kind: ed.source_kind,
          uuids: ed.uuids,
          sheet_nums: ed.sheet_nums,
          old_code: ed.old_code,
          old_name: ed.old_name,
          changes: ed.changes
        }))
      };
      const res = await postJson("/api/schedules/sync-preview", payload);
      if (!res.ok) {
        $("schAlert").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Preview failed") + '</div>';
        return;
      }
      SCH.lastSyncPreview = { payload: payload, res: res };
      if ($("schSyncWarnings")) {
        $("schSyncWarnings").innerHTML = (res.warnings || []).length
          ? '<div class="banner warn">' + (res.warnings || []).map(w => '<div>' + escapeHtml(w) + '</div>').join("") + '</div>'
          : "";
      }
      if ($("schSyncCrossRefs")) {
        const xrs = res.cross_refs || [];
        $("schSyncCrossRefs").innerHTML = xrs.length
          ? '<div class="banner" style="display:flex;flex-direction:column;gap:6px;">' +
              '<div><strong>Found ' + xrs.length + ' cross-reference callout(s) on other sheets:</strong></div>' +
              '<label class="switch-wrap" style="gap:6px;"><input type="checkbox" id="chkSyncCrossRefs" checked><span>Also update cross-reference callouts (' + escapeHtml(xrs.map(x => "Sheet " + x.sheet).join(", ")) + ')</span></label>' +
            '</div>'
          : "";
      }
      const actions = res.actions || [];
      if ($("schSyncDiffBody")) {
        $("schSyncDiffBody").innerHTML = actions.length ? actions.map(a =>
          '<tr>' +
            '<td class="mono"><strong>' + escapeHtml(a.row) + '</strong></td>' +
            '<td class="mono">' + escapeHtml(a.field) + '</td>' +
            '<td class="muted">' + escapeHtml(a.before || "—") + '</td>' +
            '<td><strong>' + escapeHtml(a.after || "—") + '</strong></td>' +
            '<td class="mono" style="font-size:11px;">' + escapeHtml(a.target) + '</td>' +
          '</tr>'
        ).join("") : '<tr><td colspan="5" class="muted">No Vectorworks targets matched (schedule-only changes or manual rows).</td></tr>';
      }
      if ($("schSyncModalSub")) {
        $("schSyncModalSub").textContent = actions.length + " Vectorworks update(s) ready — applied in 1 atomic Undo event.";
      }
      if ($("schSyncModal")) $("schSyncModal").classList.remove("hidden");
    }));
  }
  if ($("btnSchSyncConfirm")) {
    $("btnSchSyncConfirm").addEventListener("click", () => withBusy($("btnSchSyncConfirm"), "Applying…", async () => {
      if (!SCH.lastSyncPreview) return;
      const body = Object.assign({}, SCH.lastSyncPreview.payload, {
        update_cross_refs: !!($("chkSyncCrossRefs") && $("chkSyncCrossRefs").checked)
      });
      const res = await postJson("/api/schedules/sync-apply", body);
      if (!res.ok) {
        if ($("schSyncWarnings")) {
          $("schSyncWarnings").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Apply failed") + '</div>';
        }
        return;
      }
      closeSchSyncModal();
      SCH.stagedEdits = {};
      updateSyncButtonState();
      $("schAlert").innerHTML = '<div class="banner ok"><strong>Pushed ' + escapeHtml(res.applied_count || 0) + ' update(s) to Vectorworks</strong> in 1 Undo event. Press ⌘Z in VW (or Undo in sidebar) to revert.</div>';
      showToast("Pushed " + (res.applied_count || 0) + " change(s) to Vectorworks");
      addLog("Pushed " + (res.applied_count || 0) + " schedule edit(s) to Vectorworks");
      await loadScheduleData();
    }));
  }

  $("schTableBody").addEventListener("click", async (e) => {
    const boqDel = e.target.closest("button[data-boq-del]");
    if (boqDel && SCH.boqData && Array.isArray(SCH.boqData.items)) {
      const idx = Number(boqDel.dataset.boqDel);
      if (idx >= 0 && idx < SCH.boqData.items.length) {
        SCH.boqData.items.splice(idx, 1);
        renderSchedules();
        scheduleAutoSave();
      }
      return;
    }
    const spDel = e.target.closest("button[data-sp-del]");
    if (spDel) {
      const idx = Number(spDel.dataset.spDel);
      if (idx >= 0 && idx < SCH.spaces.length) { SCH.spaces.splice(idx, 1); renderSchedules(); scheduleAutoSave(); }
      return;
    }
    const finDel = e.target.closest("button[data-fin-del]");
    if (finDel && SCH.finishesData && Array.isArray(SCH.finishesData.rooms)) {
      const idx = Number(finDel.dataset.finDel);
      if (idx >= 0 && idx < SCH.finishesData.rooms.length) { SCH.finishesData.rooms.splice(idx, 1); renderSchedules(); scheduleAutoSave(); }
      return;
    }
    const opDel = e.target.closest("button[data-op-del]");
    if (opDel) {
      const idx = Number(opDel.dataset.opDel);
      if (idx >= 0 && idx < SCH.openings.length) { SCH.openings.splice(idx, 1); renderSchedules(); scheduleAutoSave(); }
      return;
    }
    const jnDel = e.target.closest("button[data-jn-del]");
    if (jnDel && SCH.joineryData && Array.isArray(SCH.joineryData.schedule)) {
      const idx = Number(jnDel.dataset.jnDel);
      if (idx >= 0 && idx < SCH.joineryData.schedule.length) { SCH.joineryData.schedule.splice(idx, 1); renderSchedules(); scheduleAutoSave(); }
      return;
    }
    const snapBtn = e.target.closest("[data-ffe-snap]");
    if (snapBtn && SCH.ffeData && SCH.ffeData.schedule) {
      const idx = Number(snapBtn.dataset.ffeSnap);
      await withBusy(snapBtn, "…", async () => {
        const ok = await snapFfeRow(idx);
        if (ok) showToast("Captured snap from Vectorworks");
      });
      return;
    }
    const imgBtn = e.target.closest("[data-ffe-img]");
    if (imgBtn && SCH.ffeData && SCH.ffeData.schedule) {
      _ffeSnapUploadIdx = Number(imgBtn.dataset.ffeImg);
      if ($("ffeSnapFileInput")) $("ffeSnapFileInput").click();
      return;
    }
    const jnBtn = e.target.closest("button[data-jn-sel], button[data-jn-zoom]");
    if (jnBtn && SCH.joineryData && SCH.joineryData.schedule) {
      const idx = Number(jnBtn.dataset.jnSel != null ? jnBtn.dataset.jnSel : jnBtn.dataset.jnZoom);
      const zoom = jnBtn.dataset.jnZoom != null;
      const row = SCH.joineryData.schedule[idx];
      if (row && row.uuids && row.uuids.length) {
        if (zoom && typeof vwLocateObjects === "function") {
          await vwLocateObjects(row.uuids, row.layer || "", (row.code || "joinery") + " (" + row.uuids.length + ")");
        } else {
          const res = await postJson("/api/health/select", { uuids: row.uuids, zoom: zoom });
          showToast(res.ok === false ? "Could not select joinery" : ("Selected " + row.uuids.length + " " + (row.code || "") + " unit(s)"));
        }
      }
      return;
    }
    const ffeBtn = e.target.closest("button[data-ffe-sel], button[data-ffe-zoom]");
    if (ffeBtn && SCH.ffeData && SCH.ffeData.schedule) {
      const idx = Number(ffeBtn.dataset.ffeSel != null ? ffeBtn.dataset.ffeSel : ffeBtn.dataset.ffeZoom);
      const zoom = ffeBtn.dataset.ffeZoom != null;
      const row = SCH.ffeData.schedule[idx];
      if (row && row.uuids && row.uuids.length) {
        if (zoom && typeof vwLocateObjects === "function") {
          await vwLocateObjects(row.uuids, "", (row.code || row.name || "FF&E") + " (" + row.uuids.length + ")");
        } else {
          const res = await postJson("/api/health/select", { uuids: row.uuids, zoom: zoom });
          showToast(res.ok === false ? "Could not select FF&E items" : ("Selected " + row.uuids.length + " " + (row.code || "") + " item(s)"));
        }
      }
      return;
    }
    const saveSp = e.target.closest("button[data-sch-save-sp]");
    if (saveSp) {
      const uuid = saveSp.dataset.schSaveSp;
      const tr = saveSp.closest("tr");
      const num = tr.querySelector("[data-sp-num]").value.trim();
      const name = tr.querySelector("[data-sp-name]").value.trim();
      await withBusy(saveSp, "…", async () => {
        const res = await postJson("/api/schedules/edit-space", { uuid: uuid, number: num, name: name });
        if (!res.ok) {
          showToast((res.error && res.error.message) || "Space update failed");
          return;
        }
        showToast("Updated room " + (num || name));
        addLog("Edited Space " + (num || uuid));
        await loadScheduleData();
      });
      return;
    }
    const saveOp = e.target.closest("button[data-sch-save-op]");
    if (saveOp) {
      const uuid = saveOp.dataset.schSaveOp;
      const tr = saveOp.closest("tr");
      const idVal = tr.querySelector("[data-op-id]").value.trim();
      const wVal = tr.querySelector("[data-op-w]").value.trim();
      const hVal = tr.querySelector("[data-op-h]").value.trim();
      const payload = { uuid: uuid, id_label: idVal };
      if (wVal) payload.width = Number(wVal);
      if (hVal) payload.height = Number(hVal);
      await withBusy(saveOp, "…", async () => {
        const res = await postJson("/api/schedules/edit-opening", payload);
        if (!res.ok) {
          showToast((res.error && res.error.message) || "Opening update failed");
          return;
        }
        showToast("Updated opening " + (idVal || ""));
        addLog("Edited opening " + (idVal || uuid));
        await loadScheduleData();
      });
      return;
    }
    const b = e.target.closest("button[data-sch-sel], button[data-sch-zoom]");
    if (!b) return;
    const uuid = b.dataset.schSel || b.dataset.schZoom;
    const zoom = !!b.dataset.schZoom;
    const res = await postJson("/api/health/select", { uuids: [uuid], zoom: zoom });
    showToast(res.ok === false ? "Could not select object" : (zoom ? "Zoomed to object" : "Selected object"));
  });

  async function exportCurrentSchedule(fmt, btn) {
    const docName = (STATE.status && STATE.status.host_info && STATE.status.host_info.doc_name) || "";
    if (SCH.kind === "finishes") {
      if (!SCH.finishesData) { showToast("Load Room Finishes first"); return; }
      return downloadPostFile("/api/takeoff/room-finishes/export", { format: fmt, takeoff: SCH.finishesData, doc_name: docName }, "Room_Finishes." + fmt, btn, "schAlert");
    }
    if (SCH.kind === "boq") {
      if (!SCH.boqData || !SCH.boqData.items || !SCH.boqData.items.length) {
        showToast("Load Bill of Quantities first");
        return;
      }
      const tot = _boqComputeTotals();
      return downloadPostFile("/api/boq/export", {
        format: fmt,
        boq_data: SCH.boqData,
        doc_name: docName,
        currency: tot.cur,
        contingency_pct: tot.contPct,
        overhead_pct: tot.ohPct,
        vat_pct: tot.vatPct
      }, "Bill_of_Quantities." + fmt, btn, "schAlert");
    }

    if (SCH.kind === "joinery") {
      if (!SCH.joineryData || !SCH.joineryData.schedule || !SCH.joineryData.schedule.length) { showToast("Load Cabinetry & Joinery first"); return; }
      return downloadPostFile("/api/joinery/export", { format: fmt, schedule: SCH.joineryData.schedule, doc_name: docName }, "Joinery_Schedule." + fmt, btn, "schAlert");
    }
    if (SCH.kind === "ffe") {
      if (!SCH.ffeData || !SCH.ffeData.schedule || !SCH.ffeData.schedule.length) {
        showToast("Load the FF&E schedule first");
        return;
      }
      const ffeTmpl = $("schFfeTemplate") ? $("schFfeTemplate").value : "studio_full";
      return downloadPostFile("/api/ffe/export", { format: fmt, ffe_data: SCH.ffeData, doc_name: docName, template: ffeTmpl }, "FFE_Schedule." + fmt, btn, "schAlert");
    }

    if (!SCH.exportRows.length) { showToast("Load a schedule with rows first"); return; }
    if (fmt === "json") {
      const blob = new Blob([JSON.stringify({ columns: SCH.exportColumns, rows: SCH.exportRows }, null, 2)], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = SCH.exportStem + ".json";
      a.click();
      showToast("Exported " + SCH.exportStem + ".json");
      return;
    }
    return downloadPostFile("/api/schedules/export", {
      format: fmt,
      filename_stem: SCH.exportStem,
      title: SCH.exportStem,
      columns: SCH.exportColumns,
      rows: SCH.exportRows
    }, SCH.exportStem + "." + fmt, btn, "schAlert");
  }

  async function downloadPostFile(url, payload, fallbackName, btn, alertId) {
    return withBusy(btn, "Exporting…", async () => {
      try {
        const resp = await fetch(url, {
          method: "POST",
          headers: { "X-VW-Panel-Token": PANEL_TOKEN, "Content-Type": "application/json" },
          body: JSON.stringify(payload)
        });
        if (!resp.ok) {
          let msg = "Export failed (HTTP " + resp.status + ")";
          try { const j = await resp.json(); if (j && j.error && j.error.message) msg = j.error.message; } catch (_) {}
          if (alertId && $(alertId)) $(alertId).innerHTML = '<div class="banner warn">' + escapeHtml(msg) + '</div>';
          return;
        }
        const blob = await resp.blob();
        const cd = resp.headers.get("content-disposition") || "";
        const m = cd.match(/filename="([^"]+)"/);
        const fname = m ? m[1] : fallbackName;
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = fname;
        a.click();
        showToast("Exported " + fname);
        addLog("Exported " + fname);
      } catch (err) {
        if (alertId && $(alertId)) $(alertId).innerHTML = '<div class="banner warn">' + escapeHtml(err) + '</div>';
      }
    });
  }

  $("btnSchExportXlsx").addEventListener("click", () => exportCurrentSchedule("xlsx", $("btnSchExportXlsx")));
  $("btnSchExportCsv").addEventListener("click", () => exportCurrentSchedule("csv", $("btnSchExportCsv")));
  if ($("btnSchExportJson")) $("btnSchExportJson").addEventListener("click", () => exportCurrentSchedule("json", $("btnSchExportJson")));

  // ---- Project Planning (Excel Task Tracker) ----
  const PLAN = { data: null, filter: "mine" };
  function planErr(res, fallback) {
    return '<div class="banner warn">' + escapeHtml((res && res.error && res.error.message) || (res && res.message) || fallback) + '</div>';
  }
  function planStateBadge(ln) {
    if (ln.state === "ready") return '<span class="badge badge-high">Ready</span>';
    if (ln.state === "on hold") return '<span class="badge badge-unavailable">On hold</span>';
    return '<span class="badge badge-medium" title="' + escapeHtml((ln.blocked_by || []).join("; ")) + '">Blocked</span>' +
      '<div class="plan-sub">' + escapeHtml((ln.blocked_by || []).join(", ")) + '</div>';
  }
  function planDue(ln) {
    if (!ln.handover_date) return '<span class="muted">—</span>';
    const d = ln.days_left;
    let tag = "";
    if (d !== null && d !== undefined) {
      const done = ln.drawing_progress === "Complete";
      tag = d < 0 ? (done ? "" : '<div class="plan-sub plan-late">' + (-d) + ' d late</div>')
        : '<div class="plan-sub">' + (d === 0 ? "today" : "in " + d + " d") + '</div>';
    }
    return '<span class="mono">' + escapeHtml(ln.handover_date) + '</span>' + tag;
  }
  function planInDrawing(ln) {
    const d = ln.drawing;
    if (!d) return ln.flag ? '<span class="badge badge-red" title="' + escapeHtml(ln.flag) + '">Not in file</span>' : '<span class="muted">—</span>';
    const bits = [];
    if (d.sheets.length) bits.push(d.sheets.length + " sheet" + (d.sheets.length > 1 ? "s" : "") + ", " + d.viewports + " VP");
    if (d.out_of_date) bits.push('<span class="plan-late">' + d.out_of_date + " out of date</span>");
    if (d.design_layers.length) bits.push(d.design_layers.length + " layer" + (d.design_layers.length > 1 ? "s" : ""));
    if (d.symbols.length) bits.push(d.symbols.length + " symbol" + (d.symbols.length > 1 ? "s" : ""));
    const title = [].concat(d.sheets, d.design_layers, d.symbols).join("\n");
    return '<span title="' + escapeHtml(title) + '">' + bits.join(" · ") + '</span>';
  }
  function planSelect(ln, field, values) {
    const cur = ln[field] || "";
    const sug = field === "drawing_progress" ? (ln.suggest || "") : "";
    const pick = sug || cur;
    const opts = ['<option value="">—</option>'].concat((values || []).map(v =>
      '<option value="' + escapeHtml(v) + '"' + (v === pick ? " selected" : "") + '>' + escapeHtml(v) + '</option>')).join("");
    return '<select class="plan-sel" data-row="' + ln.row + '" data-field="' + field + '" data-orig="' + escapeHtml(cur) + '">' + opts + '</select>' +
      (sug ? '<div class="plan-sub">drawing says ' + escapeHtml(sug) + ' (was ' + escapeHtml(cur || "empty") + ')</div>' : "");
  }
  function planPending() {
    return Array.from(document.querySelectorAll("#planTableHost select.plan-sel"))
      .filter(s => s.value && s.value !== s.dataset.orig)
      .map(s => ({ row: Number(s.dataset.row), field: s.dataset.field, value: s.value, expect: s.dataset.orig || null }));
  }
  function planUpdateWriteBtn() {
    const n = planPending().length;
    $("btnPlanWrite").disabled = !n;
    $("btnPlanWrite").textContent = n ? ("Write " + n + " change" + (n > 1 ? "s" : "") + " to tracker") : "Write to tracker";
  }
  function renderPlan() {
    const r = PLAN.data;
    if (!r) return;
    if (!r.ok) { $("planTableHost").innerHTML = planErr(r, "Could not load the planning"); return; }
    if (!r.linked) {
      $("planLinkInfo").textContent = (r.doc && r.doc.file ? r.doc.file + ": " : "") + "no tracker linked yet. Choose or upload a tracker (.xlsx) above.";
      $("planTableHost").innerHTML = '<div class="empty-state"><div class="empty-state-title">No project tracker linked to this drawing</div><div class="empty-state-sub">Click Choose… to link a master Excel tracker on disk, or Upload .xlsx to import one.</div></div>';
      $("planBatches").innerHTML = ""; $("planWarnHost").innerHTML = ""; $("planSummary").textContent = "—";
      planUpdateWriteBtn();
      return;
    }
    const t = r.tracker || {};
    $("planTracker").value = (r.link && r.link.tracker) || t.path || "";
    $("planGroups").value = ((r.link && r.link.groups) || []).join(", ");
    $("planLinkInfo").innerHTML = escapeHtml((r.doc && r.doc.file) || "This drawing") + ' → <span class="mono">' + escapeHtml(t.title || "") + '</span> · sheet ' +
      escapeHtml(t.sheet || "") + ' · saved ' + escapeHtml((t.modified || "").replace("T", " ")) +
      (r.drawing_connected ? "" : ' · <span class="plan-late">Vectorworks not connected</span>');
    $("planBatches").innerHTML = Object.entries(r.batches || {}).map(([b, c]) =>
      '<span class="plan-pill"><b>' + (/^\d+$/.test(b) ? "Batch " + escapeHtml(b) : escapeHtml(b)) + '</b> ' + c.assets + ' assets · ' + c.ready + ' ready · ' + c.complete + ' drawn</span>').join("");
    const lines = (r.lines || []).filter(ln => PLAN.filter === "all" ? true :
      PLAN.filter === "blocked" ? ln.state === "blocked" : (ln.state === "ready" && ln.kind === "asset"));
    lines.sort((a, b) => (a.handover_date || "9999").localeCompare(b.handover_date || "9999") || a.row - b.row);
    const allowed = t.allowed || {};
    const rows = lines.map(ln =>
      '<tr><td class="mono">' + escapeHtml(ln.code || "—") + '</td>' +
      '<td><strong>' + escapeHtml(ln.name || "") + '</strong><div class="plan-sub">' + escapeHtml(ln.group || "") + (ln.responsible ? " · " + escapeHtml(ln.responsible) : "") + '</div></td>' +
      '<td class="num">' + escapeHtml(ln.batch === null || ln.batch === undefined ? "—" : ln.batch) + '</td>' +
      '<td>' + planDue(ln) + '</td><td>' + planStateBadge(ln) + '</td>' +
      '<td>' + planSelect(ln, "drawing_progress", allowed.drawing_progress) + '</td>' +
      '<td>' + planSelect(ln, "drawing_status", allowed.drawing_status) + '</td>' +
      '<td>' + escapeHtml(ln.review_status || "—") + '</td>' +
      '<td>' + planInDrawing(ln) + '</td>' +
      '<td class="plan-sub">' + escapeHtml(ln.notes || "") + '</td></tr>').join("");
    $("planSummary").textContent = lines.length + " of " + (r.lines || []).length + " assets" +
      (r.suggestions ? " · " + r.suggestions + " progress suggestion(s) from the drawing" : "");
    $("planTableHost").innerHTML = rows ? '<div class="tbl-wrap"><table class="studio-tbl"><thead><tr><th>Code</th><th>Asset</th><th>Batch</th><th>Handover</th>' +
      '<th>State</th><th>Drawing Progress</th><th>Drawing Status</th><th>Review</th><th>In this drawing</th><th>Notes</th></tr></thead><tbody>' + rows + '</tbody></table></div>'
      : '<div class="muted">Nothing in this filter view.</div>';
    const extra = (r.in_drawing_not_in_tracker || []).map(x => x.key + " (" + [].concat(x.sheets, x.design_layers, x.symbols).slice(0, 3).join(", ") + ")");
    const warns = (r.warnings || []).concat(extra.length ? ["In the drawing but not in the tracker: " + extra.join("; ")] : []);
    $("planWarnHost").innerHTML = warns.length ? '<details><summary class="muted">' + warns.length + ' note(s) about the tracker</summary>' +
      warns.map(w => '<div class="plan-sub">' + escapeHtml(w) + '</div>').join("") + '</details>' : "";
    planUpdateWriteBtn();
  }
  async function loadPlan() {
    $("planTableHost").innerHTML = '<div class="banner">Reading the tracker and the drawing…</div>';
    PLAN.data = await postJson("/api/planning/status", {});
    renderPlan();
  }
  $("planTableHost").addEventListener("change", e => { if (e.target.matches("select.plan-sel")) planUpdateWriteBtn(); });
  $("planFilterSeg").addEventListener("click", e => {
    const b = e.target.closest("button"); if (!b) return;
    PLAN.filter = b.dataset.filter;
    document.querySelectorAll("#planFilterSeg button").forEach(x => x.classList.toggle("active", x === b));
    renderPlan();
  });
  $("btnPlanReload").addEventListener("click", () => withBusy($("btnPlanReload"), "Loading…", loadPlan));
  async function pickXlsx(inputId, prompt) {
    showToast("Choose the file in the window that opened");
    const res = await postJson("/api/pick-file", { kind: "xlsx", prompt: prompt, start: $(inputId).value.trim() });
    if (res.ok && res.path) { $(inputId).value = res.path; return res.path; }
    if (!res.cancelled) showToast("Could not open the file window: " + ((res.error && res.error.message) || ""));
    return null;
  }
  $("btnPlanChoose").addEventListener("click", () => pickXlsx("planTracker", "Choose the project task tracker (.xlsx)"));
  $("btnPlanUpload").addEventListener("click", () => $("planUploadInput").click());
  $("planUploadInput").addEventListener("change", async (ev) => {
    const f = ev.target.files && ev.target.files[0];
    if (!f) return;
    const reader = new FileReader();
    reader.onload = async () => {
      const b64 = String(reader.result || "");
      const res = await postJson("/api/planning/upload", { filename: f.name, content_base64: b64, groups: $("planGroups").value });
      if (!res.ok) { $("planTableHost").innerHTML = planErr(res, "Upload failed"); return; }
      if (res.uploaded_path) $("planTracker").value = res.uploaded_path;
      showToast("Uploaded & linked " + f.name);
      addLog("Planning uploaded & linked: " + f.name);
      await loadPlan();
    };
    reader.readAsDataURL(f);
    ev.target.value = "";
  });
  $("btnPlanLink").addEventListener("click", async () => {
    if (!$("planTracker").value.trim() && !(await pickXlsx("planTracker", "Choose the project task tracker (.xlsx)"))) return;
    const res = await postJson("/api/planning/link", { tracker: $("planTracker").value.trim(), groups: $("planGroups").value });
    if (!res.ok) { $("planTableHost").innerHTML = planErr(res, "Could not link the tracker"); return; }
    showToast("Tracker linked to " + ((res.doc && res.doc.file) || "this drawing"));
    addLog("Planning linked: " + res.link.tracker);
    loadPlan();
  });
  $("btnPlanUnlink").addEventListener("click", async () => {
    if (!confirm("Remove the tracker link from this drawing? The tracker itself is not changed.")) return;
    const res = await postJson("/api/planning/link", { unlink: true });
    showToast(res.removed ? "Link removed" : "This drawing had no link");
    loadPlan();
  });
  $("btnPlanWrite").addEventListener("click", async () => {
    const ups = planPending();
    if (!ups.length) return;
    const byRow = {}; ((PLAN.data && PLAN.data.lines) || []).forEach(l => byRow[l.row] = l);
    const list = ups.map(u => (byRow[u.row] ? byRow[u.row].code : "row " + u.row) + ": " + u.field.replace("_", " ") + " → " + u.value).join("\n");
    if (!confirm("Write these changes to the tracker?\n\n" + list + "\n\nA backup copy is kept first. Close the tracker in Excel before writing.")) return;
    const res = await postJson("/api/planning/write", { updates: ups });
    if (!res.ok) { $("planWarnHost").innerHTML = planErr(res, "Write failed"); addLog("Planning write failed"); return; }
    showToast("Wrote " + res.written.length + " cell(s) to the tracker");
    addLog("Planning: wrote " + res.written.length + " cell(s)");
    loadPlan();
  });

  // ---- Pre-Flight Record QA & Two-Way Spreadsheet Sync ----
  const QA = { data: null, syncRows: null, syncRecord: "" };

  async function runRecordQa(recName) {
    const payload = recName ? { record_name: recName } : {};
    const res = await postJson("/api/data/qa-audit", payload);
    if (!res.ok) {
      $("qaSummaryHost").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Record QA failed") + '</div>';
      return;
    }
    QA.data = res;
    const fmts = res.formats || [];
    const activeRec = res.active_record || "";
    const opts = fmts.map(f => '<option value="' + escapeHtml(f.name) + '"' + (f.name === activeRec ? ' selected' : '') + '>' + escapeHtml(f.name) + ' (' + f.count + ' objs · ' + f.fields_count + ' flds)</option>').join("") || '<option value="">No records found</option>';
    $("qaRecordSel").innerHTML = opts;
    $("syncRecordSel").innerHTML = opts;
    if (activeRec) { $("qaRecordSel").value = activeRec; $("syncRecordSel").value = activeRec; }

    const pct = res.completeness_pct || 0;
    $("qaScoreBadge").className = "badge num " + (pct >= 80 ? "badge-high" : (pct >= 50 ? "badge-medium" : "badge-low"));
    $("qaScoreBadge").textContent = pct + "% filled";
    $("qaSummaryHost").innerHTML =
      '<div class="data-health-bar">' +
        '<div class="row">' +
          '<span class="badge badge-neutral num">' + escapeHtml(fmts.length) + ' record formats</span>' +
          '<span class="badge badge-neutral num">' + escapeHtml(res.object_count || 0) + ' instances of ' + escapeHtml(activeRec || "—") + '</span>' +
          '<span class="badge badge-neutral num">' + escapeHtml(res.data_tags_count || 0) + ' Data Tags</span>' +
          '<span class="badge ' + ((res.issues_count || 0) ? 'badge-medium' : 'badge-high') + ' num">' + escapeHtml(res.issues_count || 0) + ' with blank fields</span>' +
        '</div>' +
      '</div>';

    const fstats = res.field_stats || [];
    $("qaFieldsBody").innerHTML = fstats.length ? fstats.map(f =>
      '<tr>' +
        '<td class="mono">' + escapeHtml(f.field) + '</td>' +
        '<td class="num">' + escapeHtml(f.filled) + '</td>' +
        '<td class="num">' + (f.blank ? '<span class="hl-cell-missing">' + escapeHtml(f.blank) + '</span>' : '0') + '</td>' +
        '<td class="num"><span class="badge ' + (f.fill_pct >= 80 ? 'badge-high' : (f.fill_pct >= 40 ? 'badge-medium' : 'badge-low')) + '">' + escapeHtml(f.fill_pct) + '%</span></td>' +
      '</tr>'
    ).join("") : '<tr><td colspan="4" class="muted">No fields found on this record.</td></tr>';

    const issues = res.issues || [];
    if ($("qaFixField")) {
      $("qaFixField").innerHTML = fstats.length
        ? fstats.map(f => '<option value="' + escapeHtml(f.field) + '">' + escapeHtml(f.field) + (f.blank ? (' (' + f.blank + ' blank)') : '') + '</option>').join("")
        : '<option value="">No fields</option>';
    }
    $("qaIssuesBody").innerHTML = issues.length ? issues.map(it =>
      '<tr>' +
        '<td><label class="switch-wrap" style="gap:7px;align-items:flex-start;"><input type="checkbox" class="qa-issue-chk" value="' + escapeHtml(it.uuid) + '" data-layer="' + escapeHtml(it.layer || "") + '"><span><strong>' + escapeHtml(it.name) + '</strong><div class="hl-detail">' + escapeHtml(it.layer) + ' · ' + escapeHtml(it.class) + '</div></span></label></td>' +
        '<td class="plan-sub">' + escapeHtml((it.blank_fields || []).join(", ")) + '</td>' +
        '<td><div class="row" style="gap:4px;"><button class="btn btn-sm" data-qa-sel="' + escapeHtml(it.uuid) + '">Sel</button><button class="btn btn-sm btn-locate" data-qa-zoom="' + escapeHtml(it.uuid) + '" data-qa-layer="' + escapeHtml(it.layer || "") + '">Locate</button></div></td>' +
      '</tr>'
    ).join("") : '<tr><td colspan="3" class="muted">All audited fields are populated.</td></tr>';
    if (typeof updateQaSelCount === "function") updateQaSelCount();
    addLog("Record QA (" + (activeRec || "none") + "): " + pct + "% filled, " + (res.issues_count || 0) + " issues");
  }

  $("btnQaRun").addEventListener("click", () => withBusy($("btnQaRun"), "Auditing…", () => runRecordQa($("qaRecordSel").value)));
  $("qaRecordSel").addEventListener("change", () => withBusy($("btnQaRun"), "Auditing…", () => runRecordQa($("qaRecordSel").value)));
  $("qaIssuesBody").addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-qa-sel], button[data-qa-zoom]");
    if (!b) return;
    const uuid = b.dataset.qaSel || b.dataset.qaZoom;
    const zoom = !!b.dataset.qaZoom;
    if (zoom && typeof vwLocateObjects === "function") {
      await vwLocateObjects([uuid], b.dataset.qaLayer || "", "QA item");
    } else {
      const res = await postJson("/api/health/select", { uuids: [uuid], zoom: zoom });
      showToast(res.ok === false ? "Could not select object" : "Selected object");
    }
  });

  function exportSyncRecord(fmt, btn) {
    const rec = $("syncRecordSel").value;
    if (!rec) { showToast("Click Audit Records first to choose a Record Format"); return; }
    downloadPostFile("/api/data/sync-export", { record_name: rec, format: fmt }, "VW_Sync_" + rec + "." + fmt, btn, "syncDiffHost");
  }
  $("btnSyncExportXlsx").addEventListener("click", () => exportSyncRecord("xlsx", $("btnSyncExportXlsx")));
  $("btnSyncExportCsv").addEventListener("click", () => exportSyncRecord("csv", $("btnSyncExportCsv")));
  $("btnSyncExportJson").addEventListener("click", () => exportSyncRecord("json", $("btnSyncExportJson")));

  $("btnSyncUpload").addEventListener("click", () => {
    if (!$("syncRecordSel").value) { showToast("Choose a Target Record Format first"); return; }
    $("syncUploadInput").click();
  });
  $("syncUploadInput").addEventListener("change", (ev) => {
    const f = ev.target.files && ev.target.files[0];
    if (!f) return;
    $("syncFileLabel").textContent = f.name;
    const rec = $("syncRecordSel").value;
    const reader = new FileReader();
    reader.onload = async () => {
      $("syncDiffHost").innerHTML = '<div class="banner">Comparing spreadsheet rows against live Vectorworks records…</div>';
      const res = await postJson("/api/data/sync-preview", { record_name: rec, filename: f.name, content_base64: String(reader.result || "") });
      if (!res.ok) {
        $("syncDiffHost").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Diff failed") + '</div>';
        $("btnSyncApply").disabled = true;
        return;
      }
      QA.syncRows = res.parsed_rows || [];
      QA.syncRecord = rec;
      const changes = res.changes || [];
      $("btnSyncApply").disabled = changes.length === 0;
      $("btnSyncApply").textContent = changes.length ? ("Apply " + changes.length + " Change(s) to Vectorworks") : "No Changes to Apply";
      const warns = [];
      if (res.missing_uuids && res.missing_uuids.length) warns.push(res.missing_uuids.length + " UUID(s) not found in drawing");
      if (res.skipped_reserved && res.skipped_reserved.length) warns.push(res.skipped_reserved.length + " skipped on 00 Existing Situation");
      if (res.unattached && res.unattached.length) warns.push(res.unattached.length + " object(s) missing record " + rec);
      $("syncDiffHost").innerHTML =
        '<div class="banner ' + (changes.length ? '' : 'ok') + ' mb-12"><strong>Dry-Run Diff: ' + escapeHtml(changes.length) + ' field change(s) across ' + escapeHtml(res.objects_affected || 0) + ' object(s)</strong>' +
          (warns.length ? (' · ' + escapeHtml(warns.join(" · "))) : '') +
        '</div>' +
        (changes.length ? '<div class="tbl-wrap" style="max-height:300px;overflow-y:auto;"><table class="studio-tbl"><thead><tr><th>Object / Layer</th><th>Field</th><th>Current Value</th><th>New Value</th></tr></thead><tbody>' +
          changes.map(c =>
            '<tr><td><strong>' + escapeHtml(c.object) + '</strong><div class="hl-detail">' + escapeHtml(c.layer) + '</div></td>' +
            '<td class="mono">' + escapeHtml(c.field) + '</td>' +
            '<td><span class="diff-old">' + escapeHtml(c.old || "(blank)") + '</span></td>' +
            '<td><span class="diff-new">' + escapeHtml(c.new || "(blank)") + '</span></td></tr>'
          ).join("") + '</tbody></table></div>' : '');
      addLog("2-Way Sync preview (" + rec + "): " + changes.length + " change(s)");
    };
    reader.readAsDataURL(f);
    ev.target.value = "";
  });

  $("btnSyncApply").addEventListener("click", () => withBusy($("btnSyncApply"), "Applying…", async () => {
    if (!QA.syncRows || !QA.syncRecord) return;
    const res = await postJson("/api/data/sync-apply", { record_name: QA.syncRecord, rows: QA.syncRows });
    if (!res.ok) {
      $("syncDiffHost").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Sync apply failed") + '</div>';
      return;
    }
    $("syncDiffHost").innerHTML = '<div class="banner ok"><strong>Updated ' + escapeHtml(res.objects_updated || 0) + ' object(s) (' + escapeHtml(res.changes_count || 0) + ' field change(s)) in Vectorworks</strong> (single undo step).</div>';
    $("btnSyncApply").disabled = true;
    showToast("Synced " + (res.objects_updated || 0) + " object(s)");
    addLog("2-Way Sync applied: " + (res.objects_updated || 0) + " objects on " + QA.syncRecord);
    await runRecordQa(QA.syncRecord);
  }));

  // ---- Model Health ----
  const HL = { report: null };
  function hlTrend(hist) {
    const card = $("hlTrendCard");
    if (!card) return;
    const pts = (hist || []).filter(h => typeof h.overall === "number");
    if (pts.length < 2) {
      card.classList.add("hidden");
      return;
    }
    card.classList.remove("hidden");
    $("hlTrendSub").textContent = "Last " + pts.length + " checks (score 0–100)";
    const w = 640, h = 120, padL = 32, padR = 20, padT = 18, padB = 24;
    const plotW = w - padL - padR, plotH = h - padT - padB;
    const coords = pts.map((p, i) => {
      const x = padL + (pts.length === 1 ? plotW / 2 : (i / (pts.length - 1)) * plotW);
      const y = padT + plotH * (1 - Math.max(0, Math.min(100, p.overall)) / 100);
      return { x: x, y: y, s: p.overall, ts: p.checked_at || "" };
    });
    const linePts = coords.map(c => c.x.toFixed(1) + "," + c.y.toFixed(1)).join(" ");
    const areaPts = padL + "," + (padT + plotH) + " " + linePts + " " + coords[coords.length - 1].x.toFixed(1) + "," + (padT + plotH);
    const dark = isDarkTheme();
    const grid = [0, 50, 100].map(v => {
      const y = (padT + plotH * (1 - v / 100)).toFixed(1);
      return '<line x1="' + padL + '" y1="' + y + '" x2="' + (w - padR) + '" y2="' + y + '" stroke="var(--border)" stroke-width="1"/>' +
        '<text x="' + (padL - 6) + '" y="' + (Number(y) + 3) + '" text-anchor="end" font-size="10" fill="var(--muted)">' + v + '</text>';
    }).join("");
    const dots = coords.map(c => {
      const col = dark
        ? (c.s >= 90 ? "#F5F5F7" : (c.s >= 70 ? "#C8C8D4" : "#E4E4EC"))
        : (c.s >= 90 ? "#171717" : (c.s >= 70 ? "#525252" : "#111111"));
      return '<circle cx="' + c.x.toFixed(1) + '" cy="' + c.y.toFixed(1) + '" r="3.5" fill="' + col + '"/>' +
        '<text x="' + c.x.toFixed(1) + '" y="' + (c.y - 7).toFixed(1) + '" text-anchor="middle" font-family="ui-monospace, monospace" font-size="10" fill="var(--ink)">' + c.s + '</text>';
    }).join("");
    $("hlTrendHost").innerHTML =
      '<svg width="100%" viewBox="0 0 ' + w + ' ' + h + '" style="max-height:130px" role="img" aria-label="Model health score history">' +
      grid +
      '<polygon points="' + areaPts + '" fill="' + (dark ? 'rgba(245,245,247,0.14)' : 'rgba(17,17,17,0.08)') + '"/>' +
      '<polyline points="' + linePts + '" fill="none" stroke="var(--accent)" stroke-width="2" stroke-linejoin="round"/>' +
      dots + '</svg>';
  }
  function hlScores(r) {
    const cards = ['<div class="kpi-card"><div class="kpi-label">Overall</div><div class="kpi-val hl-' +
      (r.overall >= 90 ? "green" : r.overall >= 70 ? "amber" : "red") + '">' + r.overall + '</div><div class="kpi-sub">' +
      r.totals.error + ' errors · ' + r.totals.warning + ' warnings · ' + r.objects_checked + ' objects</div></div>'];
    Object.values(r.categories).forEach(c => {
      cards.push('<div class="kpi-card"><div class="kpi-label">' + escapeHtml(c.label) + '</div><div class="kpi-val hl-' + c.light + '">' +
        c.score + '</div><div class="kpi-sub">' + c.error + ' errors · ' + c.warning + ' warnings · ' + c.info + ' info</div></div>');
    });
    $("hlScores").innerHTML = cards.join("");
  }
  function hlFindings() {
    const r = HL.report; if (!r) return;
    const sev = $("hlFilterSev").value, cat = $("hlFilterCat").value;
    const rows = r.findings.filter(f => (!sev || f.severity === sev) && (!cat || f.category === cat));
    if (!rows.length) { $("hlFindings").innerHTML = '<tr><td colspan="5" class="muted">No findings.</td></tr>'; return; }
    $("hlFindings").innerHTML = rows.map((f, i) =>
      '<tr><td><span class="sev sev-' + f.severity + '">' + f.severity + '</span></td>' +
      '<td><strong>' + escapeHtml(f.title) + '</strong><div class="hl-detail">' + escapeHtml(f.detail || "") + '</div></td>' +
      '<td class="num">' + (f.count || "") + '</td><td>' + escapeHtml((f.layers || []).join(", ")) + '</td>' +
      '<td>' + (f.uuids && f.uuids.length ? '<button class="btn btn-sm" data-hl-sel="' + escapeHtml(f.id) + '">Select</button> ' +
        '<button class="btn btn-sm" data-hl-zoom="' + escapeHtml(f.id) + '">Zoom to</button>' : '') + '</td></tr>').join("");
  }
  function hlSchedule() {
    const r = HL.report; if (!r) return;
    const s = r.schedules.find(x => x.id === $("hlSchedSel").value) || r.schedules[0];
    if (!s) return;
    $("hlSchedSummary").innerHTML = '<span class="badge badge-neutral">' + s.count + ' items</span> ' +
      '<span class="badge badge-accent">' + (s.complete_pct == null ? "–" : s.complete_pct + "% of fields filled") + '</span>';
    $("hlSchedHead").innerHTML = '<tr>' + s.columns.map(c => '<th>' + escapeHtml(c) + '</th>').join("") + '<th>Layer</th></tr>';
    $("hlSchedBody").innerHTML = s.rows.length ? s.rows.slice(0, 500).map(row => '<tr>' + s.columns.map(c => {
      const v = row.cells[c];
      return v == null ? '<td class="hl-cell-missing">missing</td>' : '<td>' + escapeHtml(v) + '</td>';
    }).join("") + '<td>' + escapeHtml(row.layer || "") + '</td></tr>').join("") :
      '<tr><td colspan="' + (s.columns.length + 1) + '" class="muted">No objects match this schedule.</td></tr>';
  }
  $("btnHealthRun").addEventListener("click", async () => {
    $("btnHealthRun").disabled = true;
    $("hlFindSub").textContent = "Checking the drawing…";
    const res = await postJson("/api/health", {});
    $("btnHealthRun").disabled = false;
    if (!res.ok) {
      $("hlFindSub").textContent = "Check failed: " + ((res.error && res.error.message) || "unknown error");
      showToast("Health check failed"); return;
    }
    HL.report = res;
    $("btnHealthReport").disabled = false;
    const d = res.since_last || {};
    $("hlSub").textContent = (res.doc || "Drawing") + " · checked " + new Date(res.checked_at).toLocaleTimeString() +
      (d.previous ? " · score " + (d.overall_delta >= 0 ? "+" : "") + d.overall_delta + ", errors " + (d.errors_delta >= 0 ? "+" : "") + d.errors_delta + " since last check" : "");
    $("hlFindSub").textContent = res.findings.length + " findings. Most severe first.";
    $("hlProfile").textContent = "Profile: " + (res.profile || "default") + " (" + (res.profile_sources || []).join(" + ") + ")";
    $("hlFilterCat").innerHTML = '<option value="">All categories</option>' +
      Object.entries(res.categories).map(([k, c]) => '<option value="' + k + '">' + escapeHtml(c.label) + '</option>').join("");
    $("hlSchedSel").innerHTML = res.schedules.map(s => '<option value="' + s.id + '">' + escapeHtml(s.label) + ' (' + s.count + ')</option>').join("");
    hlScores(res); hlTrend(res.history); hlFindings(); hlSchedule();
    addLog("Model health: " + res.overall + "/100, " + res.totals.error + " errors");
  });
  $("hlFilterSev").addEventListener("change", hlFindings);
  $("hlFilterCat").addEventListener("change", hlFindings);
  $("hlSchedSel").addEventListener("change", hlSchedule);
  $("hlFindings").addEventListener("click", async (ev) => {
    const b = ev.target.closest("button"); if (!b || !HL.report) return;
    const id = b.dataset.hlSel || b.dataset.hlZoom;
    const f = HL.report.findings.find(x => x.id === id); if (!f) return;
    const res = await postJson("/api/health/select", { uuids: f.uuids, zoom: !!b.dataset.hlZoom });
    showToast(res.ok === false ? "Could not select: " + ((res.error && res.error.message) || "") :
      (b.dataset.hlZoom ? "Zoomed to " : "Selected ") + f.uuids.length + " objects");
  });
  $("btnHealthReport").addEventListener("click", async () => {
    const resp = await fetch("/api/health/report", { method: "POST", headers: { "X-VW-Panel-Token": PANEL_TOKEN, "Content-Type": "application/json" }, body: "{}" });
    const text = await resp.text();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "text/html" }));
    a.download = "model-health-" + ((HL.report && HL.report.doc) || "drawing").replace(/[^A-Za-z0-9_-]+/g, "_") + ".html";
    a.click();
  });

  $("btnRefreshStatus").addEventListener("click", () => withBusy($("btnRefreshStatus"), "…", () => loadStatus(false)));

  $("btnUndo").addEventListener("click", () => withBusy($("btnUndo"), "…", async () => {
    const res = await postJson("/api/undo", { steps: 1 });
    if (res.ok) {
      showToast("Undone in Vectorworks");
      addLog("Undo (1 step)");
      await loadStatus(true);
    } else {
      showToast((res.error && res.error.message) || "Undo failed");
    }
  }));

  $("btnRedo").addEventListener("click", () => withBusy($("btnRedo"), "…", async () => {
    const res = await postJson("/api/redo", { steps: 1 });
    if (res.ok) {
      showToast("Redone in Vectorworks");
      addLog("Redo (1 step)");
      await loadStatus(true);
    } else {
      showToast((res.error && res.error.message) || "Redo failed");
    }
  }));

  // ---- Command Palette (Cmd+K / Ctrl+K) ----
  const CMD_ITEMS = [
    { label: "Project Planning (Excel Task Tracker)", sub: "Planning · Link/upload tracker, due dates & write-back", kw: "planning tracker excel handover due batch", run: () => switchSection("planning") },
    { label: "Room & Finish Takeoff Aggregator", sub: "Schedules & FF&E · Material area/length rollup by finish", kw: "room finish takeoff material floor wall ceiling baseboard", run: () => { switchSection("schedules"); const b = $("schKindSeg").querySelector('button[data-kind="finishes"]'); if (b) b.click(); } },
    { label: "Cabinetry, Countertop & Joinery Schedule", sub: "Schedules & FF&E · Harvest cabinets, countertops & millwork", kw: "cabinetry cabinet countertop joinery millwork shelf hardware", run: () => { switchSection("schedules"); const b = $("schKindSeg").querySelector('button[data-kind="joinery"]'); if (b) b.click(); } },
    { label: "Pre-Flight Record QA & Data Tag Auditor", sub: "Data QA & Sync · Audit blank fields before legends/tags", kw: "qa audit record data tag ifc completeness blank", run: () => switchSection("dataqa") },
    { label: "Two-Way Excel ↔ VW Record Sync", sub: "Data QA & Sync · Round-trip edit records by VW_UUID", kw: "two way sync roundtrip excel csv uuid setrfield", run: () => switchSection("dataqa") },
    { label: "Auto-Dimension Drawings", sub: "Drawing & Dim · Viewports or Design Layer", kw: "dim auto dimension scale center", run: () => switchSection("drawing") },
    { label: "Auto-Tag Elements (Furniture, Lighting, Walls, Plinths, Electrical)", sub: "Drawing & Dim · Place studio Data Tags & badges", kw: "tag auto tag ffe furniture lighting walls plinths electrical data tag", run: () => { switchSection("drawing"); const el = $("autoTagCard"); if (el) el.scrollIntoView({ behavior: "smooth", block: "start" }); } },
    { label: "Load FF&E Schedule", sub: "Schedules & FF&E · Collect all furniture & fixtures", kw: "ffe furniture schedule rooms", run: () => { switchSection("schedules"); const b = $("schKindSeg").querySelector('button[data-kind="ffe"]'); if (b) b.click(); } },
    { label: "Export FF&E Excel (.xlsx)", sub: "Download formatted 3-sheet FF&E workbook", kw: "ffe excel xlsx export schedule", run: () => { switchSection("drawing"); $("btnDrwQuickFfeXlsx").click(); } },
    { label: "Capture Live Viewport / RFI", sub: "Preview & RFI · Grab active Vectorworks view", kw: "capture rfi markup screenshot preview", run: () => { switchSection("viewport"); $("btnCaptureNow").click(); } },
    { label: "Create Sheets (Manual or Excel)", sub: "Sheets & Viewports · Batch sheet setup", kw: "create sheets drawing list excel csv", run: () => { switchSection("viewports"); switchVpSubTab("sheets"); } },
    { label: "Batch Title Block Data Editor", sub: "Sheets & Viewports · Unify Project & Sheet Data", kw: "title block tbb project status date", run: () => { switchSection("viewports"); switchVpSubTab("titleblocks"); } },
    { label: "Inspect & Update Sheet Viewports", sub: "Sheets & Viewports · Viewports & Auto-Update", kw: "viewport update create out of date", run: () => { switchSection("viewports"); switchVpSubTab("viewports"); } },
    { label: "Run Model Health Check", sub: "Model Health · Score & findings", kw: "health score audit errors warnings", run: () => { switchSection("health"); $("btnHealthRun").click(); } },
    { label: "Clean Drawing (D/DOCK Reclass)", sub: "Clean Drawing · Normalize classes & text", kw: "clean reclass ddock find replace text", run: () => switchSection("clean") },
    { label: "Publish Sheets to PDF / DWG", sub: "Publish & Export · Batch PDF, DWG, IFC, 3D", kw: "publish pdf dwg ifc export cad bim", run: () => switchSection("publish") },
    { label: "Load Drawing Statistics", sub: "Statistics · NEN 2580 / BOMA / IPMS KPIs", kw: "statistics kpi area nen boma ipms", run: () => { switchSection("statistics"); $("btnStatsRefresh").click(); } },
    { label: "Rooms & Spaces Schedule", sub: "Schedules & FF&E · Edit & export rooms", kw: "rooms spaces schedule edit", run: () => { switchSection("schedules"); const b = $("schKindSeg").querySelector('button[data-kind="spaces"]'); if (b) b.click(); } },
    { label: "Doors & Windows Schedule", sub: "Schedules & FF&E · Edit & export openings", kw: "doors windows openings schedule", run: () => { switchSection("schedules"); const b = $("schKindSeg").querySelector('button[data-kind="openings"]'); if (b) b.click(); } },
    { label: "Update All Viewports", sub: "Refresh every out-of-date sheet viewport", kw: "update all viewports refresh", run: () => $("btnUpdateAllVps").click() },
    { label: "Audits & Python Console", sub: "Audits & Console · JSON audits & scripts", kw: "audit python console script log", run: () => switchSection("audits") },
    { label: "Toggle Dark / Light Studio Theme", sub: "Switch between Light and Charcoal Dark mode", kw: "dark light theme appearance mode", run: () => $("btnThemeToggle").click() },
    { label: "Switch Interface Mode (Simple / BIM)", sub: "Simple shows Inspect & Review, Clean Drawing, Schedules & FF&E; BIM shows all tools", kw: "simple bim interface mode switch workspace minimal full", run: () => { const next = getUiMode() === "simple" ? "bim" : "simple"; applyUiMode(next); showToast(next === "simple" ? "Switched to Simple interface" : "Switched to full BIM interface"); } },
    { label: "Undo Last Step in Vectorworks", sub: "Revert last Vectorworks operation", kw: "undo revert back", run: () => $("btnUndo").click() },
    { label: "Redo in Vectorworks", sub: "Redo last undone operation", kw: "redo forward", run: () => $("btnRedo").click() }
  ];

  const CMD = { open: false, idx: 0, filtered: CMD_ITEMS.slice() };

  function renderCmdList() {
    const q = ($("cmdPaletteInput").value || "").trim().toLowerCase();
    CMD.filtered = q
      ? CMD_ITEMS.filter(it => (it.label + " " + it.sub + " " + it.kw).toLowerCase().includes(q))
      : CMD_ITEMS.slice();
    if (CMD.idx >= CMD.filtered.length) CMD.idx = 0;
    const host = $("cmdPaletteList");
    if (!CMD.filtered.length) {
      host.innerHTML = '<div class="muted" style="padding:18px;text-align:center;">No matching commands.</div>';
      return;
    }
    host.innerHTML = CMD.filtered.map((it, i) =>
      '<button type="button" class="cmd-item' + (i === CMD.idx ? ' active' : '') + '" data-cmd-idx="' + i + '">' +
        '<div><div><strong>' + escapeHtml(it.label) + '</strong></div><div class="cmd-item-sub">' + escapeHtml(it.sub) + '</div></div>' +
      '</button>'
    ).join("");
  }

  function openCmdPalette() {
    CMD.open = true;
    CMD.idx = 0;
    $("cmdPaletteInput").value = "";
    renderCmdList();
    $("cmdPaletteModal").classList.remove("hidden");
    setTimeout(() => $("cmdPaletteInput").focus(), 10);
  }

  function closeCmdPalette() {
    CMD.open = false;
    $("cmdPaletteModal").classList.add("hidden");
  }

  function runCmdAt(i) {
    const item = CMD.filtered[i];
    closeCmdPalette();
    if (item && typeof item.run === "function") item.run();
  }

  $("btnCmdPalette").addEventListener("click", openCmdPalette);
  $("cmdPaletteModal").addEventListener("click", (e) => {
    if (e.target === $("cmdPaletteModal")) closeCmdPalette();
  });
  $("cmdPaletteInput").addEventListener("input", () => { CMD.idx = 0; renderCmdList(); });
  $("cmdPaletteList").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-cmd-idx]");
    if (btn) runCmdAt(Number(btn.dataset.cmdIdx));
  });

  document.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      if (CMD.open) closeCmdPalette();
      else openCmdPalette();
      return;
    }
    if (!CMD.open) return;
    if (e.key === "Escape") { e.preventDefault(); closeCmdPalette(); }
    else if (e.key === "ArrowDown") { e.preventDefault(); CMD.idx = (CMD.idx + 1) % Math.max(1, CMD.filtered.length); renderCmdList(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); CMD.idx = (CMD.idx - 1 + Math.max(1, CMD.filtered.length)) % Math.max(1, CMD.filtered.length); renderCmdList(); }
    else if (e.key === "Enter") { e.preventDefault(); runCmdAt(CMD.idx); }
  });

  // Lightweight status refresh when returning to the browser tab (throttled to 6s)
  window.addEventListener("focus", () => {
    if (Date.now() - STATE.lastStatusAt > 6000) loadStatus(true);
  });

