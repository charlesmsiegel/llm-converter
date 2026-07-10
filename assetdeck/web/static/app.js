"use strict";

/* assetdeck transfer-view frontend (Plan 6 Task 4). Vanilla JS, no build
 * step, no external assets. Talks only to the JSON endpoints in
 * assetdeck/web/api.py — see that file's docstring for the plan-then-execute
 * contract this UI implements. */

const FRAMEWORKS = ["claude", "kiro-ide", "kiro-cli", "codex"];

const state = {
  locations: [],       // /api/state locations
  instances: [],        // /api/inventory instances
  notices: [],
  selected: null,        // the source AssetInstance-shaped object chosen in pane A
  lastPlanBody: null,    // body used for the most recent /api/plan call
  lastPlan: null,        // response of the most recent /api/plan call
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
  const [stateResp, invResp] = await Promise.all([
    fetchJSON("/api/state"),
    fetchJSON("/api/inventory"),
  ]);
  state.locations = stateResp.body.locations;
  state.instances = invResp.body.instances;
  state.notices = invResp.body.notices;

  populateLocationSelect(el("pane-a-location"));
  populateLocationSelect(el("pane-b-location"));
  // Only default pane B to a distinct location on first load — on later
  // refreshes (e.g. after a successful execute) keep whatever the user
  // already had selected, which populateLocationSelect just restored.
  if (!bootstrapped && el("pane-b-location").options.length > 1) {
    el("pane-b-location").selectedIndex = 1;
  }
  bootstrapped = true;

  renderNotices();
  renderTree("a");
  renderTree("b");
  updateActionState();
}

function populateLocationSelect(selectEl) {
  const previous = selectEl.value;
  selectEl.innerHTML = "";
  for (const loc of state.locations) {
    const opt = document.createElement("option");
    opt.value = loc.container;
    opt.textContent = loc.label;
    selectEl.appendChild(opt);
  }
  if (previous && [...selectEl.options].some((o) => o.value === previous)) {
    selectEl.value = previous;
  }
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
  const container = el(`pane-${pane}-location`).value;
  const treeEl = el(`pane-${pane}-tree`);
  treeEl.innerHTML = "";

  const items = state.instances.filter((i) => i.container === container);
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

  const nameSpan = document.createElement("span");
  nameSpan.className = "asset-name";
  nameSpan.textContent = item.name;
  btn.appendChild(nameSpan);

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

/* ---------- tabs ---------- */

function switchTab(tab) {
  const isTransfer = tab === "transfer";
  el("tab-transfer").setAttribute("aria-selected", String(isTransfer));
  el("tab-inventory").setAttribute("aria-selected", String(!isTransfer));
  el("tab-transfer").classList.toggle("is-active", isTransfer);
  el("tab-inventory").classList.toggle("is-active", !isTransfer);
  el("panel-transfer").hidden = !isTransfer;
  el("panel-inventory").hidden = isTransfer;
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
}

document.addEventListener("DOMContentLoaded", () => {
  wireEvents();
  loadAll();
});
