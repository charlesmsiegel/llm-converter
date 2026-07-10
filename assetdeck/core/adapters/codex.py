"""OpenAI Codex adapter. Skills live under .agents/skills (cross-tool standard
location) with legacy ~/.codex/skills read-only; prompts are global-only and
deprecated upstream; context is AGENTS.md / AGENTS.override.md.
v1 carry-forwards (spec plan 2 constraints): repo-root .agents/skills only
(no parent-dir walk); no CODEX_HOME override; [hooks]-in-config.toml unread.
Repo-scope AGENTS.md is consumed by Kiro CLI as well as Codex, so those
instances carry both tags (one instance, kiro_shared-style); the global
~/.codex/AGENTS.md and AGENTS.override.md stay Codex-only."""
from __future__ import annotations

import tomllib
from pathlib import Path

from assetdeck.core.adapters.base import Adapter, DiscoveryResult
from assetdeck.core.adapters.kiro_shared import read_json_object
from assetdeck.core.hashing import hash_dir, hash_file, hash_json_fragment
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework

_FRAMEWORKS = frozenset({Framework.CODEX})

#: Repo-scope AGENTS.md is read by Kiro CLI too (spec §4/§5 context table) —
#: one instance, both tags, mirroring kiro_shared.py's shared-file rule.
_AGENTS_MD_FRAMEWORKS = frozenset({Framework.CODEX, Framework.KIRO_CLI})

_CONTEXT_NAMES = ("AGENTS.md", "AGENTS.override.md")

_TRUST_GATE_WARNING = (
    "codex trust-gates project .codex/ files and hash-trusts hooks — "
    "expect a re-trust prompt")


