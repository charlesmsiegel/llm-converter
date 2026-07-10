"""Framework-neutral asset model. The ONLY module that normalizes paths."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


class Framework(StrEnum):
    CLAUDE = "claude"
    KIRO_IDE = "kiro-ide"
    KIRO_CLI = "kiro-cli"
    CODEX = "codex"


class AssetKind(StrEnum):
    SKILL = "skill"
    AGENT = "agent"
    COMMAND = "command"
    HOOK = "hook"
    MCP_SERVER = "mcp_server"
    CONTEXT = "context"


@dataclass(frozen=True)
class Container:
    """Where assets live: a repo directory, or the user's global scope."""

    repo_path: Path | None

    @classmethod
    def global_scope(cls) -> Container:
        return cls(repo_path=None)

    @classmethod
    def repo(cls, path: Path) -> Container:
        return cls(repo_path=Path(path).resolve())

    @property
    def is_global(self) -> bool:
        return self.repo_path is None

    @property
    def label(self) -> str:
        return "global" if self.repo_path is None else self.repo_path.name


@dataclass(frozen=True)
class AssetInstance:
    """One asset at one location. frameworks is a set because the two Kiros
    share some files on disk (spec §4); such files yield ONE instance."""

    kind: AssetKind
    name: str
    container: Container
    frameworks: frozenset[Framework]
    path: Path
    content_hash: str
