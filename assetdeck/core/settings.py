"""assetdeck's own config: scan roots and UI preferences."""
from __future__ import annotations

import json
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
        return Settings(
            roots=[Path(r) for r in data.get("roots", [])],
            port=int(data.get("port", 8437)),
        )
    except (json.JSONDecodeError, TypeError, ValueError) as e:
        raise SettingsError(f"{path}: {e}") from e


def save_settings(settings: Settings, home: Path | None = None) -> None:
    path = settings_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"roots": [str(r) for r in settings.roots], "port": settings.port}
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
