# assetdeck Plan 6/6: Web GUI

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `assetdeck serve` opens a localhost browser GUI: two-pane transfer view (copy/move/translate with plan-confirm dialogs), inventory/drift matrix, asset detail drawer, scan-notices panel — a thin web shell over the existing core.

**Architecture:** `assetdeck/web/api.py` (FastAPI; serialization only — every decision stays in core), `assetdeck/web/static/` (index.html + app.js + style.css, no build step, vanilla JS), `assetdeck serve` CLI verb (uvicorn, 127.0.0.1 only, opens browser). Task 1 first lands the safety hardening the Plan-5 review made a blocker: verify-before-replace in `execute_writes` (the GUI's plan→confirm latency widens the stale-read window) plus atomic `save_settings`.

**Tech Stack:** fastapi + uvicorn (new runtime deps, pure-Python), httpx (dev dep, TestClient). Frontend: hand-written HTML/JS/CSS.

## Global Constraints

- Web layer is DUMB: api.py may import core and serialize; zero business logic, zero framework knowledge (CLAUDE.md invariant: core imports nothing from web).
- Server binds 127.0.0.1 only; port from settings (default 8437); `--port` overrides; `--no-browser` for tests/scripts.
- Every mutation endpoint is plan-then-execute over two calls: `POST /api/plan` (never writes) → `POST /api/execute` with the plan's echoed `token` + `confirm: true`. Execute recomputes the plan server-side and verifies preimages — the token is a hash binding, not trust in the client.
- **Verify-before-replace (Task 1, binding):** `WriteSet` gains `preimages: dict[Path, str]` (hash of file bytes read at plan time; absent-file sentinel `""`). `execute_writes` re-hashes each dest before replacing; mismatch → refuse whole plan with a clear error (no partial writes). `build_plan`/transfer copies get the same treatment via a `preimage` on overwrite actions.
- ProvenanceStore opened per-request in api handlers, closed after (sidesteps sqlite check_same_thread).
- GUI is a functional skeleton; visual design pass explicitly deferred (user decision). Keep the DOM semantic and the CSS minimal-but-tidy.
- API tests via fastapi TestClient against tmp fixture trees (no real dirs); frontend correctness verified through API contract tests + a scratch `serve` smoke. No browser-automation suite in this plan.
- Scan notices must be visible in the GUI (Plan 3/5 carry-forward).

## Tasks

### Task 1: Safety hardening (verify-before-replace, atomic settings)

**Files:** Modify `assetdeck/core/ir.py` (WriteSet.preimages), `assetdeck/core/transfer.py` (execute_writes verification; PlanAction gains `preimage: str | None`; build_plan records overwrite preimages; execute_plan verifies), `assetdeck/core/translate/*.py` writers already read dest bytes for surgery — record preimages there (mcp/hooks: hash of the config-file bytes read; file-shaped writers: hash of existing dest file/dir if present, `""` when absent — use `hashing.hash_file`/`hash_dir`), `assetdeck/core/settings.py` (save via temp file + `os.replace`).

**Binding behavior:** verification failure message names the file and says "changed on disk since the plan was built — rebuild the plan"; NOTHING is written or backed up when any preimage mismatches (check all before first write). Absent-expected file that now exists (or vice versa) is a mismatch.

**Tests (~6):** execute_writes refuses when dest config changed between plan and execute (no partial writes — assert other dest untouched); refuses when an expected-absent file appeared; happy path unchanged; execute_plan overwrite refuses on drifted dest dir; save_settings atomic (monkeypatch os.replace to fail → original file intact); one CLI-level test (translate --yes against a file mutated after plan build inside the same process — simulate by building plan, mutating, executing via internal API rather than CLI if the CLI path rebuilds plans anyway — if the CLI builds+executes atomically in one command the window is trivial; test at the transfer-function level instead and note it).

Suite after: ~227. Commit: `feat: verify-before-replace and atomic settings writes`.

### Task 2: API read endpoints

**Files:** Create `assetdeck/web/__init__.py`, `assetdeck/web/api.py`; modify `pyproject.toml` (fastapi, uvicorn runtime; httpx dev); Test `tests/test_api_read.py`.

**Binding API (all JSON):**
- `create_app(home: Path | None = None) -> FastAPI` — home override for tests.
- `GET /api/state` → `{"roots": [...], "locations": [{"container": "global"|<posix path>, "label": str, "frameworks": [...]}]}` (locations derived from a fresh scan: global always; every repo container discovered, frameworks = union of tags seen there).
- `GET /api/inventory` → `{"instances": [{"container", "label", "frameworks", "kind", "name", "hash", "path"}], "notices": [...]}` — fresh scan each call.
- `GET /api/status` → `{"groups": [{"kind", "name", "in_sync", "instances": [{"container", "label", "badge", "deployed_at", "hash"}]}]}` — runs reconcile first (per-request store).
- `GET /api/asset?container=&framework=&kind=&name=` → `{"content": str|null, "is_dir": bool, "files": [...] (dir listing for skills), "history": [operations rows touching this identity], "export_preview": {fw: {"ok": bool, "files": [...paths], "notes": [...], "error": str|null} for each OTHER framework}}` — preview runs to_ir/from_ir into a THROWAWAY dest (the asset's own container) without writing.
- Serialization helpers only; core does the work. 404 on unknown asset; 400 on bad enums.

**Tests (~6):** state/inventory/status shapes against a polyglot fixture tree; asset detail for a skill (content + export_preview has kiro/codex entries); 404; notices surfaced.

Suite after: ~233. Commit: `feat: read-side web api`.

### Task 3: API mutation endpoints

**Files:** Modify `assetdeck/web/api.py`; Test `tests/test_api_write.py`.

**Binding API:**
- `POST /api/plan` body `{"op": "copy"|"move"|"translate", "source": {"container", "framework", "kind", "name"}, "dest_container": str, "target_framework": str|null}` → `{"token": str, "actions"|"files": [...], "warnings": [...], "notes": [...], "error": null}` or `{"error": str}` (400) on refusals. Token = sha256 over a canonical serialization of (op, source sel, dest, target, preimages) — server does NOT cache plans; execute rebuilds and compares tokens.
- `POST /api/execute` body = plan body + `{"token": str, "confirm": true}` → rebuild plan server-side; token mismatch → 409 "plan is stale — rebuild"; preimage verification failure → 409; success → `{"ok": true, "performed": [...]}` + provenance recorded (post-write discovery, as the CLI does — factor the CLI's post-write discovery block into a core helper `provenance_record_translation(...)` in transfer.py or a new `assetdeck/core/record.py` so cli.py and api.py share it, no logic in web).
- `POST /api/adopt` body source sel → records deployment.
- Never a write without `confirm: true` + matching token.

**Tests (~7):** plan for copy returns warnings; execute with matching token writes + provenance visible via /api/status; token mismatch 409 without writes; execute after on-disk mutation → 409 (verify-before-replace through the API); translate flow end-to-end incl. report notes; adopt; refusal (kiro-ide command) surfaces as 400 with LOSSY tag in message.

Suite after: ~240. Commit: `feat: mutation web api with token-bound confirm`.

### Task 4: Frontend — transfer view

**Files:** Create `assetdeck/web/static/index.html`, `app.js`, `style.css`; Test: extend `tests/test_api_read.py` with a static-serving test (GET / returns HTML; GET /static/app.js 200).

**Binding UX (functional skeleton):**
- Header: app name + tab switcher (Transfer | Inventory) + scan-notices badge (count; click → panel listing notices).
- Transfer tab: two panes side by side; each pane has a location `<select>` (populated from /api/state) and an asset tree (fetch /api/inventory, filter by container, group by kind with `<details>` sections; each asset row shows name + framework badges + hash8).
- Selecting an asset in pane A enables action buttons: "Copy →", "Move →", "Translate →" (translate opens a target-framework `<select>` populated with the four frameworks). Actions target pane B's location.
- Any action → `POST /api/plan` → modal dialog rendering: action/file list, warnings (highlighted), notes (LOSSY tags visually marked), Cancel / Confirm buttons. Confirm → `POST /api/execute` → toast with result; refresh both panes.
- 409 → dialog explaining staleness with a Rebuild button.
- Vanilla JS (fetch, template literals), no external assets (CSP-friendly), keyboard-usable (buttons, not divs).
- api.py serves `/` → index.html and `/static/*` via StaticFiles.

Commit: `feat: transfer view frontend`.

### Task 5: Frontend — inventory/status + detail drawer

**Files:** Modify static files; extend tests only if API gaps found.

**Binding UX:**
- Inventory tab: table from /api/status — rows = (kind, name) groups; columns: kind, name, sync state (in-sync / DRIFT highlighted), instance chips (label + badge color: unchanged=green, edited=amber, untracked=gray). Kind filter `<select>`. Click a row → detail drawer.
- Detail drawer (aside panel): asset content (`<pre>` for text; file list for skills), provenance history table, export preview per framework (ok/error + notes), Adopt button for untracked instances (calls /api/adopt, refreshes).
- Empty states for no-drift and no-roots ("add roots via `assetdeck roots --add` or settings").

Commit: `feat: inventory and detail frontend`.

### Task 6: `assetdeck serve` + smoke

**Files:** Modify `assetdeck/cli.py`; Test `tests/test_cli_serve.py` (arg parsing + app factory wiring only — do NOT bind ports in tests; test that `serve --help` works and that `create_app(home)` is what serve would launch, e.g. via a `_build_server_config(args)` helper returning (app, host, port, open_browser)).

**Binding:** `assetdeck serve [--port N] [--no-browser]` → uvicorn.run(create_app(args.home), host="127.0.0.1", port=settings.port or override); browser opened via `webbrowser.open` after a short delay thread unless --no-browser.
**Scratch smoke:** run `assetdeck serve --no-browser --port <ephemeral>` with --home pointed at a scratch fixture in the background, curl /api/state + /api/status + /, kill it; record output. ALSO one real-machine READ-ONLY smoke: serve against the real home briefly, GET /api/inventory, confirm ~156+ assets and zero errors, kill. NEVER execute mutations against real dirs.

Suite after: ~244. Commit: `feat: assetdeck serve`.

## Plan 6 exit criteria

- Full suite green (~244).
- `assetdeck serve` on the real machine shows the full inventory in a browser; transfer and translate flows work end-to-end against scratch fixtures with plan-confirm dialogs, warnings, and LOSSY notes visible.
- No mutation without token-bound confirm; stale plans refused (409) both at token and preimage level.
- Web layer contains zero framework knowledge and zero business logic.
- README updated: Status section flips from "design phase" to working CLI + GUI usage (`pipx install -e .`, `assetdeck serve`); spec §6 marked implemented-as-skeleton with visual pass deferred.

## Plan errata & follow-ups (from execution)

- Fixed during execution: post-execute action-state reset + null guards; drawer
  closes on tab switch + keyboard rows; empty repos appear as destinations
  (found via live browser drive); trusted-host guard (DNS rebinding); tokens
  bind source content hash; honest 409-vs-500 error mapping; graceful OSError
  in previews; framework threading for drawer/adopt; LOSSY history highlight.
- **Backlog (GUI v2 / visual pass):** server-rendered diffs for cell pairs and
  overwrite confirms (needs a core diff helper); config before/after snippets
  in confirm dialogs; drag-and-drop between panes; /api/meta for
  framework/kind lists (removes hardcoded JS arrays); favicon; CRLF-only dest
  edits pass preimage checks (hash normalization — comment-level
  acknowledgment).
- **Post-v1 fixes:** tab switching never actually hid the Transfer panel —
  `.transfer-view`'s `display: grid` (author origin) beats the UA stylesheet's
  `[hidden] { display: none }`, so both tabs rendered the transfer panes;
  style.css now re-asserts `[hidden] { display: none !important }`. Backlog
  item "settings surface for roots in the GUI" shipped: header **Folders**
  dialog backed by `POST /api/roots` / `POST /api/roots/remove`, with the
  add/remove logic in core (`settings.add_root`/`remove_root`, shared with
  the CLI); web adds are validated as existing directories, removes match
  the exact strings `/api/state` serves.
- **Post-v1 fix (user feedback):** transfer-page locations were opaque —
  "global" mixed all four frameworks and repos showed only a folder name.
  Locations now realize spec §4's `Location = (container, framework)`: core
  `scanner.list_locations()` emits one global entry per framework (path from
  the new `Adapter.global_roots()`) plus repos with their full on-disk paths;
  `/api/state` serves `{container, scan_container, framework, label, path,
  frameworks}` and `/api/plan` accepts `global:<framework>` destinations
  (`build_plan` refuses framework-mismatched copy/move with a "use translate"
  hint; the GUI preselects a slice's framework as the translate target).
  Provenance keys are unchanged — the split is selection-level only. Follow-up:
  the CLI's `cp --to`/`translate --to` still accept only the undivided
  `global`; teach them `global:<framework>` for parity.
