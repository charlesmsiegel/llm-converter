"""Walks configured roots + globals. Inventory is NEVER persisted (spec §4)."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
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


#: Directories never descended into during the nested-asset-root walk:
#: hidden dirs are skipped by name (framework marker dirs like `.claude`
#: belong to their PARENT asset root, and `.git` is a repo boundary), and
#: these are dependency/cache trees that are both huge and never hold a
#: user's own assets.
_WALK_PRUNE = {"node_modules", "__pycache__"}


def _nested_asset_roots(repo_path: Path, framework_markers: set[str],
                        notices: list[str]) -> tuple[list[Path], list[Path]]:
    """Walk a git repo's subtree for nested asset roots (spec §4): subdirs
    carrying a framework marker (REPO/frontend/AGENTS.md, a nested .claude/,
    ...) whose assets belong to the enclosing repo, shown with a subpath.
    A subdir with its own `.git` is a repo of its own — returned separately
    and not descended into (its assets are never attributed to the outer
    repo). Deterministic: children visited in explicit name order."""
    asset_roots: list[Path] = []
    nested_repos: list[Path] = []

    def walk(directory: Path) -> None:
        try:
            children = sorted(
                (p for p in directory.iterdir()
                 if p.is_dir() and not p.is_symlink()),
                key=lambda p: p.name,
            )
        except OSError as e:
            notices.append(f"{directory}: unreadable ({e}) — skipped")
            return
        for child in children:
            if child.name.startswith(".") or child.name in _WALK_PRUNE:
                continue
            try:
                if (child / ".git").exists():
                    nested_repos.append(child)
                    continue
                if _is_repo(child, framework_markers):
                    asset_roots.append(child)
            except OSError as e:
                notices.append(f"{child}: unreadable ({e}) — skipped")
                continue
            walk(child)

    walk(repo_path)
    return asset_roots, nested_repos


def scan(roots: list[Path], home: Path | None = None) -> ScanResult:
    result = ScanResult()
    framework_markers: set[str] = set()
    for adapter_cls in ADAPTERS:
        framework_markers.update(adapter_cls.repo_markers)
    markers = {".git"} | framework_markers

    pending: list[Container] = []
    for root in dict.fromkeys(r.resolve() for r in roots):
        if not root.is_dir():
            result.notices.append(f"{root}: scan root does not exist — skipped")
            continue
        try:
            # A configured root that carries a marker IS the repo (the
            # common "onboard the repo folder itself" case); otherwise it
            # is a parent folder whose marker-bearing children are repos.
            if _is_repo(root, markers):
                pending.append(Container.repo(root))
                continue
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
                    pending.append(Container.repo(child))
            except OSError as e:
                result.notices.append(f"{child}: unreadable ({e}) — skipped")

    # Git repos get their subtree walked for nested asset roots; nested git
    # repos join the container queue as repos of their own.
    containers = [Container.global_scope()]
    nested_roots: dict[Container, list[Path]] = {}
    seen: set[str] = set()
    while pending:
        container = pending.pop(0)
        key = container.repo_path.as_posix()
        if key in seen:
            continue
        seen.add(key)
        containers.append(container)
        try:
            is_git = (container.repo_path / ".git").exists()
        except OSError as e:
            result.notices.append(f"{container.repo_path}: unreadable ({e}) — skipped")
            continue
        if is_git:
            asset_roots, nested_repos = _nested_asset_roots(
                container.repo_path, framework_markers, result.notices)
            if asset_roots:
                nested_roots[container] = asset_roots
            pending.extend(Container.repo(p) for p in nested_repos)

    for adapter_cls in ADAPTERS:
        adapter = adapter_cls(home=home)
        for container in containers:
            discovered = adapter.discover(container)
            result.instances.extend(discovered.instances)
            result.notices.extend(discovered.notices)
            for subdir in nested_roots.get(container, []):
                sub = adapter.discover(Container.repo(subdir))
                rel = subdir.relative_to(container.repo_path).as_posix()
                result.instances.extend(
                    replace(inst, container=container,
                            name=f"{rel}/{inst.name}", subpath=rel)
                    for inst in sub.instances)
                result.notices.extend(sub.notices)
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
