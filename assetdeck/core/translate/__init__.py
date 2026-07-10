"""to_ir/from_ir dispatch. Framework modules register per-kind readers and
writers; cross-framework translation is reader → writer."""
from __future__ import annotations

from pathlib import Path

from assetdeck.core.hashing import hash_dir, hash_file
from assetdeck.core.ir import TranslationError, WriteSet
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework

# (framework, kind) -> callable(instance, home) -> IR
_READERS: dict[tuple[Framework, AssetKind], object] = {}
# (framework, kind) -> callable(ir, dest_container, home) -> WriteSet
_WRITERS: dict[tuple[Framework, AssetKind], object] = {}


def register_reader(framework: Framework, kind: AssetKind, fn) -> None:
    _READERS[(framework, kind)] = fn


def register_writer(framework: Framework, kind: AssetKind, fn) -> None:
    _WRITERS[(framework, kind)] = fn


def dest_preimage(path: Path) -> str:
    """Hash of a destination path's current on-disk content, for a writer
    that doesn't already have the bytes in hand (file-shaped writers —
    agents/commands/context/skills — as opposed to config-surgery writers
    that read the dest config into memory and should hash.hash_bytes those
    bytes directly instead of re-reading). "" is the expected-absent
    sentinel — verify-before-replace (WriteSet.preimages)."""
    if not path.exists():
        return ""
    if path.is_dir():
        return hash_dir(path)
    return hash_file(path)


def _source_framework(instance: AssetInstance) -> Framework:
    # shared-kiro instances: either dialect key reads the same file
    return sorted(instance.frameworks)[0]


def to_ir(instance: AssetInstance, home: Path | None = None):
    key = (_source_framework(instance), instance.kind)
    reader = _READERS.get(key)
    if reader is None:
        raise TranslationError(
            f"no reader for {key[0].value}/{key[1].value}")
    return reader(instance, home)


def from_ir(ir, target: Framework, dest_container: Container,
            home: Path | None = None) -> WriteSet:
    kind = _ir_kind(ir)
    writer = _WRITERS.get((target, kind))
    if writer is None:
        raise TranslationError(
            f"no writer for {target.value}/{kind.value}")
    return writer(ir, dest_container, home)


def _ir_kind(ir) -> AssetKind:
    from assetdeck.core.ir import (
        AgentIR, CommandIR, ContextIR, HookIR, McpServerIR, SkillIR)
    return {SkillIR: AssetKind.SKILL, ContextIR: AssetKind.CONTEXT,
            CommandIR: AssetKind.COMMAND, AgentIR: AssetKind.AGENT,
            McpServerIR: AssetKind.MCP_SERVER, HookIR: AssetKind.HOOK}[type(ir)]


from assetdeck.core.translate import skills as _skills  # noqa: E402,F401  (registration)
from assetdeck.core.translate import context as _context  # noqa: E402,F401  (registration)
from assetdeck.core.translate import commands as _commands  # noqa: E402,F401  (registration)
from assetdeck.core.translate import agents as _agents  # noqa: E402,F401  (registration)
from assetdeck.core.translate import mcp as _mcp  # noqa: E402,F401  (registration)
from assetdeck.core.translate import hooks as _hooks  # noqa: E402,F401  (registration)
