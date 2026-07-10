"""Plan-then-execute transfer of file-shaped assets (spec §3). Building a
plan never touches disk beyond existence checks; execution lives separately."""
from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from assetdeck.core.hashing import hash_bytes, hash_dir, hash_file
from assetdeck.core.ir import WriteSet
from assetdeck.core.model import AssetInstance, Container, Framework
from assetdeck.core.provenance import (
    ProvenanceStore, container_key, frameworks_key, identity_for, instance_identity)
from assetdeck.core.scanner import ADAPTERS


class TransferError(ValueError):
    pass


@dataclass(frozen=True)
class PlanAction:
    op: str  # "create" | "overwrite"
    src_path: Path
    dest_path: Path
    is_dir: bool
    # Hash of dest_path's content as read at plan-build time; "" is the
    # expected-absent sentinel. None means "not recorded — skip
    # verify-before-replace for this action" (e.g. hand-built in tests).
    preimage: str | None = None


@dataclass
class TransferPlan:
    source: AssetInstance
    dest_container: Container
    move: bool
    actions: list[PlanAction] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    dest_identity: str = ""


def _candidate_adapters(source: AssetInstance, home: Path | None,
                        dest_framework: Framework | None) -> list:
    """Adapters that can own this instance's files, best match first: an
    exact emits match (the kiro_shared case), then adapters emitting a
    proper subset of the tags — needed for multi-framework instances no
    single adapter emits in full, like repo AGENTS.md (codex+kiro-cli),
    where CodexAdapter owns the file. A dest_framework pin narrows the
    field to adapters that emit it, so a copy into one framework's global
    slice can never land in another framework's paths."""
    exact, subset = [], []
    for adapter_cls in ADAPTERS:
        adapter = adapter_cls(home=home)
        if dest_framework is not None and dest_framework not in adapter.emits:
            continue
        if adapter.emits == source.frameworks:
            exact.append(adapter)
        elif adapter.emits and adapter.emits < source.frameworks:
            subset.append(adapter)
    return exact + subset


def dest_container_warnings(dest_container: Container) -> list[str]:
    """The generic "no undo beyond assetdeck's rollback" warning shared by
    every verb that writes into a container without git coverage — global
    scope, or a repo missing `.git`."""
    if dest_container.is_global or not (dest_container.repo_path / ".git").exists():
        return ["destination is not under version control — "
                "no undo beyond assetdeck's own rollback"]
    return []


def build_plan(source: AssetInstance, dest_container: Container,
               move: bool = False, home: Path | None = None,
               dest_framework: Framework | None = None) -> TransferPlan:
    """dest_framework, when given, pins the destination to one framework's
    slice of a container (the GUI's per-framework global entries). Copy/move
    never converts between frameworks, so a source not tagged with that
    framework is refused up front instead of silently landing in the
    source framework's paths."""
    if dest_framework is not None and dest_framework not in source.frameworks:
        raise TransferError(
            f"asset belongs to {frameworks_key(source.frameworks)} but the "
            f"destination is the {dest_framework.value} scope — copy/move "
            "never converts between frameworks; use translate")
    candidates = _candidate_adapters(source, home, dest_framework)
    if not candidates:
        raise TransferError(
            f"no adapter emits {frameworks_key(source.frameworks)}: "
            "cross-framework transfer arrives with Plan 4 (IR translators)")
    adapter, dest = candidates[0], None
    for candidate in candidates:
        dest = candidate.dest_path(source.kind, source.name, dest_container)
        if dest is not None:
            adapter = candidate
            break
    if dest is None:
        raise TransferError(
            f"{source.kind.value} '{source.name}' is not file-shaped for "
            f"{frameworks_key(source.frameworks)}; config-embedded assets "
            "arrive with Plan 4")
    src_resolved = source.path.resolve()
    dest_resolved = dest.resolve()
    if dest_resolved == src_resolved:
        raise TransferError("source and destination are the same file")
    if dest_resolved.is_relative_to(src_resolved) or src_resolved.is_relative_to(dest_resolved):
        raise TransferError("source and destination overlap — refusing")

    plan = TransferPlan(source=source, dest_container=dest_container, move=move)
    exists = dest.exists()
    preimage = ""
    if exists:
        preimage = hash_dir(dest) if dest.is_dir() else hash_file(dest)
    plan.actions.append(PlanAction(
        op="overwrite" if exists else "create",
        src_path=source.path, dest_path=dest, is_dir=source.path.is_dir(),
        preimage=preimage))
    if exists:
        plan.warnings.append(f"{dest}: destination exists and will be overwritten")
    plan.warnings.extend(dest_container_warnings(dest_container))
    plan.warnings.extend(adapter.dest_warnings(source.kind, dest, dest_container))
    if move:
        plan.warnings.append(
            f"move: source {source.path} will be removed after copy")
    plan.dest_identity = identity_for(
        container_key(dest_container), frameworks_key(source.frameworks),
        source.kind.value, source.name)
    return plan


