"""Adapter contract. Adapters own ALL framework knowledge (spec §3)."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework


@dataclass
class DiscoveryResult:
    instances: list[AssetInstance] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)


class Adapter(ABC):
    framework: Framework

    #: Directory/file names at a repo root that indicate this framework is
    #: present (e.g. `.claude`, `CLAUDE.md`). Used by the scanner to decide
    #: whether a directory is a repo worth discovering assets in.
    repo_markers: tuple[str, ...] = ()

    #: The frameworks tag this adapter stamps on its instances.
    emits: frozenset = frozenset()

    @abstractmethod
    def discover(self, container: Container) -> DiscoveryResult:
        """Read-only scan of one container. Malformed assets become notices,
        never exceptions (spec §7)."""

    def dest_path(self, kind: AssetKind, name: str,
                  container: Container) -> Path | None:
        """Where a file-shaped asset of this kind/name would live in this
        container, or None if the kind is not file-shaped for this adapter
        (config-embedded) or unsupported in this scope."""
        return None

    def config_path(self, kind: AssetKind, container: Container) -> Path | None:
        """Where the single config file owning this kind's fragments lives
        in this container (config-embedded kinds like MCP servers/hooks —
        one file holds many named entries), or None if this adapter has no
        such file for the kind."""
        return None

    def global_roots(self) -> tuple[Path, ...]:
        """The home-scoped directories this adapter's global assets live
        under (e.g. `~/.claude`; codex spans `~/.codex` and `~/.agents`).
        Display metadata so GUIs/CLIs can say where a global-scope location
        points on disk — discovery never consults it."""
        return ()

    def dest_warnings(self, kind: AssetKind, dest_path: Path,
                      container: Container) -> list[str]:
        """Framework-specific cautions about writing to `dest_path` (e.g.
        Codex's trust-gating of project `.codex/` files), beyond the
        generic overwrite/no-git warnings transfer.py already computes.
        Default: none."""
        return []
