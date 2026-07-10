"""Web API (Plan 6 Tasks 2+3). DUMB by construction (CLAUDE.md invariant):
every handler below scans/reconciles/translates via assetdeck.core and
reshapes the result into JSON. No path, format, or framework decision is
made here — those all live in core. core imports nothing from this module.

Mutation endpoints are plan-then-execute: POST /api/plan NEVER writes; it
returns a token = sha256 over a canonical serialization of (op, source sel,
dest, target, preimages). POST /api/execute rebuilds the plan server-side
and refuses (409) on either a token mismatch (the rebuilt plan — including
its freshly re-read preimages — no longer matches what the client saw) or
a preimage race caught by core's own verify-before-replace at write time.
The web layer never trusts a client-supplied plan; it only trusts what it
rebuilds itself."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from assetdeck.core.hashing import hash_json_fragment
from assetdeck.core.ir import TranslationError, WriteSet
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.provenance import ProvenanceStore, container_key, instance_identity
from assetdeck.core.record import provenance_record_translation
from assetdeck.core.scanner import ScanResult, list_locations, scan
from assetdeck.core.settings import SettingsError, add_root, load_settings, remove_root
from assetdeck.core.status import AssetGroup, compute_status, reconcile
from assetdeck.core.surgery import SurgeryError
from assetdeck.core.transfer import (
    TransferError, TransferPlan, build_plan, execute_plan,
    translate_dest_warnings, writes_only_source_file)
from assetdeck.core.translate import from_ir, to_ir


class PlanRefused(ValueError):
    """A plan/execute request that core refused before any write — surfaced
    as 400, never a partial write."""


@dataclass
class _MutationBundle:
    """Everything a rebuilt plan needs to answer POST /api/plan and, given
    a matching token, to actually perform POST /api/execute."""
    op: str
    token: str
    payload: dict          # {"actions": [...]} (copy/move) or {"files": [...]} (translate)
    warnings: list[str]
    notes: list[str]
    source: AssetInstance
    dest_container: Container
    target: Framework | None
    transfer_plan: TransferPlan | None = None
    write_set: WriteSet | None = None


def _parse_container(value: str) -> tuple[Container, Framework | None]:
    """Accepts 'global' (the whole global scope), 'global:<framework>' (one
    framework's slice of it — the GUI's per-framework global entries; see
    core.scanner.location_key), or a repo path."""
    if value == "global":
        return Container.global_scope(), None
    if value.startswith("global:"):
        try:
            fw = Framework(value.removeprefix("global:"))
        except ValueError:
            raise PlanRefused(f"unknown global scope: {value!r}")
        return Container.global_scope(), fw
    return Container.repo(Path(value)), None


def _compute_token(op: str, source_sel: dict, source_content_hash: str,
                   dest_container: str, target_framework: str | None,
                   preimages: dict[str, str]) -> str:
    """sha256 over a canonical serialization of (op, source sel, source
    content hash, dest, target, preimages) — the plan/execute binding. The
    source's own content_hash is included so a source-file mutation between
    plan and execute (not just a dest-side preimage race) also invalidates
    the token — both re-read fresh on every rebuild. Never cached
    server-side; execute always rebuilds and compares."""
    return hash_json_fragment({
        "op": op,
        "source": source_sel,
        "source_content_hash": source_content_hash,
        "dest_container": dest_container,
        "target_framework": target_framework,
        "preimages": preimages,
    })


STATIC_DIR = Path(__file__).parent / "static"


def create_app(home: Path | None = None) -> FastAPI:
    app = FastAPI(title="assetdeck")
    # Server binds 127.0.0.1 only (spec §6), but a browser on the same
    # machine can still be pointed at a Host header naming something else
    # (DNS rebinding); reject any request whose Host doesn't match. Starlette
    # compares the header with any port stripped, so no wildcard/port suffix
    # is needed for "127.0.0.1"/"localhost" to match "127.0.0.1:PORT".
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.get("/")
    def get_index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    def _scan() -> ScanResult:
        settings = load_settings(home=home)
        return scan(settings.roots, home=home)

    @app.get("/api/state")
    def get_state() -> dict:
        settings = load_settings(home=home)
        result = _scan()
        return {
            "roots": [r.as_posix() for r in settings.roots],
            "locations": _serialize_locations(result, home),
        }

    @app.post("/api/roots")
    def post_roots(body: dict = Body(...)):
        """Add a scan root (folder). Settings mutation only — no asset ever
        moves — so like /api/adopt it is exempt from plan-then-execute.
        must_exist gives the GUI typo protection the CLI never had."""
        raw = body.get("path")
        if not raw or not isinstance(raw, str):
            return JSONResponse(status_code=400, content={"error": "path is required"})
        try:
            settings = add_root(Path(raw), home=home, must_exist=True)
        except SettingsError as e:
            return JSONResponse(status_code=400, content={"error": str(e)})
        return {"roots": [r.as_posix() for r in settings.roots]}

    @app.post("/api/roots/remove")
    def post_roots_remove(body: dict = Body(...)):
        """Remove a scan root. Accepts exactly the strings /api/state
        serves, including roots whose directory no longer exists."""
        raw = body.get("path")
        if not raw or not isinstance(raw, str):
            return JSONResponse(status_code=400, content={"error": "path is required"})
        try:
            settings = remove_root(Path(raw), home=home)
        except SettingsError as e:
            return JSONResponse(status_code=404, content={"error": str(e)})
        return {"roots": [r.as_posix() for r in settings.roots]}

    @app.get("/api/inventory")
    def get_inventory() -> dict:
        result = _scan()
        return {
            "instances": [_serialize_instance(i) for i in result.instances],
            "notices": result.notices,
        }

    @app.get("/api/status")
    def get_status() -> dict:
        result = _scan()
        store = ProvenanceStore(home=home)
        try:
            reconcile(result, store)
            groups = compute_status(result, store)
        finally:
            store.close()
        return {"groups": [_serialize_group(g) for g in groups]}

    @app.get("/api/asset")
    def get_asset(container: str = Query(...), kind: str = Query(...),
                 name: str = Query(...),
                 framework: str | None = Query(None)) -> dict:
        try:
            kind_enum = AssetKind(kind)
        except ValueError:
            raise HTTPException(400, f"unknown kind: {kind!r}")
        if framework is not None:
            try:
                Framework(framework)
            except ValueError:
                raise HTTPException(400, f"unknown framework: {framework!r}")

        instance = _find_instance(_scan(), container, kind_enum, name, framework)
        if instance is None:
            raise HTTPException(404, "unknown asset")

        store = ProvenanceStore(home=home)
        try:
            history = _serialize_history(store, instance)
        finally:
            store.close()

        content, is_dir, files = _read_content(instance)
        return {
            "content": content,
            "is_dir": is_dir,
            "files": files,
            "history": history,
            "export_preview": _export_preview(instance, home),
        }

    def _build_mutation(body: dict) -> _MutationBundle:
        """Build (or rebuild — this is called by both /api/plan and
        /api/execute) a copy/move/translate plan purely from the request
        body plus a fresh scan+preimage read. Raises PlanRefused (-> 400)
        on any core refusal; never writes."""
        op = body.get("op")
        if op not in ("copy", "move", "translate"):
            raise PlanRefused(f"unknown op: {op!r}")

        source_body = body.get("source") or {}
        container = source_body.get("container")
        kind = source_body.get("kind")
        name = source_body.get("name")
        framework = source_body.get("framework")
        if not container or not kind or not name:
            raise PlanRefused("source requires container, kind, name")
        try:
            kind_enum = AssetKind(kind)
        except ValueError:
            raise PlanRefused(f"unknown kind: {kind!r}")
        if framework is not None:
            try:
                framework = Framework(framework).value
            except ValueError:
                raise PlanRefused(f"unknown framework: {framework!r}")

        source = _find_instance(_scan(), container, kind_enum, name, framework)
        if source is None:
            raise PlanRefused("unknown source asset")
        source_sel = {"container": container, "kind": kind_enum.value,
                     "name": name, "framework": framework}

        dest_container_str = body.get("dest_container")
        if not dest_container_str:
            raise PlanRefused("dest_container is required")
        dest_container, dest_framework = _parse_container(dest_container_str)

        if op in ("copy", "move"):
            try:
                plan = build_plan(source, dest_container, move=(op == "move"),
                                  home=home, dest_framework=dest_framework)
            except (TransferError, OSError) as e:
                raise PlanRefused(str(e))
            preimages = {a.dest_path.as_posix(): (a.preimage or "")
                        for a in plan.actions}
            token = _compute_token(op, source_sel, source.content_hash,
                                   dest_container_str, None, preimages)
            payload = {"actions": [
                {"op": a.op, "src_path": a.src_path.as_posix(),
                 "dest_path": a.dest_path.as_posix(), "is_dir": a.is_dir}
                for a in plan.actions]}
            return _MutationBundle(
                op=op, token=token, payload=payload, warnings=list(plan.warnings),
                notes=[], source=source, dest_container=dest_container,
                target=None, transfer_plan=plan)

        target_str = body.get("target_framework")
        if not target_str:
            raise PlanRefused("target_framework is required for translate")
        try:
            target = Framework(target_str)
        except ValueError:
            raise PlanRefused(f"unknown target_framework: {target_str!r}")
        if dest_framework is not None and target is not dest_framework:
            raise PlanRefused(
                f"destination is the {dest_framework.value} scope but "
                f"target_framework is {target.value}")
        try:
            ws = from_ir(to_ir(source, home=home), target, dest_container, home=home)
        except (TranslationError, SurgeryError, OSError) as e:
            raise PlanRefused(str(e))
        if writes_only_source_file(ws, source):
            raise PlanRefused("source and destination are the same file")

        dest_paths = sorted(ws.files, key=lambda p: p.as_posix())
        warnings = translate_dest_warnings(ws, dest_paths, dest_container, target, home)
        preimages = {p.as_posix(): h for p, h in ws.preimages.items()}
        token = _compute_token("translate", source_sel, source.content_hash,
                               dest_container_str, target.value, preimages)
        payload = {"files": [p.as_posix() for p in dest_paths]}
        return _MutationBundle(
            op="translate", token=token, payload=payload, warnings=warnings,
            notes=ws.report.lines(), source=source, dest_container=dest_container,
            target=target, write_set=ws)

    @app.post("/api/plan")
    def post_plan(body: dict = Body(...)):
        try:
            bundle = _build_mutation(body)
        except PlanRefused as e:
            return JSONResponse(status_code=400, content={"error": str(e)})
        return {"token": bundle.token, **bundle.payload,
               "warnings": bundle.warnings, "notes": bundle.notes, "error": None}

    @app.post("/api/execute")
    def post_execute(body: dict = Body(...)):
        try:
            bundle = _build_mutation(body)
        except PlanRefused as e:
            return JSONResponse(status_code=400, content={"error": str(e)})
        if not body.get("confirm"):
            return JSONResponse(
                status_code=400, content={"error": "confirm must be true"})
        if body.get("token") != bundle.token:
            return JSONResponse(
                status_code=409, content={"error": "plan is stale — rebuild"})

        store = ProvenanceStore(home=home)
        try:
            if bundle.op in ("copy", "move"):
                result = execute_plan(bundle.transfer_plan, store=store, home=home)
                if not result.ok:
                    # Only a staleness refusal ("rebuild the plan") is a
                    # client-actionable 409; any other failure (disk full,
                    # ROLLBACK INCOMPLETE, ...) is a real server-side error —
                    # surfaced as 500 with the actual message, never disguised
                    # as "stale" (see ExecutionResult.stale).
                    status = 409 if result.stale else 500
                    return JSONResponse(
                        status_code=status, content={"error": result.error})
                return {"ok": True, "performed": result.performed}

            result = provenance_record_translation(
                bundle.write_set, bundle.source, bundle.dest_container,
                bundle.target, bundle.warnings, store, home=home)
            if not result.ok:
                status = 409 if result.stale else 500
                return JSONResponse(status_code=status, content={"error": result.error})
            performed = list(result.performed)
            if result.discovery_warning:
                performed.append(f"warning: {result.discovery_warning}")
            return {"ok": True, "performed": performed}
        finally:
            store.close()

    @app.post("/api/adopt")
    def post_adopt(body: dict = Body(...)):
        """Records provenance for an already-on-disk asset without writing,
        moving, or translating anything — so unlike /api/plan+/api/execute
        it is exempt from the plan-then-execute/confirm dance: there is no
        disk mutation for a stale plan to race against, only a provenance
        row pointing at content that already exists."""
        container = body.get("container")
        kind = body.get("kind")
        name = body.get("name")
        framework = body.get("framework")
        if not container or not kind or not name:
            return JSONResponse(
                status_code=400, content={"error": "container, kind, name required"})
        try:
            kind_enum = AssetKind(kind)
        except ValueError:
            return JSONResponse(
                status_code=400, content={"error": f"unknown kind: {kind!r}"})

        instance = _find_instance(_scan(), container, kind_enum, name, framework)
        if instance is None:
            return JSONResponse(status_code=404, content={"error": "unknown asset"})

        store = ProvenanceStore(home=home)
        try:
            identity = instance_identity(instance)
            store.record_deployment(identity, instance.content_hash)
            store.record_operation("adopt", "manual", identity,
                                   instance.content_hash, [])
        finally:
            store.close()
        return {"ok": True}

    return app


def _find_instance(result: ScanResult, container: str, kind: AssetKind,
                   name: str, framework: str | None) -> AssetInstance | None:
    matches = [i for i in result.instances
              if i.kind is kind and i.name == name
              and container_key(i.container) == container]
    if framework is not None:
        matches = [i for i in matches
                  if framework in {f.value for f in i.frameworks}]
    if len(matches) != 1:
        return None
    return matches[0]


def _serialize_instance(inst: AssetInstance) -> dict:
    return {
        "container": container_key(inst.container),
        "label": inst.container.label,
        "frameworks": sorted(f.value for f in inst.frameworks),
        "kind": inst.kind.value,
        "name": inst.name,
        "subpath": inst.subpath,
        "hash": inst.content_hash,
        "path": inst.path.as_posix(),
    }


def _serialize_locations(result: ScanResult, home: Path | None) -> list[dict]:
    return [
        {
            "container": loc.key,
            "scan_container": container_key(loc.container),
            "framework": loc.framework.value if loc.framework else None,
            "label": loc.label,
            "path": loc.path,
            "frameworks": list(loc.frameworks),
        }
        for loc in list_locations(result, home=home)
    ]


def _serialize_group(group: AssetGroup) -> dict:
    return {
        "kind": group.kind.value,
        "name": group.name,
        "in_sync": group.in_sync,
        "instances": [
            {
                "container": container_key(s.instance.container),
                "label": s.instance.container.label,
                "badge": s.badge.value,
                "deployed_at": s.deployed_at,
                "hash": s.instance.content_hash,
                "frameworks": sorted(f.value for f in s.instance.frameworks),
            }
            for s in group.statuses
        ],
    }


def _serialize_history(store: ProvenanceStore, instance: AssetInstance) -> list[dict]:
    identity = instance_identity(instance)
    rows = []
    for op in store.operations(limit=10_000):
        if op.source == identity or op.destination == identity:
            rows.append({
                "ts": op.ts,
                "action": op.action,
                "source": op.source,
                "destination": op.destination,
                "content_hash": op.content_hash,
                "warnings": json.loads(op.warnings),
            })
    return rows


def _read_content(instance: AssetInstance) -> tuple[str | None, bool, list[str]]:
    path = instance.path
    if path.is_dir():
        files = sorted(
            f.relative_to(path).as_posix() for f in path.rglob("*") if f.is_file())
        return None, True, files
    try:
        content = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        content = None
    return content, False, []


def _export_preview(instance: AssetInstance, home: Path | None) -> dict:
    """For every framework the asset is NOT already tagged with, run
    to_ir/from_ir into the asset's own container as a throwaway destination
    — never call execute_writes, so nothing ever reaches disk."""
    try:
        ir = to_ir(instance, home=home)
        ir_error: str | None = None
    except (TranslationError, SurgeryError, OSError) as e:
        ir = None
        ir_error = str(e)

    preview: dict[str, dict] = {}
    for fw in Framework:
        if fw in instance.frameworks:
            continue
        if ir is None:
            preview[fw.value] = {
                "ok": False, "files": [], "notes": [], "error": ir_error}
            continue
        try:
            ws = from_ir(ir, fw, instance.container, home=home)
            preview[fw.value] = {
                "ok": True,
                "files": sorted(p.as_posix() for p in ws.files),
                "notes": ws.report.lines(),
                "error": None,
            }
        except (TranslationError, SurgeryError, OSError) as e:
            preview[fw.value] = {
                "ok": False, "files": [], "notes": [], "error": str(e)}
    return preview