def translate_dest_warnings(ws: WriteSet, dest_paths: list[Path],
                            dest_container: Container, target: Framework,
                            home: Path | None) -> list[str]:
    """The warnings an IR translation's write plan should surface before
    execute: pre-existing destinations that will be overwritten, the
    generic no-git-coverage warning, and every adapter's own dest_warnings
    for the destination(s) — shared by cli.py's `translate` verb and the
    mutation web API's `POST /api/plan` so this decision lives in one
    place, not duplicated in web (CLAUDE.md: web stays dumb)."""
    warnings: list[str] = []
    for dest in dest_paths:
        if dest.exists():
            warnings.append(f"{dest}: destination exists and will be overwritten")
    warnings.extend(dest_container_warnings(dest_container))
    adapter_warnings: list[str] = []
    for adapter_cls in ADAPTERS:
        adapter = adapter_cls(home=home)
        if target not in adapter.emits:
            continue
        for dest in dest_paths:
            adapter_warnings.extend(
                adapter.dest_warnings(ws.dest_kind, dest, dest_container))
    warnings.extend(dict.fromkeys(adapter_warnings))
    return warnings


def writes_only_source_file(ws: WriteSet, source: AssetInstance) -> bool:
    """Mirrors build_plan's same-file refusal for the IR path: true when
    every destination path a translation wants to write collapses onto the
    source's own path -- the single dest file equals source.path for the
    file-shaped kinds, or (for a skill's multi-file WriteSet, since skill
    translation never renames) every dest file lands inside source.path
    when source.path is itself a directory."""
    if not ws.files:
        return False
    src = source.path.resolve()
    if src.is_dir():
        return all(p.resolve() == src or src in p.resolve().parents
                  for p in ws.files)
    return all(p.resolve() == src for p in ws.files)


@dataclass
class ExecutionResult:
    ok: bool
    error: str | None = None
    performed: list[str] = field(default_factory=list)
    # True only when the failure is a preimage-verification refusal (a
    # staleness race between plan-build and execute) — the one failure mode
    # callers should map to 409 "rebuild the plan". Every other failure
    # (disk full, permission denied, ROLLBACK INCOMPLETE) leaves this False
    # so callers surface it honestly (500) instead of implying a rebuild
    # would help.
    stale: bool = False


_STALE_SUFFIX = "changed on disk since the plan was built — rebuild the plan"


def _current_preimage(path: Path) -> str:
    if not path.exists():
        return ""
    return hash_dir(path) if path.is_dir() else hash_file(path)


def _verify_preimages(preimages: dict[Path, str]) -> str | None:
    """Re-hash every dest against its recorded preimage before any write
    happens. Returns an error message naming the first drifted file, or
    None when everything still matches (verify-before-replace)."""
    for dest, expected in preimages.items():
        if _current_preimage(dest) != expected:
            return f"{dest}: {_STALE_SUFFIX}"
    return None


def _force_remove(path: Path) -> None:
    """Remove a file or tree without shutil.rmtree (rollback must work even
    when rmtree itself is the failure being rolled back)."""
    if path.is_file() or path.is_symlink():
        path.unlink()
        return
    for root, dirs, files in os.walk(path, topdown=False):
        for f in files:
            os.unlink(os.path.join(root, f))
        for d in dirs:
            os.rmdir(os.path.join(root, d))
    os.rmdir(path)


def _copy(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dest)
    else:
        shutil.copy2(src, dest)


