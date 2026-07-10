"""Read-side web API (Plan 6 Task 2). DUMB by construction (CLAUDE.md
invariant): every handler below scans/reconciles/translates via
assetdeck.core and reshapes the result into JSON. No path, format, or
framework decision is made here — those all live in core. core imports
nothing from this module."""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query

from assetdeck.core.ir import TranslationError
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.provenance import ProvenanceStore, container_key, instance_identity
from assetdeck.core.scanner import ScanResult, scan
from assetdeck.core.settings import load_settings
from assetdeck.core.status import AssetGroup, compute_status, reconcile
from assetdeck.core.surgery import SurgeryError
from assetdeck.core.translate import from_ir, to_ir


def create_app(home: Path | None = None) -> FastAPI:
    app = FastAPI(title="assetdeck")

    def _scan() -> ScanResult:
        settings = load_settings(home=home)
        return scan(settings.roots, home=home)

    @app.get("/api/state")
    def get_state() -> dict:
        settings = load_settings(home=home)
        result = _scan()
        return {
            "roots": [r.as_posix() for r in settings.roots],
            "locations": _serialize_locations(result),
        }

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
        "hash": inst.content_hash,
        "path": inst.path.as_posix(),
    }


def _serialize_locations(result: ScanResult) -> list[dict]:
    global_container = Container.global_scope()
    global_key = container_key(global_container)
    order: dict[str, Container] = {global_key: global_container}
    frameworks: dict[str, set[str]] = {global_key: set()}
    for inst in result.instances:
        key = container_key(inst.container)
        if key not in order:
            order[key] = inst.container
            frameworks[key] = set()
        frameworks[key].update(f.value for f in inst.frameworks)
    return [
        {"container": key, "label": order[key].label,
         "frameworks": sorted(frameworks[key])}
        for key in order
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
    except (TranslationError, SurgeryError) as e:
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
        except (TranslationError, SurgeryError) as e:
            preview[fw.value] = {
                "ok": False, "files": [], "notes": [], "error": str(e)}
    return preview
