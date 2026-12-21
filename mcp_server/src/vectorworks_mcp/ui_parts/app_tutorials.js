  // =========================================================================
  // PER-ITEM INTERACTIVE TUTORIAL SYSTEM (All 12 Studio Sections)
  // - Non-blocking right slide-over drawer stays beside the live controls
  // - Click any step to scroll & spotlight the exact UI element on screen
  // - Auto-follows tab switches, tracks learned progress in localStorage
  // - One-line first-visit tip strip per tab (dismissible once, never nags)
  // =========================================================================

  const TUT_LEARNED_KEY = "vw_studio_tut_learned_v1";
  const TUT_DISMISSED_KEY = "vw_studio_tut_tip_dismissed_v1";

  const TUTORIALS = {
    statistics: {
      title: "Drawing Statistics",
      badge: "Read-only · Safe",
      time: "~1 min",
      summary: "Get live area KPIs (NEN 2580 / BOMA / IPMS), space breakdowns, FF&E counts, and version-to-version area deltas directly from your open Vectorworks file.",
      steps: [
        { title: "Load Live Metrics", desc: "Click Load Statistics to scan all spaces, layers, lighting, and furniture from the active document.", target: "#btnStatsRefresh" },
        { title: "Pick Measurement Standard", desc: "Switch between NEN 2580, BOMA, and IPMS to recalculate net/gross ratios instantly.", target: "#sec-statistics .toolbar" },
        { title: "Save Version Snapshot", desc: "Capture a baseline snapshot before major design revisions so you can track area deltas over time.", target: "#btnStatsRefresh" },
        { title: "Copy Studio Note", desc: "Use Copy Note to paste a clean formatted KPI summary directly into client emails or meeting minutes.", target: "#btnStatsCopyNote" }
      ],
      tips: [
        "Statistics are 100% read-only and never modify your .vwx file.",
        "If you switch .vwx files inside Vectorworks, stale stats clear automatically when you return to this tab."
      ]
    },
    health: {
      title: "Model Health Check",
      badge: "Read-only · Click to Zoom",
      time: "~1 min",
      summary: "Run a pre-issue audit for off-class objects, missing classes, stray geometry, and studio standard deviations — then jump straight to any issue in Vectorworks.",
      steps: [
        { title: "Run Health Check", desc: "Click Run check to score the active drawing (0–100) and group findings by severity.", target: "#btnHealthRun" },
        { title: "Filter by Severity", desc: "Focus on critical errors first before cleaning warnings or informational notices.", target: "#sec-health .toolbar" },
        { title: "Select or Zoom in VW", desc: "Click Select or Zoom on any finding row to highlight the exact offending objects in Vectorworks.", target: "#sec-health .card" }
      ],
      tips: [
        "Run Model Health right before using the Handover Pipeline — you can also enable the Strict QA Gate there to block issues automatically.",
        "00 Existing Situation is excluded by default so legacy survey geometry doesn't pollute your score."
      ]
    },
    viewport: {
      title: "Preview & RFI Capture",
      badge: "Markup Persists · PNG + MD",
      time: "~2 min",
      summary: "Grab live screenshots from Vectorworks, sketch redline markups (arrows, boxes, callout text), and export a stamped RFI package (PNG + Markdown note).",
      steps: [
        { title: "Capture Active View", desc: "Click Capture Now (or switch views/layers from the bar) to pull a crisp live image from Vectorworks.", target: "#btnCaptureNow" },
        { title: "Sketch Redline Markups", desc: "Pick Pen, Arrow, Box, or Text from the markup toolbar and choose S / M / L stroke sizes.", target: "#rfiMarkupBar" },
        { title: "Fill RFI Details", desc: "Enter an RFI ID (e.g. RFI-001), short title, and coordination question in the side card.", target: "#rfiCard" },
        { title: "Export Stamped RFI", desc: "Click Save RFI Package — all your drawn markups are baked directly into the exported PNG and logged in Session History.", target: "#rfiResultHost" }
      ],
      tips: [
        "Markups stay intact even after saving so you can tweak notes or re-export without redrawing.",
        "Use the top-bar Capture button from any tab to jump straight here and grab a quick screenshot."
      ]
    },
    planning: {
      title: "Project Planning (Excel Tracker)",
      badge: "Two-Way Excel · Write-Back",
      time: "~2 min",
      summary: "Link or upload your studio Excel planning tracker to see which drawings are due soon, filter by handover batch, and write progress updates back to Excel.",
      steps: [
        { title: "Link or Upload Excel Tracker", desc: "Click Upload .xlsx (browser upload) or Choose… (local file path) to connect your project schedule.", target: "#btnPlanUpload" },
        { title: "Filter Due & Overdue Items", desc: "Use the filter tabs (All / Due Soon / Overdue / Done) or filter by discipline group codes (e.g. R, B, M).", target: "#planFilterSeg" },
        { title: "Review Handover Batches", desc: "Check batch cards to see completion percentages per issue date before triggering a Handover package.", target: "#planBatches" },
        { title: "Update Status Back to Excel", desc: "Change row progress or status inline to keep your studio tracker synced with Vectorworks.", target: "#planTableHost" }
      ],
      tips: [
        "Each .vwx file remembers its own linked tracker automatically.",
        "Pair this tab with Handover Pipeline when a batch due date approaches."
      ]
    },
    drawing: {
      title: "Drawing, Auto-Dim & Auto-Tag",
      badge: "Single ⌘Z Undo · Dry-Run Safe",
      time: "~3 min",
      summary: "Automatically dimension viewports or design layers with centered numbers & opening chains, and auto-tag Furniture, Lighting, Walls, Plinths, and Electrical with collision avoidance.",
      steps: [
        { title: "AI Draw Complexity Router", desc: "Type any natural-language drawing request in AI Draw — the router automatically scores complexity (0–100) and picks Tier 0 Direct Engine, Tier 1 Fast Model, or Tier 2 Pro Reasoning.", target: "#aiDrawRouterCard" },
        { title: "Configure Auto-Dimension", desc: "Pick All Drawings (Viewports) or Design Layer, choose Basic / Walls & Rooms / Detailed, and toggle Doors & Windows chain.", target: "#autoDimCard" },
        { title: "Preview Before Placing Dims", desc: "Click Preview Plan first to verify exact counts, scale, and studio standard (e.g. D/DOCK) before clicking Auto-Dimension Now.", target: "#btnAdPreview" },
        { title: "Configure Auto-Tag Scope & Styles", desc: "In Auto-Tag below, switch between Design Layers or Sheet Viewports, pick your native Data Tag Style or Studio Badge per category, and optionally auto-attach a Record Format.", target: "#autoTagCard" },
        { title: "Avoid Overlap & Tag Safely", desc: "Keep Skip already-tagged and Avoid overlap ON, click Preview Plan, then Auto-Tag Selected. Click Locate on any result row to inspect tags in VW.", target: "#btnAtRun" },
        { title: "Quick FF&E Excel Export", desc: "Pick Studio Full, Client Presentation, or Procurement & QS template and export straight to .xlsx.", target: "#drwFfeTemplate" }
      ],
      tips: [
        "Every Auto-Dim and Auto-Tag run is wrapped in a single Vectorworks Undo event — press ⌘Z in VW if you want to tweak settings and re-run.",
        "00 Existing Situation is always protected and disabled from edits.",
        "Use Presets in the top bar to save your D/DOCK or client-specific dim & tag setups."
      ]
    },
    clean: {
      title: "Clean Drawing (D/DOCK Reclass)",
      badge: "Dry-Run First · 00 Protected",
      time: "~2 min",
      summary: "Audit messy consultant or DWG imports, map foreign classes onto studio D/DOCK standards, normalize text styles, and clean up without touching existing-situation layers.",
      steps: [
        { title: "Analyze Current Classes", desc: "Click Analyze to inspect every class in the active document and preview proposed studio mappings.", target: "#sec-clean .page-header" },
        { title: "Filter & Review Mappings", desc: "Search classes in the table and review which ones will be merged or restyled.", target: "#cleanFilter" },
        { title: "Toggle By-Class Enforcement", desc: "Enable Ensure Standard Classes or Enforce By-Class attributes to unify line weights and fills.", target: "#cleanEnsureStd" },
        { title: "Run Cleanup Safely", desc: "Execute the cleanup and review the summary banner — press ⌘Z in Vectorworks to revert if needed.", target: "#cleanResultHost" }
      ],
      tips: [
        "Always run Analyze before applying cleanup on an unfamiliar consultant DWG.",
        "After cleaning classes, jump to Auto-Tag or FF&E Schedule — clean classes make object detection far more accurate."
      ]
    },
    schedules: {
      title: "Schedules & FF&E Explorer",
      badge: "Click Locate → VW · 3 Excel Templates",
      time: "~2 min",
      summary: "Inspect and export live Rooms, Room Finish Takeoffs, Doors & Windows, FF&E Schedules, Cabinetry/Joinery, and Vectorworks Worksheets — with inline editing and Locate-in-VW.",
      steps: [
        { title: "Choose Schedule Kind", desc: "Switch between Rooms & Spaces, Room Finishes, Doors & Windows, FF&E Schedule, Cabinetry & Joinery, or Worksheets.", target: "#schKindSeg" },
        { title: "Load Live Model Data", desc: "Click Load Schedule to extract fresh items, areas, dimensions, and room containment from Vectorworks.", target: "#btnSchLoad" },
        { title: "Locate Items or Edit Inline", desc: "Click Zoom/Locate on any FF&E or Joinery row to jump straight to that object in VW, or edit costs/notes inline.", target: "#schTableBody" },
        { title: "Pick Template & Export", desc: "For FF&E, choose Studio Full (3-Sheet), Client Presentation, or Procurement & QS, then click Export .xlsx, .csv, or .json.", target: "#btnSchExportXlsx" }
      ],
      tips: [
        "Click category summary pills above the FF&E table to filter instantly by Furniture, Lighting, Millwork, etc.",
        "Client Presentation Excel hides internal VW fields and adds color-coded category swatches; Procurement & QS adds live Extended Cost formulas."
      ]
    },
    dataqa: {
      title: "Data QA & Two-Way Record Sync",
      badge: "Inline Bulk-Fix · VW_UUID Round-Trip",
      time: "~3 min",
      summary: "Catch blank Record Format fields before Data Tags and schedules go to sheets — fix small gaps inline right here, or round-trip bulk edits via Excel/CSV using stable VW_UUID keys.",
      steps: [
        { title: "Run Pre-Flight Record Audit", desc: "Click Audit Records and choose a Record Format to inspect fill rates and every object missing required fields.", target: "#btnQaRun" },
        { title: "Inline Bulk-Fix Blank Fields", desc: "Check the issue rows (or click Select All), pick the blank field + value, and click Fix Selected in VW to update objects immediately.", target: "#qaBulkFixBar" },
        { title: "Export Table for Specifiers", desc: "In Two-Way Sync below, export the Record Format to .xlsx or .csv so non-CAD team members can fill SKUs, suppliers, or lead times.", target: "#recordSyncCard" },
        { title: "Upload, Preview Diff & Apply", desc: "Upload the edited spreadsheet to inspect every field change line-by-line before pushing updates back onto exact Vectorworks objects.", target: "#recordSyncCard" }
      ],
      tips: [
        "Never delete or alter the VW_UUID column in Excel — it maps every edited row back to the exact Vectorworks handle without duplicates.",
        "Click Locate on any QA issue row to jump straight to that object in Vectorworks."
      ]
    },
    viewports: {
      title: "Sheets & Viewports",
      badge: "Batch Create · Title Block Sync",
      time: "~2 min",
      summary: "Batch-create Sheet Layers from a manual list or Excel drawing list, unify Title Block fields across all sheets, and inspect or update out-of-date sheet viewports.",
      steps: [
        { title: "Pick Sub-Workflow", desc: "Use the sub-tabs to switch between Create Sheets, Title Blocks, and Viewports.", target: "#vpSubTabSeg" },
        { title: "Create Sheets from Excel or Manual", desc: "Upload your drawing list or type sheet codes/titles to generate Sheet Layers + Title Blocks in bulk.", target: "#sec-viewports .card" },
        { title: "Batch Edit Title Blocks", desc: "Switch to Title Blocks to stamp Project Name, Revision, Status, or Issue Date across multiple sheets at once.", target: "#vpSubTabSeg" },
        { title: "Inspect & Update Viewports", desc: "Switch to Viewports to see out-of-date viewports, focus any viewport in VW, or refresh them all.", target: "#vpSubTabSeg" }
      ],
      tips: [
        "Download the built-in Excel template if you're setting up a brand-new project drawing list.",
        "You can also export a live Drawing Register (.xlsx / .csv) straight from the Sheets tab."
      ]
    },
    publish: {
      title: "Publish & Export (PDF / DWG / IFC / 3D)",
      badge: "Dialog-Free · Batch Export",
      time: "~2 min",
      summary: "Batch-export multiple Sheet Layers to PDF or DWG with automatic viewport updates, plus dialog-free IFC and 3D (STEP / OBJ / STL) exports.",
      steps: [
        { title: "Select Sheet Layers", desc: "Filter sheets by code or title, check the ones to issue, and optionally Save Set for reuse on future issues.", target: "#pubSheetList" },
        { title: "Set Output Folder & Naming", desc: "Choose your output directory and whether filenames include the document name prefix.", target: "#pubOutDir" },
        { title: "Publish PDF or Batch DWG", desc: "Click Publish Selected PDF (or Batch DWG) — out-of-date viewports update automatically first.", target: "#btnPublishSheets" },
        { title: "Dialog-Free CAD / BIM / 3D", desc: "Scroll to the CAD / BIM / 3D card below for clean IFC4 or 3D exports without Vectorworks popup dialogs.", target: "#cadExportCard" }
      ],
      tips: [
        "For full Friday client issues (QA Gate + Title Block stamp + PDF + DWG + FF&E Excel + Register), use the Handover Pipeline tab instead!"
      ]
    },
    handover: {
      title: "One-Click Handover Pipeline",
      badge: "Live SSE Progress · Cancellable",
      time: "~2 min",
      summary: "Combine QA/Health checking, Title Block stamping, Viewport updates, PDF/DWG publishing, FF&E Excel, and Drawing Register into one repeatable client issue folder.",
      steps: [
        { title: "Select Deliverable Sheets", desc: "Confirm which Sheet Layers belong in this client issue package and optionally enter an Issue Label (e.g. FD_RevB).", target: "#hoSheetList" },
        { title: "Toggle Pipeline Stages", desc: "Enable the stages you need — turn on Strict QA Gate to halt publishing if critical Model Health errors exist.", target: "#hoQaGate" },
        { title: "Optional Title Block Stamp", desc: "Toggle Batch-Stamp Title Blocks and fill Issue Date, Revision, or Status to stamp every selected sheet automatically.", target: "#hoStampTb" },
        { title: "Run & Watch Live Progress", desc: "Click Run Handover Package to watch real-time progress per sheet — click Cancel Job anytime to stop cleanly after the current step.", target: "#btnHoStart" }
      ],
      tips: [
        "Every run writes an ISSUE_MANIFEST.json inside the timestamped folder (YYYY-MM-DD_<Doc>_Issue/) listing all exported files and QA scores.",
        "Use Presets (top bar) to switch instantly between Client Presentation Issue and Procurement & Tender Package configs."
      ]
    },
    audits: {
      title: "Audits & Python Console",
      badge: "Power Users · Live vs.* Access",
      time: "~2 min",
      summary: "Run deep JSON document diagnostics (layer census, class usage, color/text scans) or execute custom Vectorworks Python (vs.*) scripts with optional Undo wrapping.",
      steps: [
        { title: "Run Document Audits", desc: "Pick any built-in audit button to inspect raw class styles, unused symbols, or text inventories across the model.", target: "#auditOutput" },
        { title: "Load a Starter Snippet", desc: "Use the snippet selector in the Python Console to load ready-made vs.* inspection scripts.", target: "#pySnippetSel" },
        { title: "Execute with Undo Protection", desc: "Keep Wrap in Undo checked when testing scripts that modify geometry, then run and inspect stdout below.", target: "#pyCode" }
      ],
      tips: [
        "Vectorworks runs Python 3.9.2 internally — stick to standard library imports plus import vs.",
        "Activity Log on the right records every Control Panel action executed during your session."
      ]
    }
  };

  const TUT_ORDER = [
    "statistics", "health", "viewport", "planning",
    "drawing", "clean", "schedules", "dataqa",
    "viewports", "publish", "handover", "audits"
  ];

  const TUT = {
    open: false,
    mode: "current", // "current" | "all"
    section: "statistics",
    stepIdx: 0,
    learned: new Set(),
    dismissedTips: new Set(),
    spotlightEl: null,
    spotlightTimer: null
  };

  function tutLoadPrefs() {
    try {
      const l = JSON.parse(window.localStorage.getItem(TUT_LEARNED_KEY) || "[]");
      if (Array.isArray(l)) TUT.learned = new Set(l);
    } catch (_) {}
    try {
      const d = JSON.parse(window.localStorage.getItem(TUT_DISMISSED_KEY) || "[]");
      if (Array.isArray(d)) TUT.dismissedTips = new Set(d);
    } catch (_) {}
  }

  function tutSavePrefs() {
    try { window.localStorage.setItem(TUT_LEARNED_KEY, JSON.stringify(Array.from(TUT.learned))); } catch (_) {}
    try { window.localStorage.setItem(TUT_DISMISSED_KEY, JSON.stringify(Array.from(TUT.dismissedTips))); } catch (_) {}
  }

  function tutCurrentSection() {
    const active = document.querySelector(".section-view.active");
    if (active && active.id && active.id.startsWith("sec-")) {
      const id = active.id.slice(4);
      if (TUTORIALS[id]) return id;
    }
    return "statistics";
  }

  function tutClearSpotlight() {
    if (TUT.spotlightTimer) {
      clearTimeout(TUT.spotlightTimer);
      TUT.spotlightTimer = null;
    }
    if (TUT.spotlightEl) {
      TUT.spotlightEl.classList.remove("tut-spotlight");
      TUT.spotlightEl = null;
    }
  }

  function tutSpotlightTarget(selector) {
    tutClearSpotlight();
    if (!selector) return;
    const el = document.querySelector(selector);
    if (!el) return;
    try {
      el.scrollIntoView({ behavior: "smooth", block: "center" });
    } catch (_) {}
    el.classList.add("tut-spotlight");
    TUT.spotlightEl = el;
    TUT.spotlightTimer = setTimeout(() => {
      if (TUT.spotlightEl === el) {
        el.classList.remove("tut-spotlight");
        TUT.spotlightEl = null;
      }
    }, 2600);
  }

  function tutUpdateBadges() {
    const count = TUT.learned.size;
    if ($("btnTutAllTab")) $("btnTutAllTab").textContent = "All Guides (" + count + "/" + TUT_ORDER.length + ")";
    document.querySelectorAll(".tut-pill-btn[data-tut-sec]").forEach(btn => {
      const sec = btn.dataset.tutSec;
      const isLearned = TUT.learned.has(sec);
      btn.classList.toggle("learned", isLearned);
      const q = btn.querySelector(".tut-q");
      if (q) q.textContent = isLearned ? "✓" : "?";
    });
    if ($("btnTutLearned")) {
      const isL = TUT.learned.has(TUT.section);
      $("btnTutLearned").textContent = isL ? "✓ Learned (Undo)" : "✓ Mark Learned";
      $("btnTutLearned").classList.toggle("btn-primary", !isL);
    }
  }

  function renderTutDrawer() {
    const body = $("tutDrawerBody");
    if (!body) return;
    const sec = TUTORIALS[TUT.section] ? TUT.section : "statistics";
    const guide = TUTORIALS[sec];
    tutUpdateBadges();

    if ($("tutModeSeg")) {
      $("tutModeSeg").querySelectorAll("button[data-tut-mode]").forEach(b => {
        b.classList.toggle("active", b.dataset.tutMode === TUT.mode);
      });
    }

    if (TUT.mode === "all") {
      $("tutDrawerTitle").textContent = "Studio Onboarding Guides";
      $("tutDrawerSub").textContent = TUT.learned.size + " of " + TUT_ORDER.length + " tools completed · click any tool to open its guide";
      const pct = Math.round((100 * TUT.learned.size) / TUT_ORDER.length);
      body.innerHTML =
        '<div class="prog-wrap" style="margin-bottom:12px;">' +
          '<div class="prog-head"><span>Onboarding Progress</span><strong class="num">' + pct + '%</strong></div>' +
          '<div class="prog-track"><div class="prog-fill" style="width:' + pct + '%;"></div></div>' +
        '</div>' +
        TUT_ORDER.map(id => {
          const g = TUTORIALS[id];
          const done = TUT.learned.has(id);
          return (
            '<div class="tut-index-item' + (id === sec ? ' current' : '') + '" data-tut-jump="' + escapeHtml(id) + '">' +
              '<div>' +
                '<div style="font-size:12.5px;font-weight:600;color:var(--ink);">' + escapeHtml(g.title) + '</div>' +
                '<div class="muted" style="font-size:11px;">' + escapeHtml(g.steps.length + ' steps · ' + g.time) + '</div>' +
              '</div>' +
              '<span class="badge ' + (done ? 'badge-high' : 'badge-neutral') + '">' + (done ? 'Learned' : 'Guide →') + '</span>' +
            '</div>'
          );
        }).join("");

      body.querySelectorAll(".tut-index-item[data-tut-jump]").forEach(item => {
        item.addEventListener("click", () => {
          const targetSec = item.dataset.tutJump;
          if (typeof switchSection === "function") switchSection(targetSec);
          TUT.section = targetSec;
          TUT.mode = "current";
          TUT.stepIdx = 0;
          renderTutDrawer();
        });
      });
      return;
    }

    const steps = guide.steps || [];
    if (TUT.stepIdx < 0 || TUT.stepIdx >= steps.length) TUT.stepIdx = 0;
    $("tutDrawerTitle").textContent = guide.title;
    $("tutDrawerSub").textContent = "Click any step to spotlight the control on screen";

    const stepPct = steps.length ? Math.round(((TUT.stepIdx + 1) / steps.length) * 100) : 100;
    const stepsHtml = steps.map((st, idx) =>
      '<div class="tut-step-card' + (idx === TUT.stepIdx ? ' active' : '') + '" data-tut-step="' + idx + '">' +
        '<span class="tut-step-num">' + (idx + 1) + '</span>' +
        '<div style="flex:1;min-width:0;">' +
          '<div class="tut-step-title">' +
            '<span>' + escapeHtml(st.title) + '</span>' +
            (st.target ? '<span class="tut-show-tag">Show ↗</span>' : '') +
          '</div>' +
          '<div class="tut-step-desc">' + escapeHtml(st.desc) + '</div>' +
        '</div>' +
      '</div>'
    ).join("");

    const tipsHtml = (guide.tips && guide.tips.length)
      ? '<div class="tut-tips-box"><h4>Studio Tips &amp; Gotchas</h4><ul>' +
          guide.tips.map(t => '<li>' + escapeHtml(t) + '</li>').join("") +
        '</ul></div>'
      : '';

    body.innerHTML =
      '<div class="tut-meta-row">' +
        '<span class="badge badge-neutral">' + escapeHtml(guide.badge) + '</span>' +
        '<span class="badge badge-neutral">' + escapeHtml(guide.time) + '</span>' +
      '</div>' +
      '<div class="tut-summary">' + escapeHtml(guide.summary) + '</div>' +
      '<div class="tut-stepper-bar">' +
        '<span class="muted" style="font-size:11.5px;">Step <strong>' + (TUT.stepIdx + 1) + '</strong> of ' + steps.length + '</span>' +
        '<div class="row" style="gap:6px;">' +
          '<button type="button" class="btn btn-sm" id="btnTutPrev"' + (TUT.stepIdx === 0 ? ' disabled' : '') + '>← Prev</button>' +
          '<button type="button" class="btn btn-primary btn-sm" id="btnTutNext">' + (TUT.stepIdx >= steps.length - 1 ? 'Done ✓' : 'Next Step →') + '</button>' +
        '</div>' +
      '</div>' +
      '<div class="prog-track" style="height:5px;margin-bottom:12px;"><div class="prog-fill" style="width:' + stepPct + '%;"></div></div>' +
      stepsHtml +
      tipsHtml;

    body.querySelectorAll(".tut-step-card[data-tut-step]").forEach(card => {
      card.addEventListener("click", () => {
        const idx = Number(card.dataset.tutStep);
        TUT.stepIdx = idx;
        renderTutDrawer();
        if (steps[idx] && steps[idx].target) tutSpotlightTarget(steps[idx].target);
      });
    });

    if ($("btnTutPrev")) {
      $("btnTutPrev").addEventListener("click", () => {
        if (TUT.stepIdx > 0) {
          TUT.stepIdx -= 1;
          renderTutDrawer();
          if (steps[TUT.stepIdx] && steps[TUT.stepIdx].target) tutSpotlightTarget(steps[TUT.stepIdx].target);
        }
      });
    }
    if ($("btnTutNext")) {
      $("btnTutNext").addEventListener("click", () => {
        if (TUT.stepIdx < steps.length - 1) {
          TUT.stepIdx += 1;
          renderTutDrawer();
          if (steps[TUT.stepIdx] && steps[TUT.stepIdx].target) tutSpotlightTarget(steps[TUT.stepIdx].target);
        } else {
          TUT.learned.add(sec);
          TUT.dismissedTips.add(sec);
          tutSavePrefs();
          tutUpdateBadges();
          const tip = document.querySelector('#sec-' + sec + ' .tut-tip-strip');
          if (tip) tip.remove();
          showToast("Marked " + guide.title + " as learned");
          closeTutDrawer();
        }
      });
    }
  }

  function openTutDrawer(sectionId, mode) {
    TUT.section = (sectionId && TUTORIALS[sectionId]) ? sectionId : tutCurrentSection();
    TUT.mode = mode || "current";
    TUT.stepIdx = 0;
    TUT.open = true;
    TUT.dismissedTips.add(TUT.section);
    tutSavePrefs();
    const tip = document.querySelector('#sec-' + TUT.section + ' .tut-tip-strip');
    if (tip) tip.remove();
    const drawer = $("tutorialDrawer");
    if (drawer) drawer.classList.add("open");
    renderTutDrawer();
    if (TUT.mode === "current") {
      const g = TUTORIALS[TUT.section];
      if (g && g.steps && g.steps[0] && g.steps[0].target) {
        tutSpotlightTarget(g.steps[0].target);
      }
    }
  }

  function closeTutDrawer() {
    TUT.open = false;
    tutClearSpotlight();
    const drawer = $("tutorialDrawer");
    if (drawer) drawer.classList.remove("open");
  }

  function injectPerSectionTutorialTriggers() {
    for (const secId of TUT_ORDER) {
      const secEl = $("sec-" + secId);
      const guide = TUTORIALS[secId];
      if (!secEl || !guide) continue;

      // 1. Add compact "? Guide" pill right beside the section's page-title
      const titleEl = secEl.querySelector(".page-title");
      if (titleEl && !secEl.querySelector(".tut-pill-btn")) {
        const pill = document.createElement("button");
        pill.type = "button";
        pill.className = "tut-pill-btn";
        pill.dataset.tutSec = secId;
        pill.title = "Open step-by-step guide for " + guide.title;
        pill.innerHTML = '<span class="tut-q">?</span><span>Guide</span>';
        pill.addEventListener("click", () => openTutDrawer(secId, "current"));
        const wrap = document.createElement("div");
        wrap.className = "tut-title-row";
        titleEl.parentNode.insertBefore(wrap, titleEl);
        wrap.appendChild(titleEl);
        wrap.appendChild(pill);
      }

      // 2. Add subtle 1-line first-visit tip strip (dismissible forever per tab)
      const headerEl = secEl.querySelector(".page-header");
      if (headerEl && !TUT.dismissedTips.has(secId) && !TUT.learned.has(secId) && !secEl.querySelector(".tut-tip-strip")) {
        const strip = document.createElement("div");
        strip.className = "tut-tip-strip";
        strip.innerHTML =
          '<span><strong>New to ' + escapeHtml(guide.title) + '?</strong> ' + escapeHtml(guide.steps.length + '-step interactive walkthrough (' + guide.time + ') — highlights each button on screen.') + '</span>' +
          '<div class="row" style="gap:6px;flex-shrink:0;">' +
            '<button type="button" class="btn btn-sm" data-tut-open="' + escapeHtml(secId) + '">Start Guide →</button>' +
            '<button type="button" class="btn btn-sm" data-tut-dismiss="' + escapeHtml(secId) + '" title="Hide tip">✕</button>' +
          '</div>';
        strip.querySelector("[data-tut-open]").addEventListener("click", () => openTutDrawer(secId, "current"));
        strip.querySelector("[data-tut-dismiss]").addEventListener("click", () => {
          TUT.dismissedTips.add(secId);
          tutSavePrefs();
          strip.remove();
        });
        headerEl.insertAdjacentElement("afterend", strip);
      }
    }
    tutUpdateBadges();
  }

  // Wire drawer controls
  if ($("btnTopGuide")) {
    $("btnTopGuide").addEventListener("click", () => {
      if (TUT.open && TUT.mode === "current" && TUT.section === tutCurrentSection()) closeTutDrawer();
      else openTutDrawer(tutCurrentSection(), "current");
    });
  }
  if ($("btnTutClose")) $("btnTutClose").addEventListener("click", closeTutDrawer);
  if ($("tutModeSeg")) {
    $("tutModeSeg").addEventListener("click", (e) => {
      const btn = e.target.closest("button[data-tut-mode]");
      if (!btn) return;
      TUT.mode = btn.dataset.tutMode;
      tutClearSpotlight();
      renderTutDrawer();
    });
  }
  if ($("btnTutLearned")) {
    $("btnTutLearned").addEventListener("click", () => {
      const sec = TUT.section;
      if (TUT.learned.has(sec)) TUT.learned.delete(sec);
      else {
        TUT.learned.add(sec);
        TUT.dismissedTips.add(sec);
        const tip = document.querySelector('#sec-' + sec + ' .tut-tip-strip');
        if (tip) tip.remove();
      }
      tutSavePrefs();
      renderTutDrawer();
    });
  }

  // Keep drawer synced whenever the user switches sidebar sections
  document.querySelectorAll(".nav-item[data-section]").forEach(btn => {
    btn.addEventListener("click", () => {
      const sec = btn.dataset.section;
      if (TUT.open && TUTORIALS[sec]) {
        TUT.section = sec;
        TUT.stepIdx = 0;
        tutClearSpotlight();
        if (TUT.mode === "current") renderTutDrawer();
      }
    });
  });

  // Keyboard shortcuts: '?' toggles current tool guide, 'Escape' closes drawer
  document.addEventListener("keydown", (e) => {
    const tag = (e.target && e.target.tagName) ? e.target.tagName.toLowerCase() : "";
    const editing = tag === "input" || tag === "textarea" || tag === "select" || (e.target && e.target.isContentEditable);
    if (e.key === "?" && !editing && !e.metaKey && !e.ctrlKey && !e.altKey) {
      e.preventDefault();
      if (TUT.open) closeTutDrawer();
      else openTutDrawer(tutCurrentSection(), "current");
    } else if (e.key === "Escape" && TUT.open) {
      closeTutDrawer();
    }
  });

  // Add to Command Palette (Cmd+K)
  if (typeof CMD_ITEMS !== "undefined" && Array.isArray(CMD_ITEMS)) {
    CMD_ITEMS.push(
      { label: "Open Interactive Guide for Current Tab", sub: "Tutorials · Step-by-step walkthrough with on-screen spotlight (?)", kw: "tutorial guide help walkthrough how to onboarding ?", run: () => openTutDrawer(tutCurrentSection(), "current") },
      { label: "Browse All 12 Tool Tutorials", sub: "Tutorials · Studio onboarding checklist across all tabs", kw: "tutorials all guides onboarding training help", run: () => openTutDrawer(tutCurrentSection(), "all") }
    );
  }

  tutLoadPrefs();
  injectPerSectionTutorialTriggers();
