"""OpenAI Codex adapter. Skills live under .agents/skills (cross-tool standard
location) with legacy ~/.codex/skills read-only; prompts are global-only and
deprecated upstream; context is AGENTS.md / AGENTS.override.md.
v1 carry-forwards (spec plan 2 constraints): repo-root .agents/skills only
(no parent-dir walk); no CODEX_HOME override; [hooks]-in-config.toml unread."""
from __future__ import annotations

from pathlib import Path

from assetdeck.core.adapters.base import Adapter, DiscoveryResult
from assetdeck.core.hashing import hash_dir, hash_file
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework

_FRAMEWORKS = frozenset({Framework.CODEX})

_CONTEXT_NAMES = ("AGENTS.md", "AGENTS.override.md")


class CodexAdapter(Adapter):
    framework = Framework.CODEX
    repo_markers = (".codex", ".agents", "AGENTS.md")

    def __init__(self, home: Path | None = None) -> None:
        self._home = home or Path.home()

    def _instance(self, kind: AssetKind, name: str, container: Container,
                  path: Path, content_hash: str) -> AssetInstance:
        return AssetInstance(kind=kind, name=name, container=container,
                             frameworks=_FRAMEWORKS, path=path,
                             content_hash=content_hash)

    def discover(self, container: Container) -> DiscoveryResult:
        result = DiscoveryResult()
        if container.is_global:
            seen = self._discover_skill_dir(
                self._home / ".agents" / "skills", container, result, seen=set())
            self._discover_skill_dir(
                self._home / ".codex" / "skills", container, result,
                seen=seen, legacy=True)
            self._discover_md_files(
                self._home / ".codex" / "prompts", AssetKind.COMMAND,
                container, result)
            self._discover_context(self._home / ".codex", container, result)
        else:
            self._discover_skill_dir(
                container.repo_path / ".agents" / "skills", container, result,
                seen=set())
            self._discover_context(container.repo_path, container, result)
        return result

    def _discover_skill_dir(self, skills_dir: Path, container: Container,
                            result: DiscoveryResult, seen: set[str],
                            legacy: bool = False) -> set[str]:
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
            try:
                if path.is_file():
                    result.instances.append(self._instance(
                        AssetKind.CONTEXT, name, container, path,
                        hash_file(path)))
            except OSError as e:
                result.notices.append(f"{path}: unreadable ({e}) — skipped")
