"""assetdeck's own config: scan roots and UI preferences."""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


class SettingsError(ValueError):
    pass


@dataclass
class Settings:
    roots: list[Path] = field(default_factory=list)
    port: int = 8437


def settings_path(home: Path | None = None) -> Path:
    return (home or Path.home()) / ".assetdeck" / "config.json"


def load_settings(home: Path | None = None) -> Settings:
    path = settings_path(home)
    if not path.is_file():
        return Settings()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise SettingsError(f"{path}: expected a JSON object")
        roots = data.get("roots", [])
        if not isinstance(roots, list) or not all(isinstance(r, str) for r in roots):
            raise SettingsError(f"{path}: 'roots' must be a list of strings")
        port = data.get("port", 8437)
        if not isinstance(port, int) or isinstance(port, bool):
            raise SettingsError(f"{path}: 'port' must be an integer")
        return Settings(roots=[Path(r) for r in roots], port=port)
    except (OSError, json.JSONDecodeError) as e:
        raise SettingsError(f"{path}: {e}") from e


def add_root(root: Path, home: Path | None = None, *,
             must_exist: bool = False) -> Settings:
    """Resolve and append a scan root; idempotent if already configured.
    must_exist rejects paths that aren't directories — the web UI wants
    typo protection, while the CLI keeps its historical tolerance (a root
    may be created after it's configured; the scanner surfaces missing
    roots as notices either way)."""
    root = root.resolve()
    if must_exist and not root.is_dir():
        raise SettingsError(f"{root}: not a directory")
    settings = load_settings(home=home)
    if root not in settings.roots:
        settings.roots.append(root)
        save_settings(settings, home=home)
    return settings


def remove_root(root: Path, home: Path | None = None) -> Settings:
    """Remove a configured scan root. Matches by raw Path equality or by
    POSIX string — no resolve(), so an entry is removable by exactly the
    string the tool itself serves (/api/state, `assetdeck roots`) even if
    the underlying directory no longer exists."""
    settings = load_settings(home=home)
    keep = [r for r in settings.roots
            if r != root and r.as_posix() != root.as_posix()]
    if len(keep) == len(settings.roots):
        raise SettingsError(f"{root}: not a configured root")
    settings.roots = keep
    save_settings(settings, home=home)
    return settings


def save_settings(settings: Settings, home: Path | None = None) -> None:
    """Write via a temp file in the same directory + os.replace, so a crash
    or failed replace never leaves config.json truncated or half-written —
    the old file (if any) survives untouched until the swap succeeds."""
    path = settings_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"roots": [str(r) for r in settings.roots], "port": settings.port}
    text = json.dumps(data, indent=2)
    fd, tmp_name = tempfile.mkstemp(
        dir=path.parent, prefix=".config-", suffix=".json.tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
