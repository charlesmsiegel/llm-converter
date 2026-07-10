"use strict";

/* assetdeck transfer-view frontend (Plan 6 Task 4). Vanilla JS, no build
 * step, no external assets. Talks only to the JSON endpoints in
 * assetdeck/web/api.py — see that file's docstring for the plan-then-execute
 * contract this UI implements. */

const FRAMEWORKS = ["claude", "kiro-ide", "kiro-cli", "codex"];
const KINDS = ["skill", "agent", "command", "hook", "mcp_server", "context"];

const state = {
  locations: [],       // /api/state locations
  instances: [],        // /api/inventory instances
  notices: [],
  selected: null,        // the source AssetInstance-shaped object chosen in pane A
  lastPlanBody: null,    // body used for the most recent /api/plan call
  lastPlan: null,        // response of the most recent /api/plan call
  roots: [],             // /api/state roots (inventory "no roots" empty state)
  groups: [],            // /api/status groups
  drawerGroup: null,      // currently open detail-drawer group ({kind, name, ...})
  drawerContainer: null,  // container key of the instance shown in the drawer
  drawerAsset: null,      // last /api/asset response shown in the drawer
};

function el(id) {
  return document.getElementById(id);
}

async function fetchJSON(url, options) {
  const resp = await fetch(url, options);
  let body = null;
  try {
    body = await resp.json();
  } catch (e) {
    body = null;
  }
  return { status: resp.status, ok: resp.ok, body };
}

/* ---------- bootstrap ---------- */

let bootstrapped = false;

async function loadAll() {
  try {
    const [stateResp, invResp] = await Promise.all([
      fetchJSON("/api/state"),
      fetchJSON("/api/inventory"),
    ]);
    state.locations = stateResp.body.locations;
    state.roots = stateResp.body.roots;
    state.instances = invResp.body.instances;
    state.notices = invResp.body.notices;

    populateLocationSelect(el("pane-a-location"));
    populateLocationSelect(el("pane-b-location"));
    // Only default pane B to a distinct location on first load — on later
    // refreshes (e.g. after a successful execute) keep whatever the user
    // already had selected, which populateLocationSelect just restored.
    // Prefer the first repo: globals come first (one entry per framework),
    // and pane A already defaults to the first of those.
    if (!bootstrapped && el("pane-b-location").options.length > 1) {
      const firstRepo = state.locations.findIndex((l) => l.framework === null);
      el("pane-b-location").selectedIndex = firstRepo !== -1 ? firstRepo : 1;
    }
    bootstrapped = true;

    renderNotices();
    renderTree("a");
    renderTree("b");
    updateActionState();
  } catch (e) {
    showToast(`Failed to load: ${e && e.message ? e.message : e}`, "error");
  }
}

function populateLocationSelect(selectEl) {
  const previous = selectEl.value;
  selectEl.innerHTML = "";
  for (const loc of state.locations) {
    const opt = document.createElement("option");
    opt.value = loc.container;
    opt.textContent = loc.path ? `${loc.label} (${loc.path})` : loc.label;
    selectEl.appendChild(opt);
  }
  if (previous && [...selectEl.options].some((o) => o.value === previous)) {
    selectEl.value = previous;
  }
}

function locationByKey(key) {
  return state.locations.find((l) => l.container === key) || null;
}

/* Per-framework global locations share one scan container ("global"), so an
 * instance belongs to a location when its container matches AND — for a
 * global slice — it carries that slice's framework tag. */
function instanceInLocation(inst, loc) {
  if (!loc || inst.container !== loc.scan_container) return false;
  return !loc.framework || inst.frameworks.includes(loc.framework);
}

function renderNotices() {
  const badge = el("notices-badge");
  const count = state.notices.length;
  el("notices-count").textContent = String(count);
  badge.hidden = count === 0;

  const list = el("notices-list");
  list.innerHTML = "";
  for (const notice of state.notices) {
    const li = document.createElement("li");
    li.textContent = notice;
    list.appendChild(li);
  }
}

/* ---------- asset trees ---------- */

