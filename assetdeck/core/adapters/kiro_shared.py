"""Files consumed by BOTH Kiro IDE and Kiro CLI (spec §4): one instance,
tagged with both frameworks. Dialect-specific assets live in kiro_ide.py /
kiro_cli.py.
KIRO_HOME env override not read in v1 — global scope is always ~/.kiro."""
from __future__ import annotations

import json
from pathlib import Path

from assetdeck.core.adapters.base import Adapter, DiscoveryResult
from assetdeck.core.hashing import hash_dir, hash_file, hash_json_fragment
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework

_FRAMEWORKS = frozenset({Framework.KIRO_IDE, Framework.KIRO_CLI})


def read_json_object(path: Path, result: DiscoveryResult) -> dict | None:
    """Shared tolerant JSON reader for adapter modules."""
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


class KiroSharedAdapter(Adapter):
    framework = Framework.KIRO_IDE  # registry slot; instances carry both tags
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
        self._discover_skills(base / "skills", container, result)
        self._discover_steering(base / "steering", container, result)
        self._discover_mcp(base / "settings" / "mcp.json", container, result)
        return result

    def _discover_skills(self, skills_dir: Path, container: Container,
                         result: DiscoveryResult) -> None:
        if not skills_dir.is_dir():
            return
        try:
            entries = sorted(skills_dir.iterdir(), key=lambda p: p.name)
        except OSError as e:
            result.notices.append(f"{skills_dir}: unreadable ({e}) — skipped")
            return
        for entry in entries:
            try:
                if not entry.is_dir():
                    continue
                if not (entry / "SKILL.md").is_file():
                    result.notices.append(
                        f"{entry}: skill folder without SKILL.md — skipped")
                    continue
                result.instances.append(self._instance(
                    AssetKind.SKILL, entry.name, container, entry,
                    hash_dir(entry)))
            except OSError as e:
                result.notices.append(f"{entry}: unreadable ({e}) — skipped")

    def _discover_steering(self, steering_dir: Path, container: Container,
                           result: DiscoveryResult) -> None:
        if not steering_dir.is_dir():
            return
        try:
            files = sorted(steering_dir.glob("*.md"), key=lambda p: p.name)
        except OSError as e:
            result.notices.append(f"{steering_dir}: unreadable ({e}) — skipped")
            return
        for f in files:
            try:
                result.instances.append(self._instance(
                    AssetKind.CONTEXT, f"steering/{f.name}", container, f,
                    hash_file(f)))
            except OSError as e:
                result.notices.append(f"{f}: unreadable ({e}) — skipped")

    def _discover_mcp(self, mcp_path: Path, container: Container,
                      result: DiscoveryResult) -> None:
        data = read_json_object(mcp_path, result)
        if data is None:
            return
        servers = data.get("mcpServers")
        if not isinstance(servers, dict):
            return
        for server_id, cfg in sorted(servers.items()):
            result.instances.append(self._instance(
                AssetKind.MCP_SERVER, server_id, container, mcp_path,
                hash_json_fragment(cfg)))

    def dest_path(self, kind: AssetKind, name: str,
                  container: Container) -> Path | None:
        base = self._base_dir(container)
        if kind is AssetKind.SKILL:
            return base / "skills" / name
        if kind is AssetKind.CONTEXT and name.startswith("steering/"):
            return base / "steering" / name.removeprefix("steering/")
        return None

    def config_path(self, kind: AssetKind, container: Container) -> Path | None:
        if kind is AssetKind.MCP_SERVER:
            return self._base_dir(container) / "settings" / "mcp.json"
        return None
