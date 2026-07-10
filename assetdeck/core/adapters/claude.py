"""Claude Code adapter. Owns every Claude path and format quirk."""
from __future__ import annotations

import json
from pathlib import Path

from assetdeck.core.adapters.base import Adapter, DiscoveryResult
from assetdeck.core.hashing import hash_dir, hash_file, hash_json_fragment
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework

_FRAMEWORKS = frozenset({Framework.CLAUDE})


class ClaudeAdapter(Adapter):
    framework = Framework.CLAUDE
    repo_markers = (".claude", "CLAUDE.md", ".mcp.json")
    emits = _FRAMEWORKS

    def __init__(self, home: Path | None = None) -> None:
        self._home = home or Path.home()

    def discover(self, container: Container) -> DiscoveryResult:
        result = DiscoveryResult()
        base = self._base_dir(container)
        self._discover_skills(base, container, result)
        self._discover_md_tree(base / "agents", AssetKind.AGENT, container, result)
        self._discover_md_tree(base / "commands", AssetKind.COMMAND, container, result)
        self._discover_context(base, container, result)
        self._discover_hooks(base, container, result)
        self._discover_mcp(container, result)
        return result

    def _base_dir(self, container: Container) -> Path:
        if container.is_global:
            return self._home / ".claude"
        return container.repo_path / ".claude"

    def global_roots(self) -> tuple[Path, ...]:
        return (self._home / ".claude",)

    def _instance(self, kind: AssetKind, name: str, container: Container,
                  path: Path, content_hash: str) -> AssetInstance:
        return AssetInstance(kind=kind, name=name, container=container,
                             frameworks=_FRAMEWORKS, path=path, content_hash=content_hash)

    def _discover_skills(self, base: Path, container: Container,
                         result: DiscoveryResult) -> None:
        skills_dir = base / "skills"
        if not skills_dir.is_dir():
            return
        try:
            # sort by name string, NOT Path objects — Path ordering is
            # case-insensitive on Windows, which would make discovery order
            # platform-dependent (see hashing.py for the same rationale)
            entries = sorted(skills_dir.iterdir(), key=lambda p: p.name)
        except OSError as e:
            result.notices.append(f"{skills_dir}: unreadable ({e}) — skipped")
            return
        for entry in entries:
            try:
                if not entry.is_dir():
                    continue
                if not (entry / "SKILL.md").is_file():
                    result.notices.append(f"{entry}: skill folder without SKILL.md — skipped")
                    continue
                result.instances.append(self._instance(
                    AssetKind.SKILL, entry.name, container, entry, hash_dir(entry)))
            except OSError as e:
                result.notices.append(f"{entry}: unreadable ({e}) — skipped")
                continue

    def _discover_md_tree(self, root: Path, kind: AssetKind, container: Container,
                          result: DiscoveryResult) -> None:
        if not root.is_dir():
            return
        try:
            # sort by POSIX relative path string, NOT Path objects — Path
            # ordering is case-insensitive on Windows, which would make
            # discovery order platform-dependent (see hashing.py)
            files = sorted(root.rglob("*.md"), key=lambda p: p.relative_to(root).as_posix())
        except OSError as e:
            result.notices.append(f"{root}: unreadable ({e}) — skipped")
            return
        for f in files:
            try:
                name = f.relative_to(root).with_suffix("").as_posix()
                result.instances.append(self._instance(
                    kind, name, container, f, hash_file(f)))
            except OSError as e:
                result.notices.append(f"{f}: unreadable ({e}) — skipped")
                continue

    def _discover_context(self, base: Path, container: Container,
                          result: DiscoveryResult) -> None:
        path = (base if container.is_global else container.repo_path) / "CLAUDE.md"
        if path.is_file():
            try:
                content_hash = hash_file(path)
            except OSError as e:
                result.notices.append(f"{path}: unreadable ({e}) — skipped")
                return
            result.instances.append(self._instance(
                AssetKind.CONTEXT, "CLAUDE.md", container, path, content_hash))

    def _read_json(self, path: Path, result: DiscoveryResult) -> dict | None:
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as e:
            result.notices.append(f"{path}: unreadable ({e}) — skipped")
            return None
        if not isinstance(data, dict):
            result.notices.append(f"{path}: expected a JSON object — skipped")
            return None
        return data

    def _discover_hooks(self, base: Path, container: Container,
                        result: DiscoveryResult) -> None:
        for filename in ("settings.json", "settings.local.json"):
            path = base / filename
            data = self._read_json(path, result)
            if data is None:
                continue
            hooks = data.get("hooks")
            if not isinstance(hooks, dict):
                continue
            for event, entries in sorted(hooks.items()):
                if not isinstance(entries, list):
                    continue
                for i, entry in enumerate(entries):
                    result.instances.append(self._instance(
                        AssetKind.HOOK, f"{filename}:{event}[{i}]", container,
                        path, hash_json_fragment(entry)))

    def _discover_mcp(self, container: Container, result: DiscoveryResult) -> None:
        if container.is_global:
            path = self._home / ".claude.json"
        else:
            path = container.repo_path / ".mcp.json"
        data = self._read_json(path, result)
        if data is None:
            return
        servers = data.get("mcpServers")
        if not isinstance(servers, dict):
            return
        for server_id, cfg in sorted(servers.items()):
            result.instances.append(self._instance(
                AssetKind.MCP_SERVER, server_id, container,
                path, hash_json_fragment(cfg)))

    def dest_path(self, kind: AssetKind, name: str,
                  container: Container) -> Path | None:
        base = self._base_dir(container)
        if kind is AssetKind.SKILL:
            return base / "skills" / name
        if kind is AssetKind.AGENT:
            parts = name.split("/")
            parts[-1] += ".md"
            return base / "agents" / Path(*parts)
        if kind is AssetKind.COMMAND:
            parts = name.split("/")
            parts[-1] += ".md"
            return base / "commands" / Path(*parts)
        if kind is AssetKind.CONTEXT:
            if name == "CLAUDE.md":
                root = base if container.is_global else container.repo_path
                return root / "CLAUDE.md"
            # nested asset roots (scanner subpath prefix): repo scope only —
            # the global scope has no subdirectory structure to preserve
            if name.endswith("/CLAUDE.md") and not container.is_global:
                return container.repo_path / name
        return None

    def config_path(self, kind: AssetKind, container: Container) -> Path | None:
        if kind is AssetKind.MCP_SERVER:
            if container.is_global:
                return self._home / ".claude.json"
            return container.repo_path / ".mcp.json"
        if kind is AssetKind.HOOK:
            return self._base_dir(container) / "settings.json"
        return None