function renderTree(pane) {
  const loc = locationByKey(el(`pane-${pane}-location`).value);
  const treeEl = el(`pane-${pane}-tree`);
  treeEl.innerHTML = "";

  const items = state.instances.filter((i) => instanceInLocation(i, loc));
  const byKind = new Map();
  for (const item of items) {
    if (!byKind.has(item.kind)) byKind.set(item.kind, []);
    byKind.get(item.kind).push(item);
  }

  if (byKind.size === 0) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "No assets here.";
    treeEl.appendChild(empty);
    return;
  }

  for (const kind of [...byKind.keys()].sort()) {
    const details = document.createElement("details");
    details.open = true;
    const summary = document.createElement("summary");
    summary.textContent = kind;
    details.appendChild(summary);

    const list = document.createElement("ul");
    list.className = "asset-list";
    for (const item of byKind.get(kind).sort((x, y) => x.name.localeCompare(y.name))) {
      list.appendChild(renderAssetRow(pane, item));
    }
    details.appendChild(list);
    treeEl.appendChild(details);
  }
}

function renderAssetRow(pane, item) {
  const li = document.createElement("li");
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "asset-row";
  if (pane === "a" && state.selected && sameAsset(state.selected, item)) {
    btn.classList.add("selected");
    btn.setAttribute("aria-pressed", "true");
  } else {
    btn.setAttribute("aria-pressed", "false");
  }

  // Nested assets inside a git repo carry the full unique name
  // ("frontend/AGENTS.md") plus a subpath ("frontend"); show the bare name
  // with the in-repo location alongside instead of the raw prefixed name.
  const nested = item.subpath && item.name.startsWith(item.subpath + "/");
  const nameSpan = document.createElement("span");
  nameSpan.className = "asset-name";
  nameSpan.textContent = nested
    ? item.name.slice(item.subpath.length + 1) : item.name;
  btn.appendChild(nameSpan);

  if (nested) {
    const subpath = document.createElement("span");
    subpath.className = "asset-subpath";
    subpath.textContent = `${item.subpath}/`;
    btn.appendChild(subpath);
  }

  for (const fw of item.frameworks) {
    const badge = document.createElement("span");
    badge.className = "badge framework-badge";
    badge.textContent = fw;
    btn.appendChild(badge);
  }

  const hash = document.createElement("span");
  hash.className = "hash8";
  hash.textContent = item.hash ? item.hash.slice(0, 8) : "";
  btn.appendChild(hash);

  if (pane === "a") {
    btn.addEventListener("click", () => selectSourceAsset(item));
  }
  li.appendChild(btn);
  return li;
}

function sameAsset(a, b) {
  return a.container === b.container && a.kind === b.kind && a.name === b.name
    && a.path === b.path;
}

function selectSourceAsset(item) {
  state.selected = item;
  renderTree("a");
  updateActionState();
}

function updateActionState() {
  const has = state.selected !== null;
  el("action-copy").disabled = !has;
  el("action-move").disabled = !has;
  el("action-translate").disabled = !has;
  el("selection-summary").textContent = has
    ? `Selected: ${state.selected.kind} "${state.selected.name}" (${state.selected.frameworks.join(", ")})`
    : "No asset selected.";
  if (!has) {
    el("translate-target-wrap").hidden = true;
  }
}

/* ---------- actions -> plan -> modal -> execute ---------- */

function sourceSelector() {
  if (!state.selected) {
    showToast("Select an asset first.", "error");
    return null;
  }
  const item = state.selected;
  return {
    container: item.container,
    kind: item.kind,
    name: item.name,
    framework: item.frameworks[0] || null,
  };
}

function buildPlanBody(op, targetFramework) {
  const source = sourceSelector();
  if (source === null) return null;
  return {
    op,
    source,
    dest_container: el("pane-b-location").value,
    target_framework: targetFramework || null,
  };
}

async function runPlan(body) {
  const resp = await fetchJSON("/api/plan", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!resp.ok) {
    showToast(`Plan refused: ${resp.body ? resp.body.error : "unknown error"}`, "error");
    return null;
  }
  state.lastPlanBody = body;
  state.lastPlan = resp.body;
  openPlanDialog(body, resp.body);
  return resp.body;
}

