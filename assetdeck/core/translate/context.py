"""Context translation: CLAUDE.md / AGENTS.md(.override) / Kiro steering files.
All four frameworks read/write a single markdown body; only Kiro steering
carries YAML frontmatter (the `inclusion` rule). Cross-family translation is
lossy in one direction (steering inclusion rules -> CLAUDE.md/AGENTS.md) and
outright refused for AGENTS.override.md -> CLAUDE.md (override semantics have
no CLAUDE.md equivalent)."""
from __future__ import annotations

from pathlib import Path

import yaml

from assetdeck.core.adapters.claude import ClaudeAdapter
from assetdeck.core.adapters.codex import CodexAdapter
from assetdeck.core.adapters.kiro_shared import KiroSharedAdapter
from assetdeck.core.frontmatter import FrontmatterError, parse_frontmatter
from assetdeck.core.ir import ContextIR, TranslationError, WriteSet
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.translate import dest_preimage, register_reader, register_writer

_STEERING_PREFIX = "steering/"
_KIRO_FRAMEWORKS = (Framework.KIRO_IDE, Framework.KIRO_CLI)
_KIRO_VALUES = frozenset(fw.value for fw in _KIRO_FRAMEWORKS)
_DEFAULT_INCLUSION = {"inclusion": "always"}


def _source_framework(frameworks: frozenset[Framework]) -> str:
    # Shared kiro instances carry both tags; KIRO_IDE is the canonical tag
    # (KiroSharedAdapter's own "registry slot" framework).
    if Framework.KIRO_IDE in frameworks:
        return Framework.KIRO_IDE.value
    return sorted(frameworks)[0].value


def _same_framework(target: Framework, source_framework: str) -> bool:
    # KIRO_IDE and KIRO_CLI share byte-identical steering file format, so a
    # source tagged as one Kiro flavor round-trips as identity to either —
    # not just the exact flavor the canonical source_framework happened to
    # record. Required for from_ir(to_ir(x)) == x to hold regardless of
    # which Kiro target is requested (CLAUDE.md invariant).
    if target.value == source_framework:
        return True
    return target in _KIRO_FRAMEWORKS and source_framework in _KIRO_VALUES


def _read(instance: AssetInstance, home: Path | None) -> ContextIR:
    try:
        raw = instance.path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise TranslationError(f"{instance.path}: {e}") from e

    # A context file is Kiro steering (frontmatter-bearing) only when the
    # Kiro frameworks are its SOLE consumers. A shared repo AGENTS.md is
    # tagged {codex, kiro-cli} and must stay body-only — its bytes are not
    # steering format even though a Kiro tag is present.
    is_steering = (bool(instance.frameworks)
                   and instance.frameworks <= frozenset(_KIRO_FRAMEWORKS))
    if is_steering:
        try:
            meta, body = parse_frontmatter(raw)
        except FrontmatterError as e:
            raise TranslationError(f"{instance.path}: {e}") from e
        inclusion = meta
    else:
        body = raw
        inclusion = {}

    return ContextIR(
        name=instance.name, body=body, inclusion=inclusion, raw=raw,
        source_framework=_source_framework(instance.frameworks))


def _kiro_mapped_name(name: str) -> str:
    if name.startswith(_STEERING_PREFIX):
        return name
    return f"{_STEERING_PREFIX}{Path(name).stem.lower()}.md"


def _mapped_name(target: Framework, name: str) -> str:
    if target is Framework.CLAUDE:
        return "CLAUDE.md"
    if target is Framework.CODEX:
        # Codex natively supports both AGENTS.md and AGENTS.override.md as
        # distinct filenames (CodexAdapter.dest_path resolves both); pass
        # either through unchanged so codex->codex override translation
        # hits the same-framework verbatim identity path instead of
        # colliding into AGENTS.md. Any other source name still collapses
        # to AGENTS.md.
        if name in ("AGENTS.md", "AGENTS.override.md"):
            return name
        return "AGENTS.md"
    return _kiro_mapped_name(name)


def _adapter_for(target: Framework, home: Path | None):
    if target is Framework.CLAUDE:
        return ClaudeAdapter(home=home)
    if target in _KIRO_FRAMEWORKS:
        return KiroSharedAdapter(home=home)
    return CodexAdapter(home=home)


def _is_lossy_inclusion(inclusion: dict) -> bool:
    return bool(inclusion) and inclusion != _DEFAULT_INCLUSION


