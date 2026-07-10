"""Adapter contract. Adapters own ALL framework knowledge (spec §3)."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from assetdeck.core.model import AssetInstance, Container, Framework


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

    @abstractmethod
    def discover(self, container: Container) -> DiscoveryResult:
        """Read-only scan of one container. Malformed assets become notices,
        never exceptions (spec §7)."""