function openPlanDialog(body, plan) {
  el("plan-dialog-title").textContent = `Confirm ${body.op}`;
  const container = el("plan-dialog-body");
  container.innerHTML = "";

  const files = plan.actions
    ? plan.actions.map((a) => `${a.op}: ${a.src_path} → ${a.dest_path}`)
    : plan.files;
  const filesHeading = document.createElement("h3");
  filesHeading.textContent = "Files";
  container.appendChild(filesHeading);
  const fileList = document.createElement("ul");
  for (const f of files || []) {
    const li = document.createElement("li");
    li.textContent = f;
    fileList.appendChild(li);
  }
  container.appendChild(fileList);

  if (plan.warnings && plan.warnings.length) {
    const warnHeading = document.createElement("h3");
    warnHeading.textContent = "Warnings";
    container.appendChild(warnHeading);
    const warnList = document.createElement("ul");
    warnList.className = "warnings";
    for (const w of plan.warnings) {
      const li = document.createElement("li");
      li.textContent = w;
      warnList.appendChild(li);
    }
    container.appendChild(warnList);
  }

  if (plan.notes && plan.notes.length) {
    const notesHeading = document.createElement("h3");
    notesHeading.textContent = "Notes";
    container.appendChild(notesHeading);
    const notesList = document.createElement("ul");
    notesList.className = "notes";
    for (const n of plan.notes) {
      const li = document.createElement("li");
      li.textContent = n;
      if (n.includes("LOSSY")) li.classList.add("lossy");
      notesList.appendChild(li);
    }
    container.appendChild(notesList);
  }

  el("plan-dialog").showModal();
}

async function confirmPlan() {
  const body = { ...state.lastPlanBody, token: state.lastPlan.token, confirm: true };
  const resp = await fetchJSON("/api/execute", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

  el("plan-dialog").close();

  if (resp.status === 409) {
    el("stale-dialog").showModal();
    return;
  }
  if (!resp.ok) {
    showToast(`Execute failed: ${resp.body ? resp.body.error : "unknown error"}`, "error");
    return;
  }

  showToast(`Done: ${(resp.body.performed || []).length} file(s) written.`, "ok");
  state.selected = null;
  await loadAll();
}

async function rebuildStalePlan() {
  el("stale-dialog").close();
  if (state.lastPlanBody) {
    await runPlan(state.lastPlanBody);
  }
}

/* ---------- toast ---------- */

let toastTimer = null;
function showToast(message, kind) {
  const toast = el("toast");
  toast.textContent = message;
  toast.className = `toast toast-${kind || "ok"}`;
  toast.hidden = false;
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    toast.hidden = true;
  }, 4000);
}

/* ---------- scan-folder (roots) management ---------- */

function openRootsDialog() {
  renderRootsList();
  el("roots-error").hidden = true;
  el("roots-add-path").value = "";
  el("roots-dialog").showModal();
}

function renderRootsList() {
  const list = el("roots-list");
  list.innerHTML = "";
  el("roots-list-empty").hidden = state.roots.length !== 0;
  for (const root of state.roots) {
    const li = document.createElement("li");
    const span = document.createElement("span");
    span.className = "root-path";
    span.textContent = root;
    li.appendChild(span);

    const btn = document.createElement("button");
    btn.type = "button";
    btn.textContent = "Remove";
    btn.addEventListener("click", () => removeRoot(root));
    li.appendChild(btn);
    list.appendChild(li);
  }
}

function showRootsError(message) {
  const err = el("roots-error");
  err.textContent = message;
  err.hidden = false;
}

async function refreshAfterRootsChange(body) {
  state.roots = body.roots;
  renderRootsList();
  el("roots-error").hidden = true;
  await loadAll();
  if (!el("panel-inventory").hidden) {
    await loadInventoryStatus();
  }
}

async function addRoot(path) {
  const resp = await fetchJSON("/api/roots", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  });
  if (!resp.ok) {
    showRootsError(resp.body ? resp.body.error : "unknown error");
    return;
  }
  el("roots-add-path").value = "";
  await refreshAfterRootsChange(resp.body);
  showToast("Folder added.", "ok");
}

async function removeRoot(path) {
  const resp = await fetchJSON("/api/roots/remove", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  });
  if (!resp.ok) {
    showRootsError(resp.body ? resp.body.error : "unknown error");
    return;
  }
  await refreshAfterRootsChange(resp.body);
  showToast("Folder removed.", "ok");
}

/* ---------- inventory view ---------- */

function populateKindFilter() {
  const select = el("inventory-kind-filter");
  if (select.options.length > 1) return; // already populated
  for (const kind of KINDS) {
    const opt = document.createElement("option");
    opt.value = kind;
    opt.textContent = kind;
    select.appendChild(opt);
  }
}

