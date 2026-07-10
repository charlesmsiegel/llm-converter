"""Kiro CLI-only assets: JSON agent configs (a different dialect from the
IDE's markdown subagents), saved prompts, and hooks embedded in agent JSON.
Repo AGENTS.md is also consumed by Kiro CLI, but those instances are emitted
by CodexAdapter tagged {codex, kiro-cli} (one instance, both tags — see
codex.py), so this adapter must not emit them a second time."""
from __future__ import annotations

from pathlib import Path

from assetdeck.core.adapters.base import Adapter, DiscoveryResult
from assetdeck.core.adapters.kiro_shared import read_json_object
from assetdeck.core.hashing import hash_file, hash_json_fragment
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework

_FRAMEWORKS = frozenset({Framework.KIRO_CLI})


class KiroCliAdapter(Adapter):
    framework = Framework.KIRO_CLI
    repo_markers = (".kiro",)
    emits = _FRAMEWORKS

    def __init__(self, home: Path | None = None) -> None:
        self._home = home or Path.home()

    def _base_dir(self, container: Container) -> Path:
        root = self._home if container.is_global else container.repo_path
        return root / ".kiro"

    def global_roots(self) -> tuple[Path, ...]:
        return (self._home / ".kiro",)

    def _instance(self, kind: AssetKind, name: str, container: Container,
                  path: Path, content_hash: str) -> AssetInstance:
        return AssetInstance(kind=kind, name=name, container=container,
                             frameworks=_FRAMEWORKS, path=path,
                             content_hash=content_hash)

    def discover(self, container: Container) -> DiscoveryResult:
        result = DiscoveryResult()
        base = self._base_dir(container)
        self._discover_agents(base / "agents", container, result)
        self._discover_prompts(base / "prompts", container, result)
        return result

    def _discover_agents(self, agents_dir: Path, container: Container,
                         result: DiscoveryResult) -> None:
        if not agents_dir.is_dir():
            return
        try:
            files = sorted(agents_dir.glob("*.json"), key=lambda p: p.name)
        except OSError as e:
            result.notices.append(f"{agents_dir}: unreadable ({e}) — skipped")
            return
        for f in files:
            data = read_json_object(f, result)
            if data is None:
                continue
            result.instances.append(self._instance(
                AssetKind.AGENT, f.stem, container, f, hash_json_fragment(data)))
            self._embedded_hooks(f, data, container, result)

    def _embedded_hooks(self, f: Path, data: dict, container: Container,
                        result: DiscoveryResult) -> None:
        hooks = data.get("hooks")
        if not isinstance(hooks, dict):
            return
        for trigger, entries in sorted(hooks.items()):
            if isinstance(entries, dict):
                entries = [entries]
            if not isinstance(entries, list):
                continue
            for i, entry in enumerate(entries):
                result.instances.append(self._instance(
                    AssetKind.HOOK, f"{f.name}:{trigger}[{i}]", container, f,
                    hash_json_fragment(entry)))

    def _discover_prompts(self, prompts_dir: Path, container: Container,
                          result: DiscoveryResult) -> None:
        if not prompts_dir.is_dir():
            return
        try:
            files = sorted(prompts_dir.glob("*.md"), key=lambda p: p.name)
        except OSError as e:
            result.notices.append(f"{prompts_dir}: unreadable ({e}) — skipped")
            return
        for f in files:
            try:
                result.instances.append(self._instance(
                    AssetKind.COMMAND, f.stem, container, f, hash_file(f)))
            except OSError as e:
                result.notices.append(f"{f}: unreadable ({e}) — skipped")

    def dest_path(self, kind: AssetKind, name: str,
                  container: Container) -> Path | None:
        base = self._base_dir(container)
        if kind is AssetKind.AGENT:
            return base / "agents" / f"{name}.json"
        if kind is AssetKind.COMMAND:
            return base / "prompts" / f"{name}.md"
        return None
