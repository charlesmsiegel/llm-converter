"""Walks configured roots + globals. Inventory is NEVER persisted (spec §4)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from assetdeck.core.adapters.base import Adapter
from assetdeck.core.adapters.claude import ClaudeAdapter
from assetdeck.core.adapters.codex import CodexAdapter
from assetdeck.core.adapters.kiro_cli import KiroCliAdapter
from assetdeck.core.adapters.kiro_ide import KiroIdeAdapter
from assetdeck.core.adapters.kiro_shared import KiroSharedAdapter
from assetdeck.core.model import AssetInstance, Container, Framework

ADAPTERS: list[type[Adapter]] = [
    ClaudeAdapter,
    KiroSharedAdapter,
    KiroIdeAdapter,
    KiroCliAdapter,
    CodexAdapter,
]


@dataclass
class ScanResult:
    instances: list[AssetInstance] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)
    containers: list[Container] = field(default_factory=list)


def _is_repo(path: Path, markers: set[str]) -> bool:
    return any((path / marker).exists() for marker in markers)


def scan(roots: list[Path], home: Path | None = None) -> ScanResult:
    result = ScanResult()
    markers = {".git"}
    for adapter_cls in ADAPTERS:
        markers.update(adapter_cls.repo_markers)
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
                if _is_repo(child, markers):
                    containers.append(Container.repo(child))
            except OSError as e:
                result.notices.append(f"{child}: unreadable ({e}) — skipped")
    for adapter_cls in ADAPTERS:
        adapter = adapter_cls(home=home)
        for container in containers:
            discovered = adapter.discover(container)
            result.instances.extend(discovered.instances)
            result.notices.extend(discovered.notices)
    result.containers = containers
    return result


@dataclass(frozen=True)
class Location:
    """One selectable transfer location: a single framework's slice of the
    user's global scope, or a discovered repo — spec §4's
    `Location = (container, framework)`. Presentation model derived from a
    fresh ScanResult; never persisted. The per-framework global split is
    selection/display-level only: container identity (and therefore
    provenance keys) remains the undivided global container."""

    container: Container
    framework: Framework | None   # set only for global slices
    key: str                      # wire value: "global:<framework>" or repo posix path
    label: str
    path: str                     # where this location's assets live on disk
    frameworks: tuple[str, ...]   # framework tags present (slice: exactly one)


def location_key(container: Container, framework: Framework | None = None) -> str:
    if container.is_global:
        return f"global:{framework.value}" if framework else "global"
    return container.repo_path.as_posix()


def _display_path(path: Path, home: Path | None) -> str:
    base = home or Path.home()
    try:
        return "~/" + path.relative_to(base).as_posix()
    except ValueError:
        return path.as_posix()


def list_locations(result: ScanResult, home: Path | None = None) -> list[Location]:
    """Global slices first in Framework declaration order (every framework is
    always a valid destination, assets present or not), then repos in scan
    order — same ordering contract the GUI's location pickers rely on."""
    global_roots: dict[Framework, list[Path]] = {fw: [] for fw in Framework}
    for adapter_cls in ADAPTERS:
        adapter = adapter_cls(home=home)
        roots = adapter.global_roots()
        for fw in Framework:
            if fw not in adapter.emits:
                continue
            for root in roots:
                if root not in global_roots[fw]:
                    global_roots[fw].append(root)

    present: dict[str, set[str]] = {}
    for inst in result.instances:
        present.setdefault(location_key(inst.container), set()).update(
            f.value for f in inst.frameworks)

    locations = [
        Location(
            container=Container.global_scope(), framework=fw,
            key=location_key(Container.global_scope(), fw),
            label=f"global · {fw.value}",
            path=", ".join(_display_path(r, home) for r in global_roots[fw]),
            frameworks=(fw.value,))
        for fw in Framework
    ]
    seen: set[str] = set()
    repo_containers = [c for c in result.containers if not c.is_global]
    # defensively include containers that only appear via instances
    repo_containers.extend(
        i.container for i in result.instances if not i.container.is_global)
    for container in repo_containers:
        key = location_key(container)
        if key in seen:
            continue
        seen.add(key)
        locations.append(Location(
            container=container, framework=None, key=key,
            label=container.label,
            path=_display_path(container.repo_path, home),
            frameworks=tuple(sorted(present.get(key, set())))))
    return locations