async function loadInventoryStatus() {
  const [stateResp, statusResp] = await Promise.all([
    fetchJSON("/api/state"),
    fetchJSON("/api/status"),
  ]);
  if (stateResp.ok) state.roots = stateResp.body.roots;
  if (!statusResp.ok) {
    showToast(
      `Failed to load inventory: ${statusResp.body ? statusResp.body.error : "unknown error"}`,
      "error");
    return;
  }
  state.groups = statusResp.body.groups;
  renderInventoryTable();

  // Keep an open drawer in sync with the fresh scan (e.g. after an adopt).
  if (state.drawerGroup) {
    const refreshed = state.groups.find(
      (g) => g.kind === state.drawerGroup.kind && g.name === state.drawerGroup.name);
    if (refreshed) {
      const stillThere = refreshed.instances.some(
        (i) => i.container === state.drawerContainer);
      await openDetailDrawer(refreshed, stillThere ? state.drawerContainer : null);
    } else {
      closeDetailDrawer();
    }
  }
}

function renderInventoryTable() {
  populateKindFilter();
  const kindFilter = el("inventory-kind-filter").value;
  const groups = state.groups.filter((g) => !kindFilter || g.kind === kindFilter);

  const rootsEmpty = el("inventory-roots-empty");
  const driftBanner = el("inventory-drift-banner");
  const tableEmpty = el("inventory-empty");
  const table = el("inventory-table");

  const noRoots = state.roots.length === 0;
  rootsEmpty.hidden = !noRoots;
  driftBanner.hidden = true;
  tableEmpty.hidden = true;
  table.hidden = true;

  if (noRoots) {
    return;
  }

  if (groups.length === 0) {
    tableEmpty.hidden = false;
    return;
  }

  table.hidden = false;
  const anyDrift = groups.some((g) => !g.in_sync);
  if (!anyDrift) {
    driftBanner.hidden = false;
    driftBanner.textContent = "No drift detected — all tracked assets are in sync.";
  }

  const body = el("inventory-table-body");
  body.innerHTML = "";
  for (const group of groups) {
    body.appendChild(renderInventoryRow(group));
  }
}

function renderInventoryRow(group) {
  const tr = document.createElement("tr");
  tr.setAttribute("tabindex", "0");
  tr.setAttribute("role", "button");

  const kindTd = document.createElement("td");
  kindTd.textContent = group.kind;
  tr.appendChild(kindTd);

  const nameTd = document.createElement("td");
  nameTd.textContent = group.name;
  tr.appendChild(nameTd);

  const syncTd = document.createElement("td");
  syncTd.textContent = group.in_sync ? "in sync" : "DRIFT";
  syncTd.className = group.in_sync ? "sync-ok" : "sync-drift";
  tr.appendChild(syncTd);

  const instTd = document.createElement("td");
  const chipList = document.createElement("ul");
  chipList.className = "chip-list";
  for (const inst of group.instances) {
    const li = document.createElement("li");
    li.className = "chip";
    const badge = document.createElement("span");
    badge.className = `badge badge-${inst.badge}`;
    badge.textContent = `${inst.label} · ${inst.badge}`;
    li.appendChild(badge);
    chipList.appendChild(li);
  }
  instTd.appendChild(chipList);
  tr.appendChild(instTd);

  const firstContainer = group.instances[0] ? group.instances[0].container : null;
  tr.addEventListener("click", () => openDetailDrawer(group, firstContainer));
  tr.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      if (e.key === " ") e.preventDefault();
      openDetailDrawer(group, firstContainer);
    }
  });
  return tr;
}

/* ---------- detail drawer ---------- */

async function openDetailDrawer(group, container) {
  const targetContainer = container
    || (group.instances[0] && group.instances[0].container);
  if (!targetContainer) {
    showToast("No instances to show.", "error");
    return;
  }
  state.drawerGroup = group;
  state.drawerContainer = targetContainer;

  el("detail-drawer-title").textContent = `${group.kind}: ${group.name}`;
  const syncEl = el("detail-drawer-sync");
  syncEl.textContent = group.in_sync ? "In sync" : "DRIFT — instances differ";
  syncEl.className = group.in_sync ? "sync-ok" : "sync-drift";

  renderDrawerChips(group, targetContainer);
  el("detail-drawer").hidden = false;

  await loadAssetDetail(group, targetContainer);
}

