"""Plan-then-execute transfer of file-shaped assets (spec §3). Building a
plan never touches disk beyond existence checks; execution lives separately."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from assetdeck.core.model import AssetInstance, Container
from assetdeck.core.provenance import (
    container_key, frameworks_key, identity_for)
from assetdeck.core.scanner import ADAPTERS


class TransferError(ValueError):
    pass


@dataclass(frozen=True)
class PlanAction:
    op: str  # "create" | "overwrite"
    src_path: Path
    dest_path: Path
    is_dir: bool


@dataclass
class TransferPlan:
    source: AssetInstance
    dest_container: Container
    move: bool
    actions: list[PlanAction] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    dest_identity: str = ""


def _pick_adapter(source: AssetInstance, home: Path | None):
    for adapter_cls in ADAPTERS:
        adapter = adapter_cls(home=home)
        if adapter.emits != source.frameworks:
            continue
        return adapter
    return None


def build_plan(source: AssetInstance, dest_container: Container,
               move: bool = False, home: Path | None = None) -> TransferPlan:
    adapter = _pick_adapter(source, home)
    if adapter is None:
        raise TransferError(
            f"no adapter emits {frameworks_key(source.frameworks)}: "
            "cross-framework transfer arrives with Plan 4 (IR translators)")
    dest = adapter.dest_path(source.kind, source.name, dest_container)
    if dest is None:
        raise TransferError(
            f"{source.kind.value} '{source.name}' is not file-shaped for "
            f"{frameworks_key(source.frameworks)}; config-embedded assets "
            "arrive with Plan 4")
    if dest.resolve() == source.path.resolve():
        raise TransferError("source and destination are the same file")

    plan = TransferPlan(source=source, dest_container=dest_container, move=move)
    exists = dest.exists()
    plan.actions.append(PlanAction(
        op="overwrite" if exists else "create",
        src_path=source.path, dest_path=dest, is_dir=source.path.is_dir()))
    if exists:
        plan.warnings.append(f"{dest}: destination exists and will be overwritten")
    if dest_container.is_global or not (dest_container.repo_path / ".git").exists():
        plan.warnings.append("destination is not under version control — "
                             "no undo beyond assetdeck's own rollback")
    plan.dest_identity = identity_for(
        container_key(dest_container), frameworks_key(source.frameworks),
        source.kind.value, source.name)
    return plan
