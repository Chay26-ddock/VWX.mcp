  // =========================================================================
  // STUDIO UPGRADES MODULE (Upgrades #1–#6)
  // 1. Global Object Locate (Layer Switch + Select + Zoom) & QA Inline Bulk-Fix
  // 2. Auto-Tag v2 (Design Layers + Viewport Annotations + Collision + Attach Record)
  // 3. One-Click Handover Pipeline with Live SSE Progress & Cancel
  // 4. Live Document-Switch Auto-Refresh & Heartbeat
  // 5. Studio Presets Manager (Apply / Save / Delete / Import / Export JSON)
  // =========================================================================

  // ---- 1. Global Locate Objects in Vectorworks ----
  async function vwLocateObjects(uuids, layer, label) {
    const clean = (Array.isArray(uuids) ? uuids : [uuids]).filter(Boolean);
    if (!clean.length) {
      showToast("No object UUID available to locate");
      return;
    }
    const res = await postJson("/api/objects/focus", { uuids: clean, layer: layer || "", fit: true });
    if (!res.ok) {
      showToast((res.error && res.error.message) || "Could not locate object in Vectorworks");
      return;
    }
    const sel = res.selected || 0;
    const lyr = res.layer ? (" on " + res.layer) : "";
    showToast(sel ? ("Located " + (label || (sel + " object(s)")) + lyr) : "Object not found in active document");
    if (sel) addLog("Located " + sel + " object(s)" + lyr);
  }

  // ---- 2. Live Document-Switch Detection & Cache Invalidation ----
  const HO_STATE = {
    sheets: [],
    selectedSheets: new Set(),
    activeJobId: null,
    streamAbort: null
  };

  function renderHoSheets() {
    const host = $("hoSheetList");
    if (!host) return;
    if (!HO_STATE.sheets.length) {
      host.innerHTML = '<div class="muted">No sheet layers found in active document.</div>';
      if ($("hoSheetBadge")) $("hoSheetBadge").textContent = "0 selected";
      return;
    }
    host.innerHTML = HO_STATE.sheets.map(s => {
      const checked = HO_STATE.selectedSheets.has(s.name);
      return (
        '<label class="layer-pick-row">' +
          '<input type="checkbox" class="ho-sheet-chk" value="' + escapeHtml(s.name) + '"' + (checked ? ' checked' : '') + '>' +
          '<span style="flex:1;"><strong>' + escapeHtml(s.name) + '</strong></span>' +
          '<span class="muted mono" style="font-size:11px;">' + escapeHtml(sheetMetaText(s)) + '</span>' +
        '</label>'
      );
    }).join("");
    host.querySelectorAll(".ho-sheet-chk").forEach(chk => {
      chk.addEventListener("change", () => {
        if (chk.checked) HO_STATE.selectedSheets.add(chk.value);
        else HO_STATE.selectedSheets.delete(chk.value);
        if ($("hoSheetBadge")) $("hoSheetBadge").textContent = HO_STATE.selectedSheets.size + " selected";
      });
    });
    if ($("hoSheetBadge")) $("hoSheetBadge").textContent = HO_STATE.selectedSheets.size + " selected";
  }

  function onDocStatusUpdated(docName, sheets) {
    if ($("topDemoBadge")) {
      $("topDemoBadge").classList.toggle("hidden", !(STATE.status && STATE.status.demo_mode));
    }
    if (typeof populateAiLayerSelect === "function") populateAiLayerSelect();
    HO_STATE.sheets = Array.isArray(sheets) ? sheets : [];
    const sheetNames = new Set(HO_STATE.sheets.map(s => s.name));
    // Prune removed sheets or default-select all when empty
    for (const old of Array.from(HO_STATE.selectedSheets)) {
      if (!sheetNames.has(old)) HO_STATE.selectedSheets.delete(old);
    }
    if (!HO_STATE.selectedSheets.size && HO_STATE.sheets.length) {
      for (const s of HO_STATE.sheets) HO_STATE.selectedSheets.add(s.name);
    }
    renderHoSheets();

    const prevDoc = STATE.lastDocName || "";
    STATE.lastDocName = docName || "";
    if (typeof syncUserActiveProject === "function" && docName) syncUserActiveProject(docName);
    if (prevDoc && docName && prevDoc !== docName) {
      // Clear cached per-document state across all tabs
      if (typeof AD !== "undefined") { AD.loaded = false; AD.viewports = []; AD.designLayers = []; }
      if (typeof AT !== "undefined") { AT.loaded = false; AT.data = null; AT.selectedLayers.clear(); AT.selectedViewports.clear(); }
      if (typeof QA !== "undefined") { QA.data = null; QA.syncRows = []; }
      if (typeof PLAN !== "undefined") { PLAN.data = null; }
      if (typeof SCH !== "undefined") { SCH.ffeData = null; SCH.finishesData = null; SCH.joineryData = null; }
      STATE.stats = null;
      STATE.cleanData = null;
      HO_STATE.selectedSheets = new Set(HO_STATE.sheets.map(s => s.name));
      renderHoSheets();

      const banner = $("docSwitchBanner");
      if (banner && $("docSwitchText")) {
        $("docSwitchText").textContent = "Switched active Vectorworks file: " + prevDoc + " → " + docName + " (stale tab caches cleared)";
        banner.classList.add("show");
      }
      showToast("Switched document: " + docName);
      addLog("Detected document switch: " + prevDoc + " -> " + docName);

      // Refresh the currently active section automatically
      const activeNav = document.querySelector(".nav-item.active");
      const curSec = activeNav ? activeNav.dataset.section : "";
      if (curSec === "drawing") {
        if (typeof loadAutoDimContext === "function") loadAutoDimContext(true);
        loadAutoTagContext(true);
      } else if (curSec === "dataqa" && typeof runRecordQa === "function") {
        runRecordQa("");
      } else if (curSec === "planning" && typeof loadPlan === "function") {
        loadPlan();
      }
    }
  }

  if ($("btnDocSwitchDismiss")) {
    $("btnDocSwitchDismiss").addEventListener("click", () => {
      if ($("docSwitchBanner")) $("docSwitchBanner").classList.remove("show");
    });
  }

  // Gentle 25s heartbeat while tab is visible to catch document switches automatically
  setInterval(() => {
    if (!document.hidden && Date.now() - (STATE.lastStatusAt || 0) > 20000) {
      loadStatus(true);
    }
  }, 25000);

  // ---- 3. Pre-Flight Record QA Inline Bulk-Fix ----
  function updateQaSelCount() {
    const chks = document.querySelectorAll(".qa-issue-chk:checked");
    if ($("qaSelCount")) $("qaSelCount").textContent = chks.length + " selected";
  }

  if ($("qaIssuesBody")) {
    $("qaIssuesBody").addEventListener("change", (e) => {
      if (e.target && e.target.classList.contains("qa-issue-chk")) updateQaSelCount();
    });
  }

  if ($("btnQaSelectAll")) {
    $("btnQaSelectAll").addEventListener("click", () => {
      const all = Array.from(document.querySelectorAll(".qa-issue-chk"));
      const anyUnchecked = all.some(c => !c.checked);
      all.forEach(c => { c.checked = anyUnchecked; });
      updateQaSelCount();
    });
  }

  if ($("btnQaBulkFix")) {
    $("btnQaBulkFix").addEventListener("click", () => withBusy($("btnQaBulkFix"), "Writing…", async () => {
      const recName = $("qaRecordSel") ? $("qaRecordSel").value : "";
      const fieldName = $("qaFixField") ? $("qaFixField").value : "";
      const val = $("qaFixValue") ? $("qaFixValue").value : "";
      const uuids = Array.from(document.querySelectorAll(".qa-issue-chk:checked")).map(c => c.value).filter(Boolean);
      if (!recName) {
        $("qaBulkFixResult").innerHTML = '<div class="banner warn mb-12">Audit a Record Format first.</div>';
        return;
      }
      if (!uuids.length) {
        $("qaBulkFixResult").innerHTML = '<div class="banner warn mb-12">Check at least one object row below to bulk-fix.</div>';
        return;
      }
      if (!fieldName) {
        $("qaBulkFixResult").innerHTML = '<div class="banner warn mb-12">Pick a field to update.</div>';
        return;
      }
      const res = await postJson("/api/data/qa-bulk-fix", {
        record_name: recName,
        field: fieldName,
        value: val,
        uuids: uuids
      });
      if (!res.ok) {
        $("qaBulkFixResult").innerHTML = '<div class="banner warn mb-12">' + escapeHtml((res.error && res.error.message) || "Bulk fix failed") + '</div>';
        return;
      }
      const upd = res.objects_updated || 0;
      $("qaBulkFixResult").innerHTML = '<div class="banner ok mb-12">Updated <strong>' + escapeHtml(fieldName) + '</strong> on <strong>' + escapeHtml(upd) + '</strong> object(s) in Vectorworks (⌘Z to undo).</div>';
      showToast("Updated " + upd + " object(s) in VW");
      addLog("QA Bulk Fix: " + recName + "." + fieldName + " = '" + val + "' (" + upd + " objs)");
      await runRecordQa(recName);
    }));
  }

  // ---- 4. Auto-Tag v2 (Design Layer + Sheet Viewports + Collision + Attach Record) ----
  const AT = {
    loaded: false,
    mode: "design_layer",
    data: null,
    selectedLayers: new Set(),
    selectedViewports: new Set(),
    enabledCats: new Set(["furniture", "lighting", "walls", "plinths", "electrical"]),
    styleMap: {},
    classMap: {}
  };

  function atLayerCountsByCat() {
    const sums = { furniture: 0, lighting: 0, walls: 0, plinths: 0, electrical: 0 };
    if (!AT.data) return sums;
    if (AT.mode === "viewports") {
      for (const c of (AT.data.categories || [])) sums[c.id] = Number(c.count || 0);
      return sums;
    }
    const layers = AT.data.design_layers || [];
    for (const l of layers) {
      if (l.reserved) continue;
      if (AT.selectedLayers.size && !AT.selectedLayers.has(l.name)) continue;
      const c = l.counts || {};
      for (const k of Object.keys(sums)) sums[k] += Number(c[k] || 0);
    }
    return sums;
  }

  function renderAtTargets() {
    const host = $("atLayerList");
    if (!host) return;
    if ($("atTargetLabel")) {
      $("atTargetLabel").textContent = AT.mode === "viewports"
        ? "Target Sheet Viewports (tags placed inside VP Annotations)"
        : "Target Design Layer(s)";
    }
    if (!AT.data) {
      host.innerHTML = '<div class="muted">Click Refresh Tags to load design layers &amp; viewports…</div>';
      return;
    }
    if (AT.mode === "viewports") {
      const vps = AT.data.viewports || [];
      if (!vps.length) {
        host.innerHTML = '<div class="muted">No sheet viewports found in active document.</div>';
        $("atLayerBadge").textContent = "0 selected";
        return;
      }
      host.innerHTML = vps.map((v, idx) => {
        const key = v.sheet + "::" + (v.uuid || v.name);
        const checked = AT.selectedViewports.has(key);
        const scTxt = v.scale ? ("1:" + Math.round(v.scale)) : "";
        const title = v.drawing_title ? (" — " + v.drawing_title) : "";
        return (
          '<label class="layer-pick-row">' +
            '<input type="checkbox" class="at-vp-chk" data-vp-key="' + escapeHtml(key) + '" data-vp-idx="' + idx + '"' + (checked ? ' checked' : '') + '>' +
            '<span style="flex:1;"><strong>' + escapeHtml(v.sheet) + '</strong> / ' + escapeHtml(v.name) + escapeHtml(title) + '</span>' +
            '<span class="muted mono" style="font-size:11px;">' + escapeHtml(scTxt) + ' · ' + escapeHtml(v.existing_tags || 0) + ' tags</span>' +
          '</label>'
        );
      }).join("");
      host.querySelectorAll(".at-vp-chk").forEach(chk => {
        chk.addEventListener("change", () => {
          const k = chk.dataset.vpKey;
          if (chk.checked) AT.selectedViewports.add(k);
          else AT.selectedViewports.delete(k);
          $("atLayerBadge").textContent = AT.selectedViewports.size + " selected";
        });
      });
      $("atLayerBadge").textContent = AT.selectedViewports.size + " selected";
      return;
    }

    const layers = AT.data.design_layers || [];
    if (!layers.length) {
      host.innerHTML = '<div class="muted">No design layers found in active document.</div>';
      $("atLayerBadge").textContent = "0 selected";
      return;
    }
    host.innerHTML = layers.map(l => {
      const checked = !l.reserved && AT.selectedLayers.has(l.name);
      const scTxt = l.scale ? ("1:" + Math.round(l.scale)) : "";
      const dis = l.reserved ? " disabled" : "";
      const badge = l.reserved
        ? '<span class="badge badge-warn">Protected</span>'
        : ('<span class="muted mono" style="font-size:11px;">' + escapeHtml(scTxt) + ' · ' + escapeHtml(l.total_items || 0) + ' items · ' + escapeHtml(l.existing_data_tags || 0) + ' tags</span>');
      return (
        '<label class="layer-pick-row' + (l.reserved ? ' muted' : '') + '">' +
          '<input type="checkbox" class="at-layer-chk" value="' + escapeHtml(l.name) + '"' + (checked ? ' checked' : '') + dis + '>' +
          '<span style="flex:1;"><strong>' + escapeHtml(l.name) + '</strong>' + (l.active ? ' <span class="badge badge-neutral">Active</span>' : '') + '</span>' +
          badge +
        '</label>'
      );
    }).join("");

    host.querySelectorAll(".at-layer-chk").forEach(chk => {
      chk.addEventListener("change", () => {
        if (chk.checked) AT.selectedLayers.add(chk.value);
        else AT.selectedLayers.delete(chk.value);
        $("atLayerBadge").textContent = AT.selectedLayers.size + " selected";
        renderAtCategories();
      });
    });
    $("atLayerBadge").textContent = AT.selectedLayers.size + " selected";
  }

  function renderAtCategories() {
    const tbody = $("atCategoryBody");
    if (!tbody || !AT.data) return;
    const cats = AT.data.categories || [];
    const dtStyles = AT.data.data_tag_styles || [];
    const tagSyms = AT.data.tag_symbols || [];
    const classes = AT.data.classes || [];
    const counts = atLayerCountsByCat();

    tbody.innerHTML = cats.map(c => {
      const cid = c.id;
      const enabled = AT.enabledCats.has(cid);
      const curStyle = AT.styleMap[cid] || c.default_style || "__studio_badge__";
      const curCls = AT.classMap[cid] || c.default_class || "";
      const cnt = counts[cid] || 0;

      let styleOpts = '';
      if (dtStyles.length) {
        styleOpts += '<optgroup label="Document Data Tag Styles (Native Live)">';
        for (const st of dtStyles) {
          styleOpts += '<option value="' + escapeHtml(st) + '"' + (curStyle === st ? ' selected' : '') + '>' + escapeHtml(st) + '</option>';
        }
        styleOpts += '</optgroup>';
      }
      styleOpts += '<optgroup label="Studio Vector Callout">';
      styleOpts += '<option value="__studio_badge__"' + (curStyle === "__studio_badge__" ? ' selected' : '') + '>Studio Callout Badge (Auto Code)</option>';
      styleOpts += '</optgroup>';
      if (tagSyms.length) {
        styleOpts += '<optgroup label="Document 2D Tag Symbols">';
        for (const sm of tagSyms) {
          const val = "sym:" + sm;
          styleOpts += '<option value="' + escapeHtml(val) + '"' + (curStyle === val ? ' selected' : '') + '>' + escapeHtml(sm) + '</option>';
        }
        styleOpts += '</optgroup>';
      }

      const clsList = classes.slice();
      if (curCls && !clsList.includes(curCls)) clsList.unshift(curCls);
      const clsOpts = clsList.map(cl =>
        '<option value="' + escapeHtml(cl) + '"' + (curCls === cl ? ' selected' : '') + '>' + escapeHtml(cl) + '</option>'
      ).join("");

      return (
        '<tr>' +
          '<td><label class="switch-wrap" style="gap:7px;"><input type="checkbox" class="at-cat-chk" data-cat="' + escapeHtml(cid) + '"' + (enabled ? ' checked' : '') + '><strong>' + escapeHtml(c.label) + '</strong></label></td>' +
          '<td class="num"><span class="badge ' + (cnt > 0 ? 'badge-high' : 'badge-neutral') + ' num">' + escapeHtml(cnt) + '</span></td>' +
          '<td><select class="at-style-sel" data-cat="' + escapeHtml(cid) + '" style="width:100%;">' + styleOpts + '</select></td>' +
          '<td><select class="at-class-sel" data-cat="' + escapeHtml(cid) + '" style="width:100%;">' + clsOpts + '</select></td>' +
        '</tr>'
      );
    }).join("");

    tbody.querySelectorAll(".at-cat-chk").forEach(chk => {
      chk.addEventListener("change", () => {
        const cid = chk.dataset.cat;
        if (chk.checked) AT.enabledCats.add(cid);
        else AT.enabledCats.delete(cid);
      });
    });
    tbody.querySelectorAll(".at-style-sel").forEach(sel => {
      sel.addEventListener("change", () => { AT.styleMap[sel.dataset.cat] = sel.value; });
    });
    tbody.querySelectorAll(".at-class-sel").forEach(sel => {
      sel.addEventListener("change", () => { AT.classMap[sel.dataset.cat] = sel.value; });
    });
  }

  async function loadAutoTagContext(quiet) {
    const res = await api("/api/drawing/tag-context");
    if (!res.ok) {
      if (!quiet) $("atResultHost").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Could not load tag styles from Vectorworks.") + '</div>';
      return;
    }
    AT.loaded = true;
    AT.data = res;
    if (!AT.selectedLayers.size) {
      const usable = (res.design_layers || []).filter(l => !l.reserved);
      const act = usable.find(l => l.active);
      if (act) AT.selectedLayers.add(act.name);
      else if (usable.length) {
        const best = usable.slice().sort((a, b) => (b.total_items || 0) - (a.total_items || 0))[0];
        if (best) AT.selectedLayers.add(best.name);
      }
    }
    if (!AT.selectedViewports.size && (res.viewports || []).length) {
      const firstVp = res.viewports[0];
      AT.selectedViewports.add(firstVp.sheet + "::" + (firstVp.uuid || firstVp.name));
    }
    for (const c of (res.categories || [])) {
      if (!AT.styleMap[c.id]) AT.styleMap[c.id] = c.default_style || "__studio_badge__";
      if (!AT.classMap[c.id]) AT.classMap[c.id] = c.default_class || "";
    }
    if ($("atAttachRecord")) {
      const curRec = $("atAttachRecord").value || "";
      const recs = res.record_formats || [];
      $("atAttachRecord").innerHTML =
        '<option value="">None (use existing attached records only)</option>' +
        recs.map(r => '<option value="' + escapeHtml(r) + '"' + (r === curRec ? ' selected' : '') + '>' + escapeHtml(r) + '</option>').join("");
    }
    $("atExistingBadge").textContent = (res.total_existing_data_tags || 0) + " existing Data Tags";
    renderAtTargets();
    renderAtCategories();
    if (!quiet) showToast("Loaded " + (res.data_tag_styles || []).length + " Data Tag styles, " + (res.viewports || []).length + " VPs");
  }

  async function runAutoTag(dryRun) {
    const categories = Array.from(AT.enabledCats);
    if (!categories.length) {
      $("atResultHost").innerHTML = '<div class="banner warn">Check at least one category (Furniture, Lighting, Walls, Plinths, or Electrical).</div>';
      return;
    }
    const payload = {
      mode: AT.mode,
      categories: categories,
      style_map: AT.styleMap,
      class_map: AT.classMap,
      skip_already_tagged: $("atSkipExisting").checked,
      avoid_overlap: $("atAvoidOverlap") ? $("atAvoidOverlap").checked : true,
      draw_leaders: $("atDrawLeaders") ? $("atDrawLeaders").checked : true,
      attach_record: $("atAttachRecord") ? ($("atAttachRecord").value || "") : "",
      offset_mm: parseFloat($("atOffsetMm").value) || 0.0,
      dry_run: !!dryRun
    };
    if (AT.mode === "viewports") {
      const vps = (AT.data && AT.data.viewports) || [];
      const chosen = vps.filter(v => AT.selectedViewports.has(v.sheet + "::" + (v.uuid || v.name)));
      if (!chosen.length) {
        $("atResultHost").innerHTML = '<div class="banner warn">Select at least one sheet viewport to tag.</div>';
        return;
      }
      payload.viewports = chosen.map(v => ({ sheet: v.sheet, viewport: v.uuid || v.name }));
    } else {
      const layers = Array.from(AT.selectedLayers);
      if (!layers.length) {
        $("atResultHost").innerHTML = '<div class="banner warn">Select at least one design layer to tag.</div>';
        return;
      }
      payload.layers = layers;
    }

    const res = await postJson("/api/drawing/auto-tag", payload);
    if (!res.ok) {
      $("atResultHost").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Auto-tag failed") + '</div>';
      return;
    }

    const catResults = res.categories || [];
    const rows = catResults.map((c, idx) => {
      const styleLabel = c.style_used === "__studio_badge__" ? "Studio Callout Badge" : c.style_used;
      const modeBadge = c.mode === "data_tag"
        ? '<span class="badge badge-high">Data Tag</span>'
        : (c.mode === "symbol" ? '<span class="badge badge-neutral">2D Symbol</span>' : '<span class="badge badge-neutral">Badge</span>');
      const nudgedTxt = c.nudged ? (' · ' + c.nudged + ' nudged') : '';
      const statusCell = dryRun
        ? ('<span class="badge badge-neutral">' + escapeHtml(c.planned || 0) + ' to place</span>')
        : ('<span class="badge badge-high">' + escapeHtml(c.created || 0) + ' tagged' + escapeHtml(nudgedTxt) + '</span>');
      const locBtn = (!dryRun && c.uuids && c.uuids.length)
        ? '<button type="button" class="btn btn-sm btn-locate" data-at-loc="' + idx + '">Locate</button>'
        : '';
      return (
        '<tr>' +
          '<td><strong>' + escapeHtml(c.label) + '</strong></td>' +
          '<td>' + escapeHtml(styleLabel) + ' ' + modeBadge + '</td>' +
          '<td class="mono" style="font-size:11.5px;">' + escapeHtml(c.class_used || "") + '</td>' +
          '<td class="num">' + escapeHtml(c.found || 0) + '</td>' +
          '<td class="num">' + escapeHtml(c.already_tagged || 0) + '</td>' +
          '<td class="num">' + statusCell + ' ' + locBtn + '</td>' +
        '</tr>'
      );
    }).join("");

    const nudgedSum = res.total_nudged ? (" · " + res.total_nudged + " collision-nudged") : "";
    const recSum = res.total_records_attached ? (" · " + res.total_records_attached + " records attached") : "";
    const summaryText = dryRun
      ? ("Preview (" + (AT.mode === "viewports" ? "VP Annotations" : "Design Layers") + "): " + (res.total_planned || 0) + " tags planned (" + (res.total_found || 0) + " found, " + (res.total_already_tagged || 0) + " already tagged)")
      : ("Tagged " + (res.total_created || 0) + " items" + nudgedSum + recSum + " · ⌘Z to undo");

    $("atResultHost").innerHTML =
      '<div class="banner ' + (dryRun ? '' : 'ok') + ' mb-12" style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">' +
        '<strong>' + escapeHtml(summaryText) + '</strong>' +
        (!dryRun && (res.total_created || 0) > 0 ? '<button type="button" class="btn btn-sm" id="btnAtCapturePreview">Capture Visual Preview</button>' : '') +
      '</div>' +
      (rows
        ? '<div class="tbl-wrap"><table class="studio-tbl"><thead><tr><th>Category</th><th>Style</th><th>Class</th><th class="num">Found</th><th class="num">Already Tagged</th><th class="num">Result</th></tr></thead><tbody>' + rows + '</tbody></table></div>'
        : '');

    $("atResultHost").querySelectorAll("button[data-at-loc]").forEach(btn => {
      btn.addEventListener("click", () => {
        const c = catResults[Number(btn.dataset.atLoc)];
        if (c && c.uuids && c.uuids.length) vwLocateObjects(c.uuids, "", c.label + " tags");
      });
    });

    const capBtn = $("btnAtCapturePreview");
    if (capBtn) {
      capBtn.addEventListener("click", () => {
        switchSection("viewport");
        withBusy($("btnCaptureNow"), "Capturing…", () => captureViewport(false));
      });
    }
    showToast(dryRun ? ("Planned " + (res.total_planned || 0) + " tags") : ("Placed " + (res.total_created || 0) + " tags"));
    addLog((dryRun ? "Auto-Tag preview: " : "Auto-Tag placed: ") + (dryRun ? res.total_planned : res.total_created) + " tags (" + AT.mode + ")");
    if (!dryRun) await loadAutoTagContext(true);
  }

  if ($("atModeSeg")) {
    $("atModeSeg").addEventListener("click", (e) => {
      const btn = e.target.closest("button[data-mode]");
      if (!btn) return;
      AT.mode = btn.dataset.mode;
      $("atModeSeg").querySelectorAll("button").forEach(b => b.classList.toggle("active", b === btn));
      renderAtTargets();
      renderAtCategories();
    });
  }
  if ($("btnAtRefresh")) $("btnAtRefresh").addEventListener("click", () => withBusy($("btnAtRefresh"), "Scanning…", () => loadAutoTagContext(false)));
  if ($("btnAtPreview")) $("btnAtPreview").addEventListener("click", () => withBusy($("btnAtPreview"), "Previewing…", () => runAutoTag(true)));
  if ($("btnAtRun")) $("btnAtRun").addEventListener("click", () => withBusy($("btnAtRun"), "Tagging…", () => runAutoTag(false)));
  if ($("btnAtLayersAll")) {
    $("btnAtLayersAll").addEventListener("click", () => {
      if (!AT.data) return;
      if (AT.mode === "viewports") {
        for (const v of (AT.data.viewports || [])) AT.selectedViewports.add(v.sheet + "::" + (v.uuid || v.name));
      } else {
        for (const l of (AT.data.design_layers || [])) { if (!l.reserved) AT.selectedLayers.add(l.name); }
      }
      renderAtTargets();
      renderAtCategories();
    });
  }
  if ($("btnAtLayersNone")) {
    $("btnAtLayersNone").addEventListener("click", () => {
      if (AT.mode === "viewports") AT.selectedViewports.clear();
      else AT.selectedLayers.clear();
      renderAtTargets();
      renderAtCategories();
    });
  }

  // ---- 5. One-Click Handover Pipeline (SSE Streaming + Cancel) ----
  function renderHoJobState(snap) {
    if (!snap) return;
    const wrap = $("hoProgressWrap");
    if (wrap) wrap.classList.remove("hidden");
    const pct = Math.max(0, Math.min(100, Number(snap.pct || 0)));
    if ($("hoProgressMsg")) $("hoProgressMsg").textContent = snap.message || "Working…";
    if ($("hoProgressPct")) {
      $("hoProgressPct").textContent = pct + "%";
      $("hoProgressPct").className = "badge num " + (snap.status === "done" ? "badge-high" : (snap.status === "error" || snap.status === "cancelled" ? "badge-low" : "badge-neutral"));
    }
    if ($("hoProgressFill")) $("hoProgressFill").style.width = pct + "%";
    if ($("hoStepsList")) {
      const steps = snap.steps || [];
      $("hoStepsList").innerHTML = steps.map(s => {
        const cls = s.status === "ok" ? "badge-high" : (s.status === "blocked" ? "badge-low" : "badge-medium");
        return (
          '<div class="ho-step">' +
            '<span><strong>' + escapeHtml(s.label) + '</strong>' + (s.detail ? (' — <span class="muted">' + escapeHtml(s.detail) + '</span>') : '') + '</span>' +
            '<span class="badge ' + cls + '">' + escapeHtml(s.status) + '</span>' +
          '</div>'
        );
      }).join("");
    }
    if (snap.status !== "running") {
      if ($("btnHoCancel")) $("btnHoCancel").classList.add("hidden");
      if ($("btnHoStart")) $("btnHoStart").disabled = false;
      HO_STATE.activeJobId = null;
      const res = snap.result || {};
      if ($("hoResultHost")) {
        const cls = snap.status === "done" ? "ok" : "warn";
        const filesCnt = (res.files || []).length;
        const outDir = res.output_dir || "";
        $("hoResultHost").innerHTML =
          '<div class="banner ' + cls + '">' +
            '<strong>' + escapeHtml(snap.message || snap.status) + '</strong>' +
            (outDir ? ('<div class="mono" style="font-size:11.5px;margin-top:4px;">Folder: ' + escapeHtml(outDir) + ' · ' + escapeHtml(filesCnt) + ' file(s) + ISSUE_MANIFEST.json</div>') : '') +
          '</div>';
      }
      showToast(snap.status === "done" ? "Handover package complete" : ("Handover " + snap.status));
      addLog("Handover " + snap.status + ": " + (snap.message || ""));
    }
  }

  async function streamJobEvents(jobId) {
    if (HO_STATE.streamAbort) {
      try { HO_STATE.streamAbort.abort(); } catch (_) {}
    }
    const ctrl = new AbortController();
    HO_STATE.streamAbort = ctrl;
    try {
      const resp = await fetch("/api/jobs/" + encodeURIComponent(jobId) + "/events", {
        method: "GET",
        headers: { "X-VW-Panel-Token": PANEL_TOKEN },
        signal: ctrl.signal
      });
      if (!resp.ok || !resp.body) {
        // Fallback single poll
        const st = await api("/api/jobs/" + encodeURIComponent(jobId));
        if (st.ok && st.job) renderHoJobState(st.job);
        return;
      }
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const parts = buf.split("\n\n");
        buf = parts.pop() || "";
        for (const chunk of parts) {
          const line = chunk.split("\n").find(l => l.startsWith("data: "));
          if (!line) continue;
          try {
            const ev = JSON.parse(line.slice(6));
            renderHoJobState(ev);
          } catch (_) {}
        }
      }
    } catch (err) {
      if (err && err.name !== "AbortError") {
        const st = await api("/api/jobs/" + encodeURIComponent(jobId));
        if (st.ok && st.job) renderHoJobState(st.job);
      }
    }
  }

  if ($("btnHoSheetsAll")) {
    $("btnHoSheetsAll").addEventListener("click", () => {
      for (const s of HO_STATE.sheets) HO_STATE.selectedSheets.add(s.name);
      renderHoSheets();
    });
  }
  if ($("btnHoSheetsNone")) {
    $("btnHoSheetsNone").addEventListener("click", () => {
      HO_STATE.selectedSheets.clear();
      renderHoSheets();
    });
  }

  if ($("btnHoStart")) {
    $("btnHoStart").addEventListener("click", async () => {
      const sheets = Array.from(HO_STATE.selectedSheets);
      const docName = (STATE.status && STATE.status.host_info && STATE.status.host_info.doc_name) || "";
      const payload = {
        doc_name: docName,
        sheets: sheets,
        output_dir: ($("hoOutDir") && $("hoOutDir").value.trim()) || "~/Desktop/VW_Exports",
        issue_label: ($("hoIssueLabel") && $("hoIssueLabel").value.trim()) || "",
        run_qa_gate: $("hoQaGate") ? $("hoQaGate").checked : true,
        strict_qa_gate: $("hoStrictQa") ? $("hoStrictQa").checked : false,
        stamp_title_blocks: $("hoStampTb") ? $("hoStampTb").checked : false,
        tb_date: ($("hoTbDate") && $("hoTbDate").value.trim()) || "",
        tb_revision: ($("hoTbRev") && $("hoTbRev").value.trim()) || "",
        tb_status: ($("hoTbStatus") && $("hoTbStatus").value.trim()) || "",
        tb_drawn_by: ($("hoTbDrawn") && $("hoTbDrawn").value.trim()) || "",
        update_viewports: $("hoUpdateVps") ? $("hoUpdateVps").checked : true,
        publish_pdf: $("hoPubPdf") ? $("hoPubPdf").checked : true,
        publish_dwg: $("hoPubDwg") ? $("hoPubDwg").checked : false,
        export_ffe: $("hoExportFfe") ? $("hoExportFfe").checked : true,
        ffe_template: ($("hoFfeTemplate") && $("hoFfeTemplate").value) || "studio_full",
        export_register: $("hoExportReg") ? $("hoExportReg").checked : true
      };
      $("btnHoStart").disabled = true;
      if ($("btnHoCancel")) $("btnHoCancel").classList.remove("hidden");
      if ($("hoResultHost")) $("hoResultHost").innerHTML = "";
      const res = await postJson("/api/handover/start", payload);
      if (!res.ok) {
        $("btnHoStart").disabled = false;
        if ($("btnHoCancel")) $("btnHoCancel").classList.add("hidden");
        if ($("hoResultHost")) $("hoResultHost").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Could not start handover") + '</div>';
        return;
      }
      HO_STATE.activeJobId = res.job_id;
      renderHoJobState(res.job);
      streamJobEvents(res.job_id);
    });
  }

  if ($("btnHoCancel")) {
    $("btnHoCancel").addEventListener("click", async () => {
      if (!HO_STATE.activeJobId) return;
      await postJson("/api/jobs/" + encodeURIComponent(HO_STATE.activeJobId) + "/cancel", {});
      showToast("Cancelling handover job…");
    });
  }

  // ---- 6. Studio Presets Manager ----
  const PRESETS = { list: [] };

  function collectCurrentPresetPayload() {
    const sides = Array.from(document.querySelectorAll(".ad-side-chk:checked")).map(c => c.value);
    return {
      auto_dim: {
        mode: (typeof AD !== "undefined" ? AD.mode : "viewports"),
        detail_level: (typeof AD !== "undefined" ? AD.detail : "rooms"),
        dim_standard: ($("adDimStd") && $("adDimStd").value) || "auto",
        dim_class: ($("adDimClass") && $("adDimClass").value) || "auto",
        sides: sides.length ? sides : ["top", "right"],
        min_segment_mm: Number(($("adMinSeg") && $("adMinSeg").value) || 150),
        include_openings: $("adIncludeOpenings") ? $("adIncludeOpenings").checked : false,
        stagger_short: $("adStaggerShort") ? $("adStaggerShort").checked : true,
        clear_existing: $("adClearExisting") ? $("adClearExisting").checked : false
      },
      auto_tag: {
        mode: AT.mode,
        categories: Array.from(AT.enabledCats),
        skip_already_tagged: $("atSkipExisting") ? $("atSkipExisting").checked : true,
        avoid_overlap: $("atAvoidOverlap") ? $("atAvoidOverlap").checked : true,
        draw_leaders: $("atDrawLeaders") ? $("atDrawLeaders").checked : true,
        offset_mm: parseFloat(($("atOffsetMm") && $("atOffsetMm").value) || "0") || 0.0,
        attach_record: ($("atAttachRecord") && $("atAttachRecord").value) || "",
        style_map: Object.assign({}, AT.styleMap),
        class_map: Object.assign({}, AT.classMap)
      },
      handover: {
        run_qa_gate: $("hoQaGate") ? $("hoQaGate").checked : true,
        strict_qa_gate: $("hoStrictQa") ? $("hoStrictQa").checked : false,
        stamp_title_blocks: $("hoStampTb") ? $("hoStampTb").checked : false,
        update_viewports: $("hoUpdateVps") ? $("hoUpdateVps").checked : true,
        publish_pdf: $("hoPubPdf") ? $("hoPubPdf").checked : true,
        publish_dwg: $("hoPubDwg") ? $("hoPubDwg").checked : false,
        export_ffe: $("hoExportFfe") ? $("hoExportFfe").checked : true,
        ffe_template: ($("hoFfeTemplate") && $("hoFfeTemplate").value) || "studio_full",
        export_register: $("hoExportReg") ? $("hoExportReg").checked : true
      }
    };
  }

  function applyStudioPreset(preset) {
    if (!preset) return;
    const ad = preset.auto_dim || {};
    if (ad.mode && $("adModeSeg")) {
      const b = $("adModeSeg").querySelector('button[data-mode="' + ad.mode + '"]');
      if (b) b.click();
    }
    if (ad.detail_level && $("adDetailSeg")) {
      const b = $("adDetailSeg").querySelector('button[data-detail="' + ad.detail_level + '"]');
      if (b) b.click();
    }
    if (ad.dim_standard && $("adDimStd")) $("adDimStd").value = ad.dim_standard;
    if (ad.dim_class && $("adDimClass")) $("adDimClass").value = ad.dim_class;
    if (ad.min_segment_mm && $("adMinSeg")) $("adMinSeg").value = ad.min_segment_mm;
    if (typeof ad.include_openings === "boolean" && $("adIncludeOpenings")) $("adIncludeOpenings").checked = ad.include_openings;
    if (typeof ad.stagger_short === "boolean" && $("adStaggerShort")) $("adStaggerShort").checked = ad.stagger_short;
    if (Array.isArray(ad.sides)) {
      document.querySelectorAll(".ad-side-chk").forEach(c => { c.checked = ad.sides.includes(c.value); });
      if (typeof renderAdDiagram === "function") renderAdDiagram();
    }

    const at = preset.auto_tag || {};
    if (at.mode && $("atModeSeg")) {
      const b = $("atModeSeg").querySelector('button[data-mode="' + at.mode + '"]');
      if (b) b.click();
    }
    if (Array.isArray(at.categories) && at.categories.length) AT.enabledCats = new Set(at.categories);
    if (at.style_map) Object.assign(AT.styleMap, at.style_map);
    if (at.class_map) Object.assign(AT.classMap, at.class_map);
    if (typeof at.skip_already_tagged === "boolean" && $("atSkipExisting")) $("atSkipExisting").checked = at.skip_already_tagged;
    if (typeof at.avoid_overlap === "boolean" && $("atAvoidOverlap")) $("atAvoidOverlap").checked = at.avoid_overlap;
    if (typeof at.draw_leaders === "boolean" && $("atDrawLeaders")) $("atDrawLeaders").checked = at.draw_leaders;
    if (at.offset_mm != null && $("atOffsetMm")) $("atOffsetMm").value = at.offset_mm;
    if (AT.loaded) renderAtCategories();

    const ho = preset.handover || {};
    if (typeof ho.run_qa_gate === "boolean" && $("hoQaGate")) $("hoQaGate").checked = ho.run_qa_gate;
    if (typeof ho.strict_qa_gate === "boolean" && $("hoStrictQa")) $("hoStrictQa").checked = ho.strict_qa_gate;
    if (typeof ho.stamp_title_blocks === "boolean" && $("hoStampTb")) $("hoStampTb").checked = ho.stamp_title_blocks;
    if (typeof ho.update_viewports === "boolean" && $("hoUpdateVps")) $("hoUpdateVps").checked = ho.update_viewports;
    if (typeof ho.publish_pdf === "boolean" && $("hoPubPdf")) $("hoPubPdf").checked = ho.publish_pdf;
    if (typeof ho.publish_dwg === "boolean" && $("hoPubDwg")) $("hoPubDwg").checked = ho.publish_dwg;
    if (typeof ho.export_ffe === "boolean" && $("hoExportFfe")) $("hoExportFfe").checked = ho.export_ffe;
    if (ho.ffe_template && $("hoFfeTemplate")) $("hoFfeTemplate").value = ho.ffe_template;
    if (typeof ho.export_register === "boolean" && $("hoExportReg")) $("hoExportReg").checked = ho.export_register;

    showToast("Applied preset: " + preset.name);
    addLog("Applied studio preset: " + preset.name);
  }

  function renderPresetList() {
    const host = $("presetListHost");
    if (!host) return;
    if (!PRESETS.list.length) {
      host.innerHTML = '<div class="muted">No studio presets found.</div>';
      return;
    }
    host.innerHTML = PRESETS.list.map((p, idx) =>
      '<div class="preset-row">' +
        '<div style="flex:1;min-width:0;">' +
          '<div><strong>' + escapeHtml(p.name) + '</strong> ' + (p.builtin ? '<span class="badge badge-neutral">Built-in</span>' : '<span class="badge badge-high">Custom</span>') + '</div>' +
          (p.description ? '<div class="muted" style="font-size:11.5px;margin-top:2px;">' + escapeHtml(p.description) + '</div>' : '') +
        '</div>' +
        '<div class="row" style="gap:6px;">' +
          '<button type="button" class="btn btn-primary btn-sm" data-preset-apply="' + idx + '">Apply</button>' +
          (!p.builtin ? '<button type="button" class="btn btn-sm" data-preset-del="' + escapeHtml(p.name) + '">Delete</button>' : '') +
        '</div>' +
      '</div>'
    ).join("");

    host.querySelectorAll("button[data-preset-apply]").forEach(btn => {
      btn.addEventListener("click", () => {
        applyStudioPreset(PRESETS.list[Number(btn.dataset.presetApply)]);
        $("presetModalBackdrop").classList.add("hidden");
      });
    });
    host.querySelectorAll("button[data-preset-del]").forEach(btn => {
      btn.addEventListener("click", async () => {
        const res = await api("/api/presets", {
          method: "DELETE",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name: btn.dataset.presetDel })
        });
        if (res.ok) {
          PRESETS.list = res.presets || [];
          renderPresetList();
          showToast("Deleted preset");
        }
      });
    });
  }

  async function openPresetsModal() {
    $("presetModalBackdrop").classList.remove("hidden");
    const res = await api("/api/presets");
    if (res.ok) {
      PRESETS.list = res.presets || [];
      renderPresetList();
    }
  }

  if ($("btnPresetsOpen")) $("btnPresetsOpen").addEventListener("click", openPresetsModal);
  if ($("btnPresetsClose")) $("btnPresetsClose").addEventListener("click", () => $("presetModalBackdrop").classList.add("hidden"));
  if ($("presetModalBackdrop")) {
    $("presetModalBackdrop").addEventListener("click", (e) => {
      if (e.target === $("presetModalBackdrop")) $("presetModalBackdrop").classList.add("hidden");
    });
  }
  if ($("btnPresetSave")) {
    $("btnPresetSave").addEventListener("click", async () => {
      const nm = ($("presetSaveName") && $("presetSaveName").value.trim()) || "";
      if (!nm) { showToast("Enter a preset name first"); return; }
      const payload = Object.assign(
        { name: nm, description: ($("presetSaveDesc") && $("presetSaveDesc").value.trim()) || "" },
        collectCurrentPresetPayload()
      );
      const res = await postJson("/api/presets", payload);
      if (!res.ok) { showToast((res.error && res.error.message) || "Save failed"); return; }
      PRESETS.list = res.presets || [];
      renderPresetList();
      if ($("presetSaveName")) $("presetSaveName").value = "";
      if ($("presetSaveDesc")) $("presetSaveDesc").value = "";
      showToast("Saved studio preset: " + nm);
    });
  }
  if ($("btnPresetsExport")) {
    $("btnPresetsExport").addEventListener("click", () => {
      const blob = new Blob([JSON.stringify({ presets: PRESETS.list }, null, 2)], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "vw_studio_presets.json";
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1500);
      showToast("Exported studio presets JSON");
    });
  }
  if ($("btnPresetsImport") && $("presetsImportFile")) {
    $("btnPresetsImport").addEventListener("click", () => $("presetsImportFile").click());
    $("presetsImportFile").addEventListener("change", (ev) => {
      const f = ev.target.files && ev.target.files[0];
      if (!f) return;
      const r = new FileReader();
      r.onload = async () => {
        try {
          const parsed = JSON.parse(String(r.result || "{}"));
          const res = await postJson("/api/presets/import", { data: parsed });
          if (!res.ok) { showToast((res.error && res.error.message) || "Import failed"); return; }
          PRESETS.list = res.presets || [];
          renderPresetList();
          showToast("Imported " + (res.imported || 0) + " preset(s)");
        } catch (err) {
          showToast("Invalid JSON file");
        }
      };
      r.readAsText(f);
      ev.target.value = "";
    });
  }

  // Register new commands in Command Palette (Cmd+K)
  if (typeof CMD_ITEMS !== "undefined" && Array.isArray(CMD_ITEMS)) {
    CMD_ITEMS.unshift(
      { label: "Handover Pipeline (One-Click Client Issue)", sub: "Handover · QA gate, stamp title blocks, PDF/DWG, FF&E & register", kw: "handover issue pipeline publish pdf dwg ffe register manifest", run: () => switchSection("handover") },
      { label: "Studio Presets (Apply / Save / Export JSON)", sub: "Presets · Reusable D/DOCK, Client & Tender presets", kw: "preset presets template json ddock client tender", run: () => openPresetsModal() }
    );
  }

  // Restore last active tab & boot AFTER all modules (app_core + app_upgrades) are initialized
  (function restoreInitialTab() {
    let tab = (window.location.hash || "").replace(/^#/, "").trim();
    if (!tab || !document.getElementById("sec-" + tab)) {
      try { tab = window.localStorage.getItem(TAB_KEY) || "statistics"; } catch (_) { tab = "statistics"; }
    }
    switchSection(tab, { skipHash: true });
  })();

  loadStatus(false);

  // ---- 7. Complexity-Based AI Draw Model Router ----
  const AI_R = {
    mode: "auto",
    config: null,
    debounceTimer: null
  };

  function populateAiLayerSelect() {
    const sel = $("aiTargetLayerSel");
    if (!sel || !STATE.status || !STATE.status.layers_info) return;
    const prev = sel.value || "";
    const layers = (STATE.status.layers_info.layers || []).filter(l => (l.layer_type || l.type) !== "sheet" && !l.reserved);
    sel.innerHTML = '<option value="">Active Design Layer</option>' +
      layers.map(l => '<option value="' + escapeHtml(l.name) + '"' + (l.name === prev ? ' selected' : '') + '>' + escapeHtml(l.name) + '</option>').join("");
  }

  function renderAiConfigUi() {
    const cfg = AI_R.config;
    if (!cfg) return;
    const pinfo = (cfg.providers && cfg.providers[cfg.provider]) || {};
    const statusTxt = cfg.demo_mode ? "Demo Sandbox" : (pinfo.configured ? "Ready" : "Key Needed");
    if ($("aiProviderBadge")) {
      $("aiProviderBadge").textContent = (pinfo.label || cfg.provider) + " · " + statusTxt;
    }
    if ($("aiProviderSel")) $("aiProviderSel").value = cfg.provider || "gemini";
    if ($("aiFastModelInp")) $("aiFastModelInp").value = cfg.fast_model || "";
    if ($("aiProModelInp")) $("aiProModelInp").value = cfg.pro_model || "";
    if ($("aiThresholdInp")) $("aiThresholdInp").value = String(cfg.pro_threshold || 60);
    if ($("aiThreshVal")) $("aiThreshVal").textContent = String(cfg.pro_threshold || 60);
    if ($("aiKeyStatus")) {
      $("aiKeyStatus").textContent = pinfo.requires_key
        ? (pinfo.key_mask ? ("(saved " + pinfo.key_mask + ")") : "(set env var or paste key)")
        : "(no key required)";
    }
  }

  async function loadAiRouterConfig() {
    const res = await api("/api/ai/config");
    if (res.ok) {
      AI_R.config = res;
      renderAiConfigUi();
      populateAiLayerSelect();
    }
  }

  function renderAiClassification(r) {
    if (!r) return;
    const score = Number(r.score || 0);
    if ($("aiRouteHeadline")) {
      $("aiRouteHeadline").innerHTML =
        '<strong>' + escapeHtml(r.tier_label || r.tier) + '</strong> → <span class="mono">' + escapeHtml(r.model || "") + '</span>' +
        ' <span class="muted">(' + escapeHtml(r.estimated_cost || "") + ')</span>';
    }
    if ($("aiRouteScoreBadge")) {
      $("aiRouteScoreBadge").textContent = score + " / 100";
      $("aiRouteScoreBadge").className = "badge mono " + (r.tier === "pro" ? "badge-high" : "badge-neutral");
    }
    if ($("aiRouteMeterFill")) $("aiRouteMeterFill").style.width = Math.max(4, Math.min(100, score)) + "%";
    if ($("aiRouteReasons")) {
      const reasons = r.reasons || [];
      $("aiRouteReasons").innerHTML = reasons.map(txt => '<span class="badge badge-neutral">' + escapeHtml(txt) + '</span>').join("");
    }
  }

  async function classifyAiPromptNow() {
    const prompt = ($("aiDrawPrompt") && $("aiDrawPrompt").value.trim()) || "";
    if (!prompt) {
      if ($("aiRouteHeadline")) $("aiRouteHeadline").innerHTML = '<strong>Auto-Routing Ready</strong> — type a prompt to score complexity';
      if ($("aiRouteScoreBadge")) $("aiRouteScoreBadge").textContent = "— / 100";
      if ($("aiRouteMeterFill")) $("aiRouteMeterFill").style.width = "0%";
      return;
    }
    const res = await postJson("/api/ai/classify", { prompt: prompt, mode: AI_R.mode });
    if (res.ok) renderAiClassification(res);
  }

  async function runAiDraw(dryRun) {
    const prompt = ($("aiDrawPrompt") && $("aiDrawPrompt").value.trim()) || "";
    if (!prompt) {
      $("aiDrawResultHost").innerHTML = '<div class="banner warn">Describe what you want to draw first.</div>';
      return;
    }
    const layer = ($("aiTargetLayerSel") && $("aiTargetLayerSel").value) || "";
    $("aiDrawResultHost").innerHTML = '<div class="banner">' + (dryRun ? "Classifying complexity & planning drawing ops…" : "Routing to selected model & executing in Vectorworks…") + '</div>';
    const res = await postJson("/api/ai/draw", {
      prompt: prompt,
      layer: layer,
      mode: AI_R.mode,
      dry_run: !!dryRun
    });
    if (!res.ok) {
      $("aiDrawResultHost").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "AI Draw failed") + '</div>';
      return;
    }
    if (res.routing) renderAiClassification(res.routing);
    const ops = res.ops || [];
    const r = res.routing || {};
    const opsRows = ops.slice(0, 40).map((op, i) => {
      const params = Object.entries(op).filter(([k]) => k !== "op").map(([k, v]) => k + "=" + v).join(", ");
      return '<tr><td class="num">' + (i + 1) + '</td><td class="mono"><strong>' + escapeHtml(op.op) + '</strong></td><td class="mono" style="font-size:11px;">' + escapeHtml(params) + '</td></tr>';
    }).join("");

    $("aiDrawResultHost").innerHTML =
      '<div class="banner ' + (dryRun ? '' : 'ok') + ' mb-12" style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">' +
        '<span><strong>' + escapeHtml(r.tier_label || "") + ' (' + escapeHtml(r.model || "") + ')</strong> — ' + escapeHtml(res.summary || "") + (res.demo ? ' [Demo Simulation]' : '') + '</span>' +
        (!dryRun ? '<button type="button" class="btn btn-sm" id="btnAiCaptureAfter">Capture Visual Preview</button>' : '') +
      '</div>' +
      (opsRows
        ? '<div class="tbl-wrap" style="max-height:220px;overflow-y:auto;"><table class="studio-tbl"><thead><tr><th style="width:44px;" class="num">#</th><th style="width:120px;">Operation</th><th>Parameters</th></tr></thead><tbody>' + opsRows + '</tbody></table></div>'
        : '');

    if ($("btnAiCaptureAfter")) {
      $("btnAiCaptureAfter").addEventListener("click", () => {
        switchSection("viewport");
        withBusy($("btnCaptureNow"), "Capturing…", () => captureViewport(false));
      });
    }
    showToast((dryRun ? "Planned via " : "Drawn via ") + (r.model || "AI Router"));
    addLog("AI Router [" + (r.tier || "auto") + " · " + (r.model || "") + "] " + (dryRun ? "planned: " : "drew: ") + prompt.slice(0, 70));
  }

  if ($("btnAiConfigToggle")) {
    $("btnAiConfigToggle").addEventListener("click", () => {
      if ($("aiConfigPanel")) $("aiConfigPanel").classList.toggle("hidden");
      loadAiRouterConfig();
    });
  }
  if ($("aiProviderSel")) {
    $("aiProviderSel").addEventListener("change", () => {
      if (!AI_R.config || !AI_R.config.providers) return;
      const p = AI_R.config.providers[$("aiProviderSel").value];
      if (!p) return;
      if ($("aiFastModelInp")) $("aiFastModelInp").value = p.fast_model || "";
      if ($("aiProModelInp")) $("aiProModelInp").value = p.pro_model || "";
      if ($("aiKeyStatus")) {
        $("aiKeyStatus").textContent = p.requires_key
          ? (p.key_mask ? ("(saved " + p.key_mask + ")") : "(set env var or paste key)")
          : "(no key required)";
      }
    });
  }
  if ($("aiThresholdInp")) {
    $("aiThresholdInp").addEventListener("input", () => {
      if ($("aiThreshVal")) $("aiThreshVal").textContent = $("aiThresholdInp").value;
    });
  }
  if ($("btnAiConfigSave")) {
    $("btnAiConfigSave").addEventListener("click", async () => {
      const payload = {
        provider: $("aiProviderSel").value,
        fast_model: $("aiFastModelInp").value.trim(),
        pro_model: $("aiProModelInp").value.trim(),
        pro_threshold: Number($("aiThresholdInp").value || 60)
      };
      const k = ($("aiApiKeyInp") && $("aiApiKeyInp").value.trim()) || "";
      if (k) payload.api_key = k;
      const res = await postJson("/api/ai/config", payload);
      if (!res.ok) {
        $("aiConfigMsg").innerHTML = '<div class="banner warn">' + escapeHtml((res.error && res.error.message) || "Could not save settings") + '</div>';
        return;
      }
      AI_R.config = res;
      if ($("aiApiKeyInp")) $("aiApiKeyInp").value = "";
      renderAiConfigUi();
      $("aiConfigMsg").innerHTML = '<div class="banner ok">Saved AI Router settings (' + escapeHtml(res.provider) + ': ' + escapeHtml(res.fast_model) + ' / ' + escapeHtml(res.pro_model) + ').</div>';
      classifyAiPromptNow();
    });
  }
  if ($("aiModeSeg")) {
    $("aiModeSeg").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-ai-mode]");
      if (!b) return;
      AI_R.mode = b.dataset.aiMode;
      $("aiModeSeg").querySelectorAll("button").forEach(x => x.classList.toggle("active", x === b));
      classifyAiPromptNow();
    });
  }
  if ($("aiDrawPrompt")) {
    $("aiDrawPrompt").addEventListener("input", () => {
      clearTimeout(AI_R.debounceTimer);
      AI_R.debounceTimer = setTimeout(classifyAiPromptNow, 220);
    });
  }
  document.querySelectorAll(".ai-ex-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      if ($("aiDrawPrompt")) {
        $("aiDrawPrompt").value = btn.dataset.ex || "";
        classifyAiPromptNow();
      }
    });
  });
  if ($("btnAiPreview")) $("btnAiPreview").addEventListener("click", () => withBusy($("btnAiPreview"), "Planning…", () => runAiDraw(true)));
  if ($("btnAiDraw")) $("btnAiDraw").addEventListener("click", () => withBusy($("btnAiDraw"), "Drawing…", () => runAiDraw(false)));

  if (typeof CMD_ITEMS !== "undefined" && Array.isArray(CMD_ITEMS)) {
    CMD_ITEMS.unshift(
      { label: "AI Draw · Complexity Model Router", sub: "Drawing · Auto-route between Direct / Fast / Pro AI models", kw: "ai draw model router complexity gemini claude openai ollama flash pro", run: () => { switchSection("drawing"); const el = $("aiDrawRouterCard"); if (el) el.scrollIntoView({ behavior: "smooth", block: "start" }); } },
      { label: "Architectural Millwork & Joinery Sections", sub: "Drawing · Constructible Plan/Vertical Sections & Section from 3D", kw: "millwork joinery section plan cabinet banquette credenza 3d", run: () => { switchSection("drawing"); const el = $("cardMillworkSection"); if (el) el.scrollIntoView({ behavior: "smooth", block: "start" }); } }
    );
  }

  loadAiRouterConfig();

  // ---- 8. Architectural Millwork & Joinery Section Builder ----
  const MW_DEFAULTS = {
    shelving_credenza: { w: 2400, d: 550, h: 2700 },
    base_cabinet: { w: 2400, d: 600, h: 900 },
    tall_cabinet: { w: 2400, d: 600, h: 2400 },
    banquette: { w: 2200, d: 620, h: 1000 },
    reception_desk: { w: 2600, d: 800, h: 1100 }
  };

  function renderMillworkResult(res, label) {
    const host = $("mwResultHost");
    if (!host) return;
    if (!res || !res.ok) {
      host.innerHTML = '<div class="banner warn">' + escapeHtml((res && res.error && res.error.message) || "Millwork section failed") + '</div>';
      return;
    }
    const views = res.views || {};
    const rows = Object.keys(views).map(vk => {
      const v = views[vk] || {};
      const cnt = res.dry_run ? (v.panel_count || v.primitive_count || 0) + " panels planned" : (v.objects_created || 0) + " objs · " + (v.dimensions_created || 0) + " dims";
      const extra = (v.cut_parts !== undefined) ? (" (" + v.cut_parts + " cut / " + (v.beyond_parts || 0) + " beyond)") : "";
      return '<tr><td class="mono"><strong>' + escapeHtml(vk) + '</strong></td><td class="mono">' + escapeHtml(v.group_name || "dry-run preview") + '</td><td class="num">' + escapeHtml(cnt + extra) + '</td></tr>';
    }).join("");
    const baysTxt = (res.bays || []).map(b => "Bay " + b.index + ": " + b.type + " (" + b.clear_width_mm + " mm)").join(" · ");
    const strat = res.strategy ? (" · Strategy: " + res.strategy) : "";
    host.innerHTML =
      '<div class="banner ok"><strong>' + escapeHtml(label) + '</strong> — ' +
      escapeHtml(res.typology || "") + ' (' + Math.round(res.width_mm || 0) + ' × ' + Math.round(res.depth_mm || 0) + ' × ' + Math.round(res.height_mm || 0) + ' mm)' +
      escapeHtml(strat) + '</div>' +
      (baysTxt ? '<div class="muted mono" style="font-size:11px;margin:6px 0 8px;">' + escapeHtml(baysTxt) + '</div>' : '') +
      '<div class="table-wrap"><table class="tbl"><thead><tr><th>View</th><th>Group / Mode</th><th class="num">Geometry</th></tr></thead><tbody>' + rows + '</tbody></table></div>';
  }

  function collectMwPayload(dryRun) {
    return {
      typology: ($("mwTypology") && $("mwTypology").value) || "shelving_credenza",
      views: ($("mwViews") && $("mwViews").value) || "full_package",
      width_mm: Number(($("mwWidth") && $("mwWidth").value) || 2400),
      depth_mm: Number(($("mwDepth") && $("mwDepth").value) || 550),
      height_mm: Number(($("mwHeight") && $("mwHeight").value) || 2700),
      dry_run: !!dryRun,
      spec: {
        door_overlay: ($("mwOverlay") && $("mwOverlay").value) || "overlay",
        board_thick: Number(($("mwBoard") && $("mwBoard").value) || 18),
        plinth_h: Number(($("mwPlinth") && $("mwPlinth").value) || 100),
        reveal_gap: Number(($("mwReveal") && $("mwReveal").value) || 3),
        include_dims: !!($("mwDims") && $("mwDims").checked),
        include_callouts: !!($("mwCallouts") && $("mwCallouts").checked)
      }
    };
  }

  if ($("mwTypology")) {
    $("mwTypology").addEventListener("change", () => {
      const def = MW_DEFAULTS[$("mwTypology").value];
      if (!def) return;
      if ($("mwWidth")) $("mwWidth").value = String(def.w);
      if ($("mwDepth")) $("mwDepth").value = String(def.d);
      if ($("mwHeight")) $("mwHeight").value = String(def.h);
    });
  }
  if ($("btnMwDryRun")) {
    $("btnMwDryRun").addEventListener("click", () => withBusy($("btnMwDryRun"), "Previewing…", async () => {
      const res = await postJson("/api/drawing/millwork-section", collectMwPayload(true));
      renderMillworkResult(res, "Panel Preview (Dry Run)");
    }));
  }
  if ($("btnMwDraw")) {
    $("btnMwDraw").addEventListener("click", () => withBusy($("btnMwDraw"), "Drawing…", async () => {
      const res = await postJson("/api/drawing/millwork-section", collectMwPayload(false));
      renderMillworkResult(res, "Millwork Section Drawn");
      if (res && res.ok) showToast("Drew " + (res.total_objects || 0) + " millwork elements");
    }));
  }
  if ($("btnMwFrom3d")) {
    $("btnMwFrom3d").addEventListener("click", () => withBusy($("btnMwFrom3d"), "Sectioning 3D…", async () => {
      const p = collectMwPayload(false);
      const res = await postJson("/api/drawing/section-from-3d", {
        mode: "auto",
        views: p.views,
        spec: p.spec,
        dry_run: false
      });
      renderMillworkResult(res, "Sectioned from Selected 3D");
      if (res && res.ok) showToast("Sectioned 3D millwork object");
    }));
  }