function renderDrawerChips(group, activeContainer) {
  const list = el("detail-drawer-chips");
  list.innerHTML = "";
  for (const inst of group.instances) {
    const li = document.createElement("li");
    li.className = "chip";

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "chip-select";
    if (inst.container === activeContainer) btn.classList.add("selected");
    const badge = document.createElement("span");
    badge.className = `badge badge-${inst.badge}`;
    badge.textContent = `${inst.label} · ${inst.badge}`;
    btn.appendChild(badge);
    btn.addEventListener("click", () => openDetailDrawer(group, inst.container));
    li.appendChild(btn);

    if (inst.badge === "untracked") {
      const adoptBtn = document.createElement("button");
      adoptBtn.type = "button";
      adoptBtn.className = "adopt-btn";
      adoptBtn.textContent = "Adopt";
      adoptBtn.addEventListener("click", () => adoptInstance(group, inst));
      li.appendChild(adoptBtn);
    }

    list.appendChild(li);
  }
}

async function loadAssetDetail(group, container) {
  const inst = group.instances.find((i) => i.container === container);
  const params = new URLSearchParams({ container, kind: group.kind, name: group.name });
  // Disambiguate same container/kind/name pairs that exist under different
  // frameworks (e.g. a shared kiro file tagged both kiro-ide and kiro-cli) —
  // without this, /api/asset can match >1 instance and 404.
  if (inst && inst.frameworks && inst.frameworks.length) {
    params.set("framework", inst.frameworks[0]);
  }
  const resp = await fetchJSON(`/api/asset?${params.toString()}`);
  if (!resp.ok) {
    showToast(
      `Failed to load asset detail: ${resp.body ? resp.body.error : "unknown error"}`,
      "error");
    state.drawerAsset = null;
    renderDrawerContent(null);
    renderDrawerHistory([]);
    renderDrawerExport({});
    return;
  }
  state.drawerAsset = resp.body;
  renderDrawerContent(resp.body);
  renderDrawerHistory(resp.body.history || []);
  renderDrawerExport(resp.body.export_preview || {});
}

function renderDrawerContent(asset) {
  const container = el("detail-drawer-content");
  container.innerHTML = "";
  if (!asset) {
    const p = document.createElement("p");
    p.className = "empty-state";
    p.textContent = "Unable to load content.";
    container.appendChild(p);
    return;
  }
  if (asset.is_dir) {
    const ul = document.createElement("ul");
    for (const f of asset.files) {
      const li = document.createElement("li");
      li.textContent = f;
      ul.appendChild(li);
    }
    container.appendChild(ul);
  } else if (asset.content !== null) {
    const pre = document.createElement("pre");
    pre.textContent = asset.content;
    container.appendChild(pre);
  } else {
    const p = document.createElement("p");
    p.className = "empty-state";
    p.textContent = "Binary or unreadable file — no preview available.";
    container.appendChild(p);
  }
}

function renderDrawerHistory(history) {
  const body = el("detail-drawer-history-body");
  const table = el("detail-drawer-history");
  const empty = el("detail-drawer-history-empty");
  body.innerHTML = "";
  if (history.length === 0) {
    table.hidden = true;
    empty.hidden = false;
    return;
  }
  table.hidden = false;
  empty.hidden = true;
  for (const row of history) {
    const tr = document.createElement("tr");
    const warningsText = (row.warnings || []).join(", ");
    const cells = [
      row.ts, row.action, row.source, row.destination,
      row.content_hash ? row.content_hash.slice(0, 8) : "",
      warningsText,
    ];
    cells.forEach((value, i) => {
      const td = document.createElement("td");
      td.textContent = value;
      // Same LOSSY-highlight pattern as the plan dialog and export preview.
      if (i === cells.length - 1 && warningsText.includes("LOSSY")) {
        td.classList.add("lossy");
      }
      tr.appendChild(td);
    });
    body.appendChild(tr);
  }
}

function renderDrawerExport(preview) {
  const container = el("detail-drawer-export");
  container.innerHTML = "";
  const frameworks = Object.keys(preview).sort();
  if (frameworks.length === 0) {
    const p = document.createElement("p");
    p.className = "empty-state";
    p.textContent = "No other frameworks to preview.";
    container.appendChild(p);
    return;
  }
  for (const fw of frameworks) {
    const entry = preview[fw];
    const block = document.createElement("div");
    block.className = "export-entry";

    const heading = document.createElement("h4");
    heading.textContent = `${fw} — ${entry.ok ? "ok" : "error"}`;
    heading.className = entry.ok ? "sync-ok" : "sync-drift";
    block.appendChild(heading);

    if (!entry.ok) {
      const p = document.createElement("p");
      p.textContent = entry.error || "Refused.";
      block.appendChild(p);
    } else {
      if (entry.files && entry.files.length) {
        const ul = document.createElement("ul");
        for (const f of entry.files) {
          const li = document.createElement("li");
          li.textContent = f;
          ul.appendChild(li);
        }
        block.appendChild(ul);
      }
      if (entry.notes && entry.notes.length) {
        const notesList = document.createElement("ul");
        notesList.className = "notes";
        for (const n of entry.notes) {
          const li = document.createElement("li");
          li.textContent = n;
          if (n.includes("LOSSY")) li.classList.add("lossy");
          notesList.appendChild(li);
        }
        block.appendChild(notesList);
      }
    }
    container.appendChild(block);
  }
}

