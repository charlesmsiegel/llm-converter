"""Canonical per-kind IRs (spec §5). Each IR is the join of framework
capabilities; `raw`/`files` carry the source verbatim so same-framework
round-trips are byte-identical."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from assetdeck.core.model import AssetKind


class TranslationError(ValueError):
    pass


@dataclass
class TranslationNote:
    level: str            # "mapped" | "transformed" | "dropped" | "kind-change"
    detail: str
    issue: str | None = None


@dataclass
class TranslationReport:
    notes: list[TranslationNote] = field(default_factory=list)

    def add(self, level: str, detail: str, issue: str | None = None) -> None:
        self.notes.append(TranslationNote(level, detail, issue))

    def lines(self) -> list[str]:
        out = []
        for n in self.notes:
            suffix = f" [{n.issue}]" if n.issue else ""
            out.append(f"{n.level}: {n.detail}{suffix}")
        return out


@dataclass
class WriteSet:
    """What a translation wants to write: absolute dest path → bytes.

    dest_kind/dest_name are stamped by the writer with the kind/name it
    actually wrote (e.g. a command wrapped as a codex skill stamps
    SKILL, not COMMAND) so callers can re-discover the written instance
    on disk instead of guessing its identity from source-side knowledge.

    preimages maps every dest path in `files` to a hash of that path's
    content *as read at plan/build time* — "" is the expected-absent
    sentinel. execute_writes re-hashes each dest right before writing and
    refuses the whole write if anything drifted (verify-before-replace).
    """
    files: dict[Path, bytes] = field(default_factory=dict)
    preimages: dict[Path, str] = field(default_factory=dict)
    report: TranslationReport = field(default_factory=TranslationReport)
    dest_kind: AssetKind | None = None
    dest_name: str | None = None


@dataclass
class SkillIR:
    name: str
    description: str
    files: dict[str, bytes]        # rel posix path → bytes; includes SKILL.md
    source_framework: str


@dataclass
class ContextIR:
    name: str                      # source name: CLAUDE.md / AGENTS.md / steering/x.md
    body: str
    inclusion: dict                # kiro steering frontmatter; {} when none
    raw: str
    source_framework: str


@dataclass
class CommandIR:
    name: str
    description: str | None
    argument_hint: str | None
    body: str
    frontmatter: dict
    raw: str
    source_framework: str


@dataclass
class AgentIR:
    name: str
    description: str | None
    instructions: str
    model: str | None
    tools: list | None
    extras: dict                   # unmapped source fields, keyed by field name
    raw: str
    source_framework: str


@dataclass
class McpServerIR:
    name: str
    config: dict                   # raw source fragment (mcpServers[name] / mcp_servers[name])
    source_framework: str


@dataclass
class HookIR:
    event: str                     # canonical claude event name (or raw source event
                                    # when unmapped/unmappable; write-side refuses)
    fragment: dict                 # raw source matcher-group entry, untouched
    source_framework: str
    source_name: str               # source instance name, e.g. "settings.json:PreToolUse[0]"