class CodexAdapter(Adapter):
    framework = Framework.CODEX
    repo_markers = (".codex", ".agents", "AGENTS.md")
    emits = _FRAMEWORKS

    def __init__(self, home: Path | None = None) -> None:
        self._home = home or Path.home()

    def global_roots(self) -> tuple[Path, ...]:
        return (self._home / ".codex", self._home / ".agents")

    def _instance(self, kind: AssetKind, name: str, container: Container,
                  path: Path, content_hash: str,
                  frameworks: frozenset = _FRAMEWORKS) -> AssetInstance:
        return AssetInstance(kind=kind, name=name, container=container,
                             frameworks=frameworks, path=path,
                             content_hash=content_hash)

    def discover(self, container: Container) -> DiscoveryResult:
        result = DiscoveryResult()
        if container.is_global:
            seen = self._discover_skill_dir(
                self._home / ".agents" / "skills", container, result, seen=set())
            self._discover_skill_dir(
                self._home / ".codex" / "skills", container, result,
                seen=seen)
            self._discover_md_files(
                self._home / ".codex" / "prompts", AssetKind.COMMAND,
                container, result)
            self._discover_context(self._home / ".codex", container, result)
            self._discover_mcp(self._home / ".codex" / "config.toml", container, result)
            self._discover_toml_agents(self._home / ".codex" / "agents", container, result)
            self._discover_hooks(self._home / ".codex" / "hooks.json", container, result)
        else:
            self._discover_skill_dir(
                container.repo_path / ".agents" / "skills", container, result,
                seen=set())
            self._discover_context(container.repo_path, container, result)
            self._discover_mcp(container.repo_path / ".codex" / "config.toml", container, result)
            self._discover_toml_agents(container.repo_path / ".codex" / "agents", container, result)
            self._discover_hooks(container.repo_path / ".codex" / "hooks.json", container, result)
        return result

    def _discover_skill_dir(self, skills_dir: Path, container: Container,
                            result: DiscoveryResult, seen: set[str]) -> set[str]:
        if not skills_dir.is_dir():
            return seen
        try:
            entries = sorted(skills_dir.iterdir(), key=lambda p: p.name)
        except OSError as e:
            result.notices.append(f"{skills_dir}: unreadable ({e}) — skipped")
            return seen
        for entry in entries:
            try:
                if not entry.is_dir():
                    continue
                if not (entry / "SKILL.md").is_file():
                    result.notices.append(
                        f"{entry}: skill folder without SKILL.md — skipped")
                    continue
                if entry.name in seen:
                    result.notices.append(
                        f"{entry}: legacy copy shadowed by .agents/skills — skipped")
                    continue
                seen.add(entry.name)
                result.instances.append(self._instance(
                    AssetKind.SKILL, entry.name, container, entry,
                    hash_dir(entry)))
            except OSError as e:
                result.notices.append(f"{entry}: unreadable ({e}) — skipped")
        return seen

    def _discover_md_files(self, root: Path, kind: AssetKind,
                           container: Container, result: DiscoveryResult) -> None:
        if not root.is_dir():
            return
        try:
            files = sorted(root.glob("*.md"), key=lambda p: p.name)
        except OSError as e:
            result.notices.append(f"{root}: unreadable ({e}) — skipped")
            return
        for f in files:
            try:
                result.instances.append(self._instance(
                    kind, f.stem, container, f, hash_file(f)))
            except OSError as e:
                result.notices.append(f"{f}: unreadable ({e}) — skipped")

    def _discover_context(self, root: Path, container: Container,
                          result: DiscoveryResult) -> None:
        for name in _CONTEXT_NAMES:
            path = root / name
            frameworks = _FRAMEWORKS
            if name == "AGENTS.md" and not container.is_global:
                frameworks = _AGENTS_MD_FRAMEWORKS
            try:
                if path.is_file():
                    result.instances.append(self._instance(
                        AssetKind.CONTEXT, name, container, path,
                        hash_file(path), frameworks=frameworks))
            except OSError as e:
                result.notices.append(f"{path}: unreadable ({e}) — skipped")

    def _read_toml(self, path: Path, result: DiscoveryResult) -> dict | None:
        if not path.is_file():
            return None
        try:
            return tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
            result.notices.append(f"{path}: unreadable ({e}) — skipped")
            return None

    def _discover_mcp(self, config_path: Path, container: Container,
                      result: DiscoveryResult) -> None:
        data = self._read_toml(config_path, result)
        if data is None:
            return
        servers = data.get("mcp_servers")
        if not isinstance(servers, dict):
            return
        for server_id, cfg in sorted(servers.items()):
            result.instances.append(self._instance(
                AssetKind.MCP_SERVER, server_id, container, config_path,
                hash_json_fragment(cfg)))

    def _discover_toml_agents(self, agents_dir: Path, container: Container,
                              result: DiscoveryResult) -> None:
        if not agents_dir.is_dir():
            return
        try:
            files = sorted(agents_dir.glob("*.toml"), key=lambda p: p.name)
        except OSError as e:
            result.notices.append(f"{agents_dir}: unreadable ({e}) — skipped")
            return
        for f in files:
            data = self._read_toml(f, result)
            if data is None:
                continue
            result.instances.append(self._instance(
                AssetKind.AGENT, f.stem, container, f, hash_json_fragment(data)))

    def _discover_hooks(self, hooks_path: Path, container: Container,
                        result: DiscoveryResult) -> None:
        data = read_json_object(hooks_path, result)
        if data is None:
            return
        for event, entries in sorted(data.items()):
            if not isinstance(entries, list):
                continue
            for i, entry in enumerate(entries):
                result.instances.append(self._instance(
                    AssetKind.HOOK, f"{hooks_path.name}:{event}[{i}]", container,
                    hooks_path, hash_json_fragment(entry)))

    def dest_path(self, kind: AssetKind, name: str,
                  container: Container) -> Path | None:
        if container.is_global:
            agents_skills = self._home / ".agents" / "skills"
            codex = self._home / ".codex"
            ctx_root = codex
        else:
            agents_skills = container.repo_path / ".agents" / "skills"
            codex = container.repo_path / ".codex"
            ctx_root = container.repo_path
        if kind is AssetKind.SKILL:
            return agents_skills / name
        if kind is AssetKind.AGENT:
            return codex / "agents" / f"{name}.toml"
        if kind is AssetKind.COMMAND and container.is_global:
            return codex / "prompts" / f"{name}.md"
        if kind is AssetKind.CONTEXT:
            if name in _CONTEXT_NAMES:
                return ctx_root / name
            # nested asset roots (scanner subpath prefix): repo scope only —
            # the global scope has no subdirectory structure to preserve
            if (not container.is_global and "/" in name
                    and name.rsplit("/", 1)[1] in _CONTEXT_NAMES):
                return container.repo_path / name
        return None

    def config_path(self, kind: AssetKind, container: Container) -> Path | None:
        if kind is AssetKind.MCP_SERVER:
            root = self._home if container.is_global else container.repo_path
            return root / ".codex" / "config.toml"
        if kind is AssetKind.HOOK:
            root = self._home if container.is_global else container.repo_path
            return root / ".codex" / "hooks.json"
        return None

    def dest_warnings(self, kind: AssetKind, dest_path: Path,
                      container: Container) -> list[str]:
        # hash-trust applies to hooks.json regardless of scope; project-level
        # trust-gating of .codex/ only bites repo containers (spec CLAUDE.md
        # gotchas: "Codex hash-trusts hooks and trust-gates project-level
        # .codex/").
        if dest_path.name == "hooks.json":
            return [_TRUST_GATE_WARNING]
        if not container.is_global and ".codex" in dest_path.parts:
            return [_TRUST_GATE_WARNING]
        return []