async function adoptInstance(group, inst) {
  // Same framework-disambiguation as loadAssetDetail (see comment there) —
  // /api/adopt does its own container/kind/name lookup and can 404 the
  // same way without it.
  const body = {
    container: inst.container, kind: group.kind, name: group.name,
    framework: (inst.frameworks && inst.frameworks[0]) || null,
  };
  const resp = await fetchJSON("/api/adopt", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!resp.ok) {
    showToast(`Adopt failed: ${resp.body ? resp.body.error : "unknown error"}`, "error");
    return;
  }
  showToast("Adopted.", "ok");
  await loadInventoryStatus();
}

function closeDetailDrawer() {
  state.drawerGroup = null;
  state.drawerContainer = null;
  state.drawerAsset = null;
  el("detail-drawer").hidden = true;
}

/* ---------- tabs ---------- */

function switchTab(tab) {
  const isTransfer = tab === "transfer";
  el("tab-transfer").setAttribute("aria-selected", String(isTransfer));
  el("tab-inventory").setAttribute("aria-selected", String(!isTransfer));
  el("tab-transfer").classList.toggle("is-active", isTransfer);
  el("tab-inventory").classList.toggle("is-active", !isTransfer);
  el("panel-transfer").hidden = !isTransfer;
  el("panel-inventory").hidden = isTransfer;
  if (isTransfer) {
    closeDetailDrawer();
  } else {
    loadInventoryStatus();
  }
}

/* ---------- wiring ---------- */

function wireEvents() {
  el("tab-transfer").addEventListener("click", () => switchTab("transfer"));
  el("tab-inventory").addEventListener("click", () => switchTab("inventory"));

  el("pane-a-location").addEventListener("change", () => {
    state.selected = null;
    updateActionState();
    renderTree("a");
  });
  el("pane-b-location").addEventListener("change", () => renderTree("b"));

  el("notices-badge").addEventListener("click", () => el("notices-dialog").showModal());

  el("roots-open").addEventListener("click", openRootsDialog);
  el("inventory-roots-add").addEventListener("click", openRootsDialog);
  el("roots-close").addEventListener("click", () => el("roots-dialog").close());
  el("roots-add-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const path = el("roots-add-path").value.trim();
    if (path) addRoot(path);
  });

  el("action-copy").addEventListener("click", () => {
    const body = buildPlanBody("copy");
    if (body !== null) runPlan(body);
  });
  el("action-move").addEventListener("click", () => {
    const body = buildPlanBody("move");
    if (body !== null) runPlan(body);
  });
  el("action-translate").addEventListener("click", () => {
    const wrap = el("translate-target-wrap");
    const select = el("translate-target");
    if (wrap.hidden) {
      select.innerHTML = "";
      for (const fw of FRAMEWORKS) {
        const opt = document.createElement("option");
        opt.value = fw;
        opt.textContent = fw;
        select.appendChild(opt);
      }
      // A per-framework global destination already names the target — the
      // API refuses a mismatch, so preselect the matching framework.
      const destLoc = locationByKey(el("pane-b-location").value);
      if (destLoc && destLoc.framework) select.value = destLoc.framework;
      wrap.hidden = false;
      select.focus();
      return;
    }
    const body = buildPlanBody("translate", select.value);
    if (body !== null) runPlan(body);
  });

  el("plan-cancel").addEventListener("click", () => el("plan-dialog").close());
  el("plan-confirm").addEventListener("click", confirmPlan);

  el("stale-cancel").addEventListener("click", () => el("stale-dialog").close());
  el("stale-rebuild").addEventListener("click", rebuildStalePlan);

  el("inventory-kind-filter").addEventListener("change", renderInventoryTable);
  el("detail-drawer-close").addEventListener("click", closeDetailDrawer);
}

document.addEventListener("DOMContentLoaded", () => {
  wireEvents();
  loadAll();
});