def execute_plan(plan: TransferPlan, store: ProvenanceStore | None = None,
                 home: Path | None = None) -> ExecutionResult:
    preimages = {a.dest_path: a.preimage for a in plan.actions
                if a.preimage is not None}
    error = _verify_preimages(preimages)
    if error is not None:
        return ExecutionResult(ok=False, error=error, stale=True)

    result = ExecutionResult(ok=True)
    backup_root = Path(tempfile.mkdtemp(prefix="assetdeck-rollback-"))
    backups: list[tuple[Path, Path]] = []   # (original dest, backup copy)
    created: list[Path] = []
    try:
        for i, action in enumerate(plan.actions):
            if action.op == "overwrite":
                backup = backup_root / str(i)
                _copy(action.dest_path, backup)
                backups.append((action.dest_path, backup))
                _force_remove(action.dest_path)
            _copy(action.src_path, action.dest_path)
            created.append(action.dest_path)
            result.performed.append(f"{action.op}: {action.dest_path}")
        if plan.move:
            for action in plan.actions:
                if action.src_path.is_dir():
                    shutil.rmtree(action.src_path)
                else:
                    action.src_path.unlink()
                result.performed.append(f"removed source: {action.src_path}")
    except OSError as e:
        rollback_errors: list[str] = []
        for dest in created:
            try:
                if dest.exists():
                    _force_remove(dest)
            except OSError as re:
                rollback_errors.append(f"could not remove {dest}: {re}")
        for original, backup in backups:
            try:
                _restore_backup(original, backup)
            except OSError as re:
                rollback_errors.append(f"could not restore {original}: {re}")
        error = str(e)
        if rollback_errors:
            error += " | ROLLBACK INCOMPLETE: " + "; ".join(rollback_errors)
        return ExecutionResult(ok=False, error=error, performed=result.performed)
    finally:
        try:
            _force_remove(backup_root)
        except OSError:
            pass  # leftover temp backup dir is harmless; never mask the real result

    if store is not None:
        try:
            action0 = plan.actions[0]
            content = (hash_dir(action0.dest_path) if action0.is_dir
                       else hash_file(action0.dest_path))
            store.record_operation(
                "move" if plan.move else "copy",
                instance_identity(plan.source), plan.dest_identity, content,
                plan.warnings)
            store.record_deployment(plan.dest_identity, content)
        except (OSError, sqlite3.Error) as e:
            result.performed.append(
                f"warning: transfer succeeded but provenance not recorded ({e})")
    return result


def _write_bytes(dest: Path, content: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(content)


def _restore_backup(original: Path, backup: Path) -> None:
    """Restore a rollback-tempdir backup over `original` without relying on
    shutil.copytree (which may be the failure being rolled back)."""
    if backup.is_file():
        original.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(backup, original)
        return
    if original.exists():
        _force_remove(original)
    original.parent.mkdir(parents=True, exist_ok=True)
    original.mkdir()
    for root, _dirs, files in os.walk(backup):
        rel_root = Path(root).relative_to(backup)
        dest_dir = original / rel_root
        dest_dir.mkdir(exist_ok=True)
        for f in files:
            shutil.copy2(Path(root) / f, dest_dir / f)


def execute_writes(files: dict[Path, bytes], store: ProvenanceStore | None = None,
                   action: str = "translate", source_id: str = "",
                   dest_id: str = "",
                   warnings: list[str] | None = None,
                   preimages: dict[Path, str] | None = None) -> ExecutionResult:
    """Write an explicit path->bytes mapping (an IR translation's WriteSet)
    with the same backup/rollback/exception-safety guarantees as
    execute_plan, but per-file rather than per-copy-action.

    preimages (typically WriteSet.preimages), when given, is fully
    re-verified against current on-disk content before the first byte is
    written — verify-before-replace. Any drift refuses the whole write."""
    warnings = warnings or []
    if preimages:
        error = _verify_preimages(preimages)
        if error is not None:
            return ExecutionResult(ok=False, error=error, stale=True)
    ordered = sorted(files.items(), key=lambda kv: kv[0].as_posix())
    result = ExecutionResult(ok=True)
    backup_root = Path(tempfile.mkdtemp(prefix="assetdeck-rollback-"))
    backups: list[tuple[Path, Path]] = []
    created: list[Path] = []
    try:
        for i, (dest, content) in enumerate(ordered):
            existed = dest.exists()
            if existed:
                backup = backup_root / str(i)
                _copy(dest, backup)
                backups.append((dest, backup))
                _force_remove(dest)
            _write_bytes(dest, content)
            created.append(dest)
            result.performed.append(f"{'overwrite' if existed else 'create'}: {dest}")
    except OSError as e:
        rollback_errors: list[str] = []
        for dest in created:
            try:
                if dest.exists():
                    _force_remove(dest)
            except OSError as re:
                rollback_errors.append(f"could not remove {dest}: {re}")
        for original, backup in backups:
            try:
                _restore_backup(original, backup)
            except OSError as re:
                rollback_errors.append(f"could not restore {original}: {re}")
        error = str(e)
        if rollback_errors:
            error += " | ROLLBACK INCOMPLETE: " + "; ".join(rollback_errors)
        return ExecutionResult(ok=False, error=error, performed=result.performed)
    finally:
        try:
            _force_remove(backup_root)
        except OSError:
            pass  # leftover temp backup dir is harmless; never mask the real result

    if store is not None:
        try:
            content_hash = hash_bytes(b"".join(content for _, content in ordered))
            store.record_operation(action, source_id, dest_id, content_hash, warnings)
            store.record_deployment(dest_id, content_hash)
        except (OSError, sqlite3.Error) as e:
            result.performed.append(
                f"warning: transfer succeeded but provenance not recorded ({e})")
    return result
