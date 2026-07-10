"""Kiro IDE-only assets: markdown subagents and hook files. Two hook formats
exist in the wild (legacy *.kiro.hook single-file; current aggregated
{version, hooks[]} JSON) — read both, per spec §10."""
from __future__ import annotations

from pathlib import Path

from assetdeck.core.adapters.base import Adapter, DiscoveryResult
from assetdeck.core.adapters.kiro_shared import read_json_object
from assetdeck.core.hashing import hash_file, hash_json_fragment
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework

_FRAMEWORKS = frozenset({Framework.KIRO_IDE})


class KiroIdeAdapter(Adapter):
    framework = Framework.KIRO_IDE
    repo_markers = (".kiro",)
    emits = _FRAMEWORKS

    def __init__(self, home: Path | None = None) -> None:
        self._home = home or Path.home()

    def _base_dir(self, container: Container) -> Path:
        root = self._home if container.is_global else container.repo_path
        return root / ".kiro"

    def global_roots(self) -> tuple[Path, ...]:
        return (self._home / ".kiro",)

    def hooks_dir(self, container: Container) -> Path:
        """Directory holding standalone hook files (legacy *.kiro.hook and
        current aggregated {version, hooks[]} JSON) — the only kind-embedded
        location that holds many independently-named files rather than one
        config file with many keys, hence a plain directory accessor instead
        of config_path."""
        return self._base_dir(container) / "hooks"

    def _instance(self, kind: AssetKind, name: str, container: Container,
                  path: Path, content_hash: str) -> AssetInstance:
        return AssetInstance(kind=kind, name=name, container=container,
                             frameworks=_FRAMEWORKS, path=path,
                             content_hash=content_hash)

    def discover(self, container: Container) -> DiscoveryResult:
        result = DiscoveryResult()
        base = self._base_dir(container)
        self._discover_agents(base / "agents", container, result)
        self._discover_hooks(base / "hooks", container, result)
        return result

    def _discover_agents(self, agents_dir: Path, container: Container,
                         result: DiscoveryResult) -> None:
        if not agents_dir.is_dir():
            return
        try:
            files = sorted(agents_dir.glob("*.md"), key=lambda p: p.name)
        except OSError as e:
            result.notices.append(f"{agents_dir}: unreadable ({e}) — skipped")
            return
        for f in files:
            try:
                result.instances.append(self._instance(
                    AssetKind.AGENT, f.stem, container, f, hash_file(f)))
            except OSError as e:
                result.notices.append(f"{f}: unreadable ({e}) — skipped")

    def _discover_hooks(self, hooks_dir: Path, container: Container,
                        result: DiscoveryResult) -> None:
        if not hooks_dir.is_dir():
            return
        try:
            files = sorted(
                (p for p in hooks_dir.iterdir() if p.is_file()),
                key=lambda p: p.name)
        except OSError as e:
            result.notices.append(f"{hooks_dir}: unreadable ({e}) — skipped")
            return
        for f in files:
            if f.name.endswith(".kiro.hook"):
                self._legacy_hook(f, container, result)
            elif f.suffix == ".json":
                self._aggregated_hooks(f, container, result)

    def _legacy_hook(self, f: Path, container: Container,
                     result: DiscoveryResult) -> None:
        data = read_json_object(f, result)
        if data is None:
            return
        name = data.get("name") if isinstance(data.get("name"), str) else None
        stem = f.name[: -len(".kiro.hook")]
        result.instances.append(self._instance(
            AssetKind.HOOK, name or stem, container, f, hash_json_fragment(data)))

    def _aggregated_hooks(self, f: Path, container: Container,
                          result: DiscoveryResult) -> None:
        data = read_json_object(f, result)
        if data is None:
            return
        hooks = data.get("hooks")
        if not isinstance(hooks, list):
            return
        for i, hook in enumerate(hooks):
            label = None
            if isinstance(hook, dict) and isinstance(hook.get("name"), str):
                label = hook["name"]
            result.instances.append(self._instance(
                AssetKind.HOOK, f"{f.name}:{label or i}", container, f,
                hash_json_fragment(hook)))

    def dest_path(self, kind: AssetKind, name: str,
                  container: Container) -> Path | None:
        if kind is AssetKind.AGENT:
            return self._base_dir(container) / "agents" / f"{name}.md"
        return None
