  // =========================================================================
  // D/DOCK EDITORIAL LANDING PAGE, USER LOGIN, SAVED PROJECTS & HISTORY
  // =========================================================================

  const AUTH = {
    user: null,         // active signed-in user object, or null (Guest)
    users: [],          // known local profiles
    selectedUid: "",
    projects: [],
    history: [],
    lastTrackedDoc: "",
    uwTab: "projects"
  };

  function authShowErr(msg) {
    const el = $("landingLoginErr");
    if (!el) return;
    if (!msg) { el.classList.add("hidden"); el.textContent = ""; return; }
    el.textContent = msg;
    el.classList.remove("hidden");
  }

  function updateUserTopPill() {
    if ($("topUserInitials")) $("topUserInitials").textContent = AUTH.user ? (AUTH.user.initials || "U") : "G";
    if ($("topUserName")) {
      const cnt = AUTH.projects.length;
      $("topUserName").textContent = AUTH.user
        ? (AUTH.user.display_name + (cnt ? (" · " + cnt) : ""))
        : "Guest";
    }
  }

  function hideLandingGate() {
    const gate = $("landingGate");
    if (!gate || gate.classList.contains("hidden")) return;
    gate.classList.add("leaving");
    setTimeout(() => {
      gate.classList.add("hidden");
      gate.classList.remove("leaving");
    }, 300);
  }

  let _wmTypeTimers = [];
  const _WM_CARET_X = [605, 638, 746, 786];

  function replayLandingWriteAnimation() {
    _wmTypeTimers.forEach(t => clearTimeout(t));
    _wmTypeTimers = [];
    const svg = $("landingHeroSvg");
    if (!svg) return;
    const chars = Array.from(svg.querySelectorAll(".wm-char"));
    const caret = $("landingTypeCaret");
    if (!chars.length) return;

    const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduced) {
      chars.forEach(c => c.classList.add("typed"));
      if (caret) caret.classList.add("done");
      return;
    }

    // D/DOCK stays completely static; caret starts right after K and types . -> A -> I
    chars.forEach(c => c.classList.remove("typed"));
    if (caret) {
      caret.classList.remove("done");
      caret.setAttribute("x", String(_WM_CARET_X[0]));
    }

    const startDelay = 520;
    const stepMs = 220;
    chars.forEach((ch, idx) => {
      const tid = setTimeout(() => {
        ch.classList.add("typed");
        if (caret) caret.setAttribute("x", String(_WM_CARET_X[idx + 1] || 786));
      }, startDelay + idx * stepMs);
      _wmTypeTimers.push(tid);
    });

    // Let caret blink briefly after .AI finishes, then settle quietly
    const endTid = setTimeout(() => {
      if (caret) caret.classList.add("done");
    }, startDelay + chars.length * stepMs + 1450);
    _wmTypeTimers.push(endTid);
  }

  function showLandingGate(openLogin) {
    const gate = $("landingGate");
    if (!gate) return;
    gate.classList.remove("hidden", "leaving");
    replayLandingWriteAnimation();
    if (openLogin) {
      setLoginTab(AUTH.users.length ? "signin" : "register");
    }
  }

  if ($("landingHeroSvg")) {
    $("landingHeroSvg").addEventListener("click", replayLandingWriteAnimation);
    $("landingHeroSvg").addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); replayLandingWriteAnimation(); }
    });
  }

  let _armedDeleteUid = "";

  async function removeStudioProfile(uid) {
    authShowErr("");
    const res = await postJson("/api/auth/delete", { user_id: uid });
    if (!res.ok) {
      authShowErr((res.error && res.error.message) || "Could not remove profile.");
      return false;
    }
    _armedDeleteUid = "";
    AUTH.users = res.users || [];
    if (AUTH.selectedUid === uid) AUTH.selectedUid = AUTH.users.length ? AUTH.users[0].user_id : "";
    if (AUTH.user && AUTH.user.user_id === uid) {
      AUTH.user = null;
      AUTH.projects = [];
      AUTH.history = [];
      AUTH.lastTrackedDoc = "";
      updateUserTopPill();
    }
    renderLandingUsers();
    const nm = (res.deleted && res.deleted.display_name) || uid;
    showToast("Removed profile: " + nm);
    return true;
  }

  function renderLandingUsers() {
    const grid = $("landingUserGrid");
    const disp = $("landingProfileDisplay");
    const pinInp = $("landingLoginPin");
    if (!grid) return;
    if (!AUTH.users.length) {
      grid.innerHTML = '<div class="landing-muted-note">No saved profiles yet — click <strong>Create an account</strong> above or continue as Guest.</div>';
      if (disp) disp.value = "";
      if (pinInp) { pinInp.value = ""; pinInp.placeholder = "No profile selected"; }
      return;
    }
    if (!AUTH.selectedUid || !AUTH.users.some(u => u.user_id === AUTH.selectedUid)) {
      AUTH.selectedUid = AUTH.users[0].user_id;
    }
    grid.innerHTML = AUTH.users.map(u => {
      const sel = u.user_id === AUTH.selectedUid;
      const armed = u.user_id === _armedDeleteUid;
      const lock = u.has_pin ? " · PIN" : "";
      return (
        '<div class="landing-chip-wrap' + (sel ? ' selected' : '') + '">' +
          '<button type="button" class="landing-user-chip' + (sel ? ' selected' : '') + '" data-uid="' + escapeHtml(u.user_id) + '">' +
            '<span class="landing-avatar">' + escapeHtml(u.initials || "U") + '</span>' +
            '<span>' +
              '<div style="font-size:12px;font-weight:600;line-height:1.25;">' + escapeHtml(u.display_name) + '</div>' +
              '<div style="font-size:10.5px;color:rgba(255,255,255,0.5);">' + escapeHtml(u.role || "Designer") + ' · ' + escapeHtml(u.project_count || 0) + ' proj' + lock + '</div>' +
            '</span>' +
          '</button>' +
          '<button type="button" class="landing-chip-del' + (armed ? ' armed' : '') + '" data-del-uid="' + escapeHtml(u.user_id) + '" title="' + (armed ? 'Click again to permanently remove profile' : 'Remove profile') + '" aria-label="Remove profile ' + escapeHtml(u.display_name) + '">' + (armed ? 'Remove?' : '×') + '</button>' +
        '</div>'
      );
    }).join("");

    const activeU = AUTH.users.find(u => u.user_id === AUTH.selectedUid);
    if (disp && activeU) {
      disp.value = activeU.display_name + (activeU.role ? (" · " + activeU.role) : "");
    }
    if (pinInp) {
      pinInp.placeholder = (activeU && activeU.has_pin) ? "Enter your PIN…" : "No PIN required (1-click sign in)";
    }

    grid.querySelectorAll(".landing-user-chip").forEach(chip => {
      chip.addEventListener("click", () => {
        _armedDeleteUid = "";
        AUTH.selectedUid = chip.dataset.uid;
        authShowErr("");
        renderLandingUsers();
        const u = AUTH.users.find(x => x.user_id === AUTH.selectedUid);
        if (u && u.has_pin && $("landingLoginPin")) {
          $("landingLoginPin").value = "";
          $("landingLoginPin").focus();
        }
      });
    });

    grid.querySelectorAll(".landing-chip-del").forEach(btn => {
      btn.addEventListener("click", async (ev) => {
        ev.stopPropagation();
        const uid = btn.dataset.delUid;
        if (!uid) return;
        if (_armedDeleteUid !== uid) {
          _armedDeleteUid = uid;
          renderLandingUsers();
          return;
        }
        await removeStudioProfile(uid);
      });
    });
  }

  function setLoginTab(mode) {
    authShowErr("");
    const isReg = mode === "register";
    if ($("landingFormHeading")) $("landingFormHeading").textContent = isReg ? "Create an account" : "Login";
    if ($("btnLoginTabSignIn")) $("btnLoginTabSignIn").classList.toggle("hidden", !isReg);
    if ($("btnLoginTabNew")) $("btnLoginTabNew").classList.toggle("hidden", isReg);
    if ($("landingSignInPane")) $("landingSignInPane").classList.toggle("hidden", isReg);
    if ($("landingRegisterPane")) $("landingRegisterPane").classList.toggle("hidden", !isReg);
    if ($("btnLandingDoLogin")) $("btnLandingDoLogin").classList.toggle("hidden", isReg);
    if ($("btnLandingDoRegister")) $("btnLandingDoRegister").classList.toggle("hidden", !isReg);
    if (isReg && $("landingRegName")) $("landingRegName").focus();
  }

  function wirePinEyeToggle(btnId, inpId) {
    const btn = $(btnId), inp = $(inpId);
    if (!btn || !inp) return;
    btn.addEventListener("click", () => {
      inp.type = inp.type === "password" ? "text" : "password";
      inp.focus();
    });
  }
  wirePinEyeToggle("btnToggleLoginPin", "landingLoginPin");
  wirePinEyeToggle("btnToggleRegPin", "landingRegPin");

  // Run D/ -> D/DOCK typewriter animation on initial load
  replayLandingWriteAnimation();

  function hydrateActivityLogFromUser() {
    if (!AUTH.user) return;
    if (AUTH.history && AUTH.history.length) {
      STATE.logs = AUTH.history.slice(0, 60).map(h => {
        const tm = (h.timestamp || "").slice(11, 19) || h.timestamp || "";
        const doc = h.doc_name ? (" [" + h.doc_name + "] ") : " ";
        return "[" + tm + "]" + doc + h.message;
      });
      if ($("activityLog")) $("activityLog").textContent = STATE.logs.join("\n");
    }
  }

  async function syncUserActiveProject(docName) {
    if (!AUTH.user || !docName || docName === "Untitled.vwx") return;
    if (AUTH.lastTrackedDoc === docName) return;
    AUTH.lastTrackedDoc = docName;
    const docPath = (STATE.status && STATE.status.host_info && STATE.status.host_info.doc_path) || "";
    const res = await postJson("/api/user/projects", { doc_name: docName, doc_path: docPath });
    if (res.ok && Array.isArray(res.projects)) {
      AUTH.projects = res.projects;
      updateUserTopPill();
    }
  }

  function persistUserLog(msg) {
    if (!AUTH.user || !msg) return;
    // Avoid duplicating internal bridge sync noise
    if (String(msg).startsWith("Synced bridge:")) return;
    const docName = (STATE.status && STATE.status.host_info && STATE.status.host_info.doc_name) || "";
    postJson("/api/user/history", { message: String(msg), doc_name: docName, category: "studio" }).catch(() => {});
  }

  async function onUserSignedIn(user, projects, history) {
    AUTH.user = user;
    AUTH.projects = Array.isArray(projects) ? projects : [];
    AUTH.history = Array.isArray(history) ? history : [];
    AUTH.lastTrackedDoc = "";
    updateUserTopPill();
    hydrateActivityLogFromUser();
    hideLandingGate();

    const curDoc = (STATE.status && STATE.status.host_info && STATE.status.host_info.doc_name) || "";
    if (curDoc) syncUserActiveProject(curDoc);
    showToast("Welcome, " + user.display_name);
  }

  async function loadAuthUsers() {
    const res = await api("/api/auth/users");
    if (!res.ok) return;
    AUTH.users = res.users || [];
    renderLandingUsers();
    if (res.current_user) {
      const pRes = await api("/api/user/projects");
      AUTH.user = res.current_user;
      AUTH.projects = (pRes.ok && pRes.projects) ? pRes.projects : [];
      AUTH.history = (pRes.ok && pRes.history) ? pRes.history : [];
      updateUserTopPill();
      hydrateActivityLogFromUser();
      hideLandingGate();
    } else {
      updateUserTopPill();
    }
  }

  // ---- Landing Page Controls ----
  if ($("btnLandingRevealLogin")) {
    $("btnLandingRevealLogin").addEventListener("click", () => {
      setLoginTab(AUTH.users.length ? "signin" : "register");
    });
  }
  if ($("btnLoginTabSignIn")) $("btnLoginTabSignIn").addEventListener("click", () => setLoginTab("signin"));
  if ($("btnLoginTabNew")) $("btnLoginTabNew").addEventListener("click", () => setLoginTab("register"));

  function enterAsGuest() {
    AUTH.user = null;
    AUTH.projects = [];
    AUTH.history = [];
    updateUserTopPill();
    hideLandingGate();
    showToast("Entered as Guest (projects & history not saved)");
  }
  if ($("btnLandingGuest")) $("btnLandingGuest").addEventListener("click", enterAsGuest);
  if ($("btnLandingGuest2")) $("btnLandingGuest2").addEventListener("click", enterAsGuest);

  async function submitLandingLogin() {
    authShowErr("");
    if (!AUTH.selectedUid) {
      setLoginTab("register");
      authShowErr("Create a profile first to save projects & history.");
      return;
    }
    const pin = ($("landingLoginPin") && $("landingLoginPin").value) || "";
    const res = await postJson("/api/auth/login", { user_id: AUTH.selectedUid, pin: pin });
    if (!res.ok) {
      authShowErr((res.error && res.error.message) || "Sign in failed.");
      return;
    }
    await onUserSignedIn(res.user, res.projects, res.history);
  }

  async function submitLandingRegister() {
    authShowErr("");
    const name = ($("landingRegName") && $("landingRegName").value.trim()) || "";
    const role = ($("landingRegRole") && $("landingRegRole").value.trim()) || "Interior Architect";
    const pin = ($("landingRegPin") && $("landingRegPin").value) || "";
    if (!name) { authShowErr("Enter your name first."); return; }
    const res = await postJson("/api/auth/register", { display_name: name, role: role, pin: pin });
    if (!res.ok) {
      authShowErr((res.error && res.error.message) || "Could not create profile.");
      return;
    }
    AUTH.users = res.users || AUTH.users;
    await onUserSignedIn(res.user, [], []);
  }

  if ($("btnLandingDoLogin")) $("btnLandingDoLogin").addEventListener("click", submitLandingLogin);
  if ($("btnLandingDoRegister")) $("btnLandingDoRegister").addEventListener("click", submitLandingRegister);
  if ($("landingLoginPin")) {
    $("landingLoginPin").addEventListener("keydown", (e) => { if (e.key === "Enter") submitLandingLogin(); });
  }
  if ($("landingRegName")) {
    $("landingRegName").addEventListener("keydown", (e) => { if (e.key === "Enter") submitLandingRegister(); });
  }

  // ---- My Saved Projects & User History Modal ----
  function renderUwProjects() {
    const host = $("uwProjectsList");
    if (!host) return;
    if (!AUTH.user) {
      host.innerHTML = '<div class="banner">Signed in as <strong>Guest</strong>. Click <strong>Sign Out / Landing</strong> above to sign in or create your profile and save projects.</div>';
      if ($("uwSaveCurBar")) $("uwSaveCurBar").classList.add("hidden");
      return;
    }
    if ($("uwSaveCurBar")) $("uwSaveCurBar").classList.remove("hidden");
    const curDoc = ((STATE.status && STATE.status.host_info && STATE.status.host_info.doc_name) || "").toLowerCase();
    if (!AUTH.projects.length) {
      host.innerHTML = '<div class="muted">No saved projects yet — click <strong>Save Active .vwx</strong> above to pin your current project.</div>';
      return;
    }
    host.innerHTML = AUTH.projects.map(p => {
      const isCur = curDoc && (p.doc_name || "").toLowerCase() === curDoc;
      return (
        '<div class="proj-card' + (isCur ? ' active-doc' : '') + '">' +
          '<div class="row" style="justify-content:space-between;gap:8px;">' +
            '<div>' +
              '<strong>' + (p.pinned ? '★ ' : '') + escapeHtml(p.doc_name) + '</strong> ' +
              (isCur ? '<span class="badge badge-high">Active in VW</span> ' : '') +
              (p.phase ? '<span class="badge badge-neutral">' + escapeHtml(p.phase) + '</span>' : '') +
            '</div>' +
            '<div class="row" style="gap:5px;">' +
              '<button type="button" class="btn btn-sm" data-uw-pin="' + escapeHtml(p.id) + '">' + (p.pinned ? 'Unpin' : 'Pin') + '</button>' +
              '<button type="button" class="btn btn-sm" data-uw-hist="' + escapeHtml(p.doc_name) + '">History</button>' +
              '<button type="button" class="btn btn-sm" data-uw-del="' + escapeHtml(p.id) + '">Remove</button>' +
            '</div>' +
          '</div>' +
          '<div class="muted" style="font-size:11.5px;">' +
            (p.client ? ('Client: <strong>' + escapeHtml(p.client) + '</strong> · ') : '') +
            'Last opened: ' + escapeHtml(p.last_opened || "—") +
            (p.notes ? (' · ' + escapeHtml(p.notes)) : '') +
          '</div>' +
        '</div>'
      );
    }).join("");

    host.querySelectorAll("button[data-uw-pin]").forEach(btn => {
      btn.addEventListener("click", async () => {
        const p = AUTH.projects.find(x => x.id === btn.dataset.uwPin);
        if (!p) return;
        const res = await postJson("/api/user/projects", { id: p.id, doc_name: p.doc_name, pinned: !p.pinned });
        if (res.ok) { AUTH.projects = res.projects || []; renderUwProjects(); }
      });
    });
    host.querySelectorAll("button[data-uw-hist]").forEach(btn => {
      btn.addEventListener("click", () => {
        switchUwTab("history");
        if ($("uwHistoryFilter")) $("uwHistoryFilter").value = btn.dataset.uwHist;
        renderUwHistory();
      });
    });
    host.querySelectorAll("button[data-uw-del]").forEach(btn => {
      btn.addEventListener("click", async () => {
        const res = await api("/api/user/projects", {
          method: "DELETE",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ id: btn.dataset.uwDel })
        });
        if (res.ok) { AUTH.projects = res.projects || []; updateUserTopPill(); renderUwProjects(); }
      });
    });
  }

  function renderUwHistory() {
    const host = $("uwHistoryList");
    if (!host) return;
    const filterDoc = ($("uwHistoryFilter") && $("uwHistoryFilter").value) || "";
    const items = filterDoc
      ? AUTH.history.filter(h => (h.doc_name || "").toLowerCase() === filterDoc.toLowerCase())
      : AUTH.history;
    if ($("uwHistoryCount")) $("uwHistoryCount").textContent = items.length + " event(s)";
    if (!items.length) {
      host.innerHTML = '<div class="muted">No saved history entries yet for this filter.</div>';
      return;
    }
    host.innerHTML = items.map(h =>
      '<div class="ho-step" style="margin-bottom:6px;">' +
        '<span><strong>' + escapeHtml(h.message) + '</strong>' +
          (h.doc_name ? (' <span class="badge badge-neutral">' + escapeHtml(h.doc_name) + '</span>') : '') +
        '</span>' +
        '<span class="muted mono" style="font-size:11px;white-space:nowrap;">' + escapeHtml(h.timestamp || "") + '</span>' +
      '</div>'
    ).join("");
  }

  function switchUwTab(tab) {
    AUTH.uwTab = tab || "projects";
    if ($("uwTabSeg")) {
      $("uwTabSeg").querySelectorAll("button[data-uw-tab]").forEach(b => b.classList.toggle("active", b.dataset.uwTab === AUTH.uwTab));
    }
    if ($("uwProjectsPane")) $("uwProjectsPane").classList.toggle("hidden", AUTH.uwTab !== "projects");
    if ($("uwHistoryPane")) $("uwHistoryPane").classList.toggle("hidden", AUTH.uwTab !== "history");
  }

  let _uwDeleteArmed = false;

  async function openUserWorkspaceModal() {
    _uwDeleteArmed = false;
    if ($("btnUwDeleteProfile")) {
      $("btnUwDeleteProfile").classList.toggle("hidden", !AUTH.user);
      $("btnUwDeleteProfile").textContent = "Remove Profile";
    }
    if ($("userWorkspaceModal")) $("userWorkspaceModal").classList.remove("hidden");
    if (AUTH.user) {
      $("uwTitle").textContent = AUTH.user.display_name + " — Studio Workspace";
      $("uwSub").textContent = (AUTH.user.role || "Designer") + " · Saved projects, per-user history & custom studio presets";
      const res = await api("/api/user/projects");
      if (res.ok) {
        AUTH.projects = res.projects || [];
        AUTH.history = res.history || [];
        updateUserTopPill();
      }
      if ($("uwHistoryFilter")) {
        const docs = Array.from(new Set(AUTH.projects.map(p => p.doc_name).concat(AUTH.history.map(h => h.doc_name)).filter(Boolean)));
        $("uwHistoryFilter").innerHTML = '<option value="">All Projects</option>' + docs.map(d => '<option value="' + escapeHtml(d) + '">' + escapeHtml(d) + '</option>').join("");
      }
    } else {
      $("uwTitle").textContent = "Guest Session";
      $("uwSub").textContent = "Sign in on the D/DOCK Landing Page to save projects & keep per-user history";
    }
    switchUwTab("projects");
    renderUwProjects();
    renderUwHistory();
  }

  if ($("btnUserWorkspace")) $("btnUserWorkspace").addEventListener("click", openUserWorkspaceModal);
  if ($("btnUwClose")) $("btnUwClose").addEventListener("click", () => $("userWorkspaceModal").classList.add("hidden"));
  if ($("userWorkspaceModal")) {
    $("userWorkspaceModal").addEventListener("click", (e) => {
      if (e.target === $("userWorkspaceModal")) $("userWorkspaceModal").classList.add("hidden");
    });
  }
  if ($("uwTabSeg")) {
    $("uwTabSeg").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-uw-tab]");
      if (b) { switchUwTab(b.dataset.uwTab); renderUwHistory(); }
    });
  }
  if ($("uwHistoryFilter")) $("uwHistoryFilter").addEventListener("change", renderUwHistory);

  if ($("btnUwSaveCurrent")) {
    $("btnUwSaveCurrent").addEventListener("click", async () => {
      const docName = (STATE.status && STATE.status.host_info && STATE.status.host_info.doc_name) || "";
      const docPath = (STATE.status && STATE.status.host_info && STATE.status.host_info.doc_path) || "";
      if (!docName) { showToast("No active Vectorworks document detected"); return; }
      const res = await postJson("/api/user/projects", {
        doc_name: docName,
        doc_path: docPath,
        client: ($("uwProjClient") && $("uwProjClient").value.trim()) || "",
        phase: ($("uwProjPhase") && $("uwProjPhase").value) || "FD",
        notes: ($("uwProjNotes") && $("uwProjNotes").value.trim()) || ""
      });
      if (!res.ok) { showToast((res.error && res.error.message) || "Could not save project"); return; }
      AUTH.projects = res.projects || [];
      updateUserTopPill();
      renderUwProjects();
      showToast("Saved project: " + docName);
    });
  }

  if ($("btnUwDeleteProfile")) {
    $("btnUwDeleteProfile").addEventListener("click", async () => {
      if (!AUTH.user) return;
      if (!_uwDeleteArmed) {
        _uwDeleteArmed = true;
        $("btnUwDeleteProfile").textContent = "Confirm Remove?";
        return;
      }
      const uid = AUTH.user.user_id;
      const ok = await removeStudioProfile(uid);
      _uwDeleteArmed = false;
      if (ok) {
        $("userWorkspaceModal").classList.add("hidden");
        await loadAuthUsers();
        showLandingGate(true);
      }
    });
  }

  if ($("btnUwSignOut")) {
    $("btnUwSignOut").addEventListener("click", async () => {
      await postJson("/api/auth/logout", {});
      AUTH.user = null;
      AUTH.projects = [];
      AUTH.history = [];
      AUTH.lastTrackedDoc = "";
      updateUserTopPill();
      $("userWorkspaceModal").classList.add("hidden");
      await loadAuthUsers();
      showLandingGate(true);
    });
  }

  // Register in Command Palette (Cmd+K)
  if (typeof CMD_ITEMS !== "undefined" && Array.isArray(CMD_ITEMS)) {
    CMD_ITEMS.unshift(
      { label: "My Saved Projects & User History", sub: "Profile · Manage your projects, client notes & personal activity log", kw: "projects user profile history account saved workspace", run: () => openUserWorkspaceModal() },
      { label: "Switch User / D/DOCK Landing Page", sub: "Profile · Return to landing page & switch studio account", kw: "login logout switch user landing page sign out ddock", run: async () => { await postJson("/api/auth/logout", {}); AUTH.user = null; updateUserTopPill(); await loadAuthUsers(); showLandingGate(false); } }
    );
  }

  loadAuthUsers();
