"""Claude Code adapter. Owns every Claude path and format quirk."""
from __future__ import annotations

from pathlib import Path

from assetdeck.core.adapters.base import Adapter, DiscoveryResult
from assetdeck.core.hashing import hash_dir, hash_file
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework

_FRAMEWORKS = frozenset({Framework.CLAUDE})


class ClaudeAdapter(Adapter):
    framework = Framework.CLAUDE

    def __init__(self, home: Path | None = None) -> None:
        self._home = home or Path.home()

    def discover(self, container: Container) -> DiscoveryResult:
        result = DiscoveryResult()
        base = self._base_dir(container)
        self._discover_skills(base, container, result)
        self._discover_md_tree(base / "agents", AssetKind.AGENT, container, result)
        self._discover_md_tree(base / "commands", AssetKind.COMMAND, container, result)
        self._discover_context(base, container, result)
        return result

    def _base_dir(self, container: Container) -> Path:
        if container.is_global:
            return self._home / ".claude"
        return container.repo_path / ".claude"

    def _instance(self, kind: AssetKind, name: str, container: Container,
                  path: Path, content_hash: str) -> AssetInstance:
        return AssetInstance(kind=kind, name=name, container=container,
                             frameworks=_FRAMEWORKS, path=path, content_hash=content_hash)

    def _discover_skills(self, base: Path, container: Container,
                         result: DiscoveryResult) -> None:
        skills_dir = base / "skills"
        if not skills_dir.is_dir():
            return
        for entry in sorted(skills_dir.iterdir()):
            if not entry.is_dir():
                continue
            if not (entry / "SKILL.md").is_file():
                result.notices.append(f"{entry}: skill folder without SKILL.md — skipped")
                continue
            result.instances.append(self._instance(
                AssetKind.SKILL, entry.name, container, entry, hash_dir(entry)))

    def _discover_md_tree(self, root: Path, kind: AssetKind, container: Container,
                          result: DiscoveryResult) -> None:
        if not root.is_dir():
            return
        for f in sorted(root.rglob("*.md")):
            name = f.relative_to(root).with_suffix("").as_posix()
            result.instances.append(self._instance(
                kind, name, container, f, hash_file(f)))

    def _discover_context(self, base: Path, container: Container,
                          result: DiscoveryResult) -> None:
        path = (base if container.is_global else container.repo_path) / "CLAUDE.md"
        if path.is_file():
            result.instances.append(self._instance(
                AssetKind.CONTEXT, "CLAUDE.md", container, path, hash_file(path)))
