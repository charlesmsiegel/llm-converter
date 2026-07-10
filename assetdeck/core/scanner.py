"""Walks configured roots + globals. Inventory is NEVER persisted (spec §4)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from assetdeck.core.adapters.claude import ClaudeAdapter
from assetdeck.core.model import AssetInstance, Container

ADAPTERS: list[type] = [ClaudeAdapter]

_REPO_MARKERS = (".git", ".claude", "CLAUDE.md")


@dataclass
class ScanResult:
    instances: list[AssetInstance] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)


def _is_repo(path: Path) -> bool:
    return any((path / marker).exists() for marker in _REPO_MARKERS)


def scan(roots: list[Path], home: Path | None = None) -> ScanResult:
    result = ScanResult()
    containers = [Container.global_scope()]
    for root in dict.fromkeys(r.resolve() for r in roots):
        if not root.is_dir():
            result.notices.append(f"{root}: scan root does not exist — skipped")
            continue
        try:
            children = sorted(
                (p for p in root.iterdir() if p.is_dir()),
                key=lambda p: p.name,
            )
        except OSError as e:
            result.notices.append(f"{root}: unreadable ({e}) — skipped")
            continue
        for child in children:
            try:
                if _is_repo(child):
                    containers.append(Container.repo(child))
            except OSError as e:
                result.notices.append(f"{child}: unreadable ({e}) — skipped")
    for adapter_cls in ADAPTERS:
        adapter = adapter_cls(home=home)
        for container in containers:
            discovered = adapter.discover(container)
            result.instances.extend(discovered.instances)
            result.notices.extend(discovered.notices)
    return result
