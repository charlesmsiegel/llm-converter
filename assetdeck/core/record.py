"""Shared post-write discovery + provenance recording for IR translations
(spec §4/§5, Plan 6 Task 3). `_cmd_translate` in cli.py and the mutation web
API both need to: write a WriteSet, re-scan to find what was actually
written, and record that under the identity `status`/`ls` will later
recompute — so that sequence lives here ONCE instead of being duplicated
(or, worse, reimplemented) in assetdeck/web."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from assetdeck.core.ir import WriteSet
from assetdeck.core.model import AssetInstance, Container, Framework
from assetdeck.core.provenance import ProvenanceStore, instance_identity
from assetdeck.core.scanner import ADAPTERS
from assetdeck.core.transfer import execute_writes


@dataclass
class TranslationResult:
    ok: bool
    error: str | None = None
    performed: list[str] = field(default_factory=list)
    dest_instance: AssetInstance | None = None
    # Set when the write succeeded but the destination instance could not be
    # re-found on disk — provenance is intentionally NOT recorded in that case.
    discovery_warning: str | None = None
    # Mirrors ExecutionResult.stale: True only for a preimage-verification
    # (staleness) refusal, so callers can map that — and only that — to 409.
    stale: bool = False


def discover_dest_instance(ws: WriteSet, dest_container: Container,
                           target: Framework, home: Path | None) -> AssetInstance | None:
    """Re-scan the destination container to find the instance a writer just
    wrote (identified by the kind/name it stamped on the WriteSet), so
    provenance is recorded under the SAME identity `status`/`ls` will later
    compute — never a caller-side guess at kind, name, or hash scheme."""
    for adapter_cls in ADAPTERS:
        adapter = adapter_cls(home=home)
        discovered = adapter.discover(dest_container)
        for inst in discovered.instances:
            if (inst.kind == ws.dest_kind and inst.name == ws.dest_name
                    and target in inst.frameworks):
                return inst
    return None


def provenance_record_translation(ws: WriteSet, source: AssetInstance,
                                  dest_container: Container, target: Framework,
                                  warnings: list[str], store: ProvenanceStore,
                                  home: Path | None = None) -> TranslationResult:
    """Write ws.files (verify-before-replace via ws.preimages), then run the
    same post-write discovery + provenance recording the CLI has always
    done, so cli.py and assetdeck/web/api.py share one code path. `store`
    is used for recording only when the write succeeds AND the destination
    instance is found — never opened/closed here, callers own its lifetime."""
    result = execute_writes(ws.files, store=None, preimages=ws.preimages)
    if not result.ok:
        return TranslationResult(ok=False, error=result.error, stale=result.stale)

    dest_inst = discover_dest_instance(ws, dest_container, target, home)
    if dest_inst is None:
        return TranslationResult(
            ok=True, performed=result.performed,
            discovery_warning="could not locate written destination asset — "
                              "provenance not recorded")

    store.record_operation(
        "translate", instance_identity(source), instance_identity(dest_inst),
        dest_inst.content_hash, warnings)
    store.record_deployment(instance_identity(dest_inst), dest_inst.content_hash)
    return TranslationResult(
        ok=True, performed=result.performed, dest_instance=dest_inst)