def _write_claude(ir: ContextIR, dest_container: Container,
                   home: Path | None) -> WriteSet:
    if ir.name == "AGENTS.override.md":
        raise TranslationError(
            f"{ir.name}: cannot translate to CLAUDE.md — override semantics "
            "have no CLAUDE.md equivalent (LOSSY-10)")
    adapter = ClaudeAdapter(home=home)
    dest = adapter.dest_path(AssetKind.CONTEXT, "CLAUDE.md", dest_container)
    ws = WriteSet()
    ws.preimages[dest] = dest_preimage(dest)
    ws.files[dest] = ir.body.encode("utf-8")
    if _is_lossy_inclusion(ir.inclusion):
        ws.report.add(
            "dropped",
            f"steering inclusion rule {ir.inclusion!r} not representable in "
            "CLAUDE.md", issue="LOSSY-1")
    else:
        ws.report.add("mapped", f"{ir.name} -> CLAUDE.md (body only)")
    ws.dest_kind = AssetKind.CONTEXT
    ws.dest_name = "CLAUDE.md"
    return ws


def _write_codex(ir: ContextIR, dest_container: Container,
                  home: Path | None) -> WriteSet:
    adapter = CodexAdapter(home=home)
    dest = adapter.dest_path(AssetKind.CONTEXT, "AGENTS.md", dest_container)
    ws = WriteSet()
    ws.preimages[dest] = dest_preimage(dest)
    ws.files[dest] = ir.body.encode("utf-8")
    if _is_lossy_inclusion(ir.inclusion):
        ws.report.add(
            "dropped",
            f"steering inclusion rule {ir.inclusion!r} not representable in "
            "AGENTS.md", issue="LOSSY-1")
    else:
        ws.report.add("mapped", f"{ir.name} -> AGENTS.md (body only)")
    if ir.name.startswith(_STEERING_PREFIX):
        ws.report.add(
            "transformed",
            f"steering file '{ir.name}' collapsed into AGENTS.md "
            "(basename dropped)")
    ws.dest_kind = AssetKind.CONTEXT
    ws.dest_name = "AGENTS.md"
    return ws


def _write_kiro(ir: ContextIR, dest_container: Container,
                home: Path | None) -> WriteSet:
    mapped = _kiro_mapped_name(ir.name)
    adapter = KiroSharedAdapter(home=home)
    dest = adapter.dest_path(AssetKind.CONTEXT, mapped, dest_container)
    inclusion = ir.inclusion if ir.inclusion else dict(_DEFAULT_INCLUSION)
    frontmatter = yaml.safe_dump(inclusion, sort_keys=False)
    text = f"---\n{frontmatter}---\n{ir.body}"
    ws = WriteSet()
    ws.preimages[dest] = dest_preimage(dest)
    ws.files[dest] = text.encode("utf-8")
    ws.dest_kind = AssetKind.CONTEXT
    ws.dest_name = mapped
    if not ir.name.startswith(_STEERING_PREFIX):
        ws.report.add("transformed", "wrapped as always-on steering file")
        if ir.name == "AGENTS.override.md":
            ws.report.add(
                "dropped",
                "AGENTS.override.md override precedence collapsed into "
                "always-on steering file — no longer distinct",
                issue="LOSSY-10")
    else:
        # Unreachable via current dispatch: _write(target) only falls
        # through to _write_kiro when the same-framework verbatim identity
        # path was not taken, and same-name kiro->kiro instances always
        # take that path (mapped == ir.name). Cross-container kiro->kiro
        # with a DIFFERENT name may reach it later.
        ws.report.add("mapped", f"{ir.name} -> {mapped}")
    return ws


_TARGET_WRITERS = {
    Framework.CLAUDE: _write_claude,
    Framework.CODEX: _write_codex,
}


def _write(target: Framework):
    def writer(ir: ContextIR, dest_container: Container,
               home: Path | None) -> WriteSet:
        mapped = _mapped_name(target, ir.name)
        if _same_framework(target, ir.source_framework) and mapped == ir.name:
            adapter = _adapter_for(target, home)
            dest = adapter.dest_path(AssetKind.CONTEXT, mapped, dest_container)
            ws = WriteSet()
            ws.preimages[dest] = dest_preimage(dest)
            ws.files[dest] = ir.raw.encode("utf-8")
            ws.report.add("mapped", f"{ir.name} (verbatim, same framework)")
            ws.dest_kind = AssetKind.CONTEXT
            ws.dest_name = mapped
            return ws

        if target in _TARGET_WRITERS:
            return _TARGET_WRITERS[target](ir, dest_container, home)
        return _write_kiro(ir, dest_container, home)
    return writer


for _fw in (Framework.CLAUDE, Framework.KIRO_IDE, Framework.KIRO_CLI,
            Framework.CODEX):
    register_reader(_fw, AssetKind.CONTEXT, _read)
    register_writer(_fw, AssetKind.CONTEXT, _write(_fw))
