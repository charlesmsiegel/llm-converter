"""SQLite provenance: what did THIS tool write, and when (spec §4).
Decorates inventory; never trusted over disk. Identity includes the
frameworks set because kind+name alone collides across Kiro dialects."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from assetdeck.core.model import AssetInstance, Container, Framework

_SCHEMA = """
CREATE TABLE IF NOT EXISTS operations (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    action TEXT NOT NULL,
    source TEXT NOT NULL,
    destination TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    warnings TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS deployments (
    identity TEXT PRIMARY KEY,
    content_hash TEXT NOT NULL,
    deployed_at TEXT NOT NULL,
    defunct INTEGER NOT NULL DEFAULT 0
);
"""


def container_key(container: Container) -> str:
    if container.is_global:
        return "global"
    return container.repo_path.as_posix()


def frameworks_key(frameworks: frozenset[Framework]) -> str:
    return "+".join(sorted(f.value for f in frameworks))


def identity_for(container: str, frameworks: str, kind: str, name: str) -> str:
    return f"{container}|{frameworks}|{kind}|{name}"


def instance_identity(inst: AssetInstance) -> str:
    return identity_for(container_key(inst.container),
                        frameworks_key(inst.frameworks),
                        inst.kind.value, inst.name)


@dataclass(frozen=True)
class DeploymentRecord:
    identity: str
    content_hash: str
    deployed_at: str
    defunct: bool


@dataclass(frozen=True)
class OperationRecord:
    ts: str
    action: str
    source: str
    destination: str
    content_hash: str
    warnings: str


def _now(now: datetime | None) -> str:
    return (now or datetime.now(timezone.utc)).isoformat()


class ProvenanceStore:
    def __init__(self, home: Path | None = None) -> None:
        base = (home or Path.home()) / ".assetdeck"
        base.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(base / "assetdeck.db")
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def record_operation(self, action: str, source: str, destination: str,
                         content_hash: str, warnings: list[str],
                         now: datetime | None = None) -> None:
        self._conn.execute(
            "INSERT INTO operations (ts, action, source, destination,"
            " content_hash, warnings) VALUES (?, ?, ?, ?, ?, ?)",
            (_now(now), action, source, destination, content_hash,
             json.dumps(warnings)))
        self._conn.commit()

    def record_deployment(self, identity: str, content_hash: str,
                          now: datetime | None = None) -> None:
        self._conn.execute(
            "INSERT INTO deployments (identity, content_hash, deployed_at,"
            " defunct) VALUES (?, ?, ?, 0)"
            " ON CONFLICT(identity) DO UPDATE SET content_hash=excluded.content_hash,"
            " deployed_at=excluded.deployed_at, defunct=0",
            (identity, content_hash, _now(now)))
        self._conn.commit()

    def deployment(self, identity: str) -> DeploymentRecord | None:
        row = self._conn.execute(
            "SELECT identity, content_hash, deployed_at, defunct"
            " FROM deployments WHERE identity = ?", (identity,)).fetchone()
        if row is None:
            return None
        return DeploymentRecord(row[0], row[1], row[2], bool(row[3]))

    def deployment_identities(self) -> list[str]:
        rows = self._conn.execute(
            "SELECT identity FROM deployments WHERE defunct = 0"
            " ORDER BY identity").fetchall()
        return [r[0] for r in rows]

    def defunct_identities(self) -> list[str]:
        rows = self._conn.execute(
            "SELECT identity FROM deployments WHERE defunct = 1"
            " ORDER BY identity").fetchall()
        return [r[0] for r in rows]

    def mark_defunct(self, identity: str) -> None:
        self._conn.execute(
            "UPDATE deployments SET defunct = 1 WHERE identity = ?", (identity,))
        self._conn.commit()

    def clear_defunct(self, identity: str) -> None:
        self._conn.execute(
            "UPDATE deployments SET defunct = 0 WHERE identity = ?", (identity,))
        self._conn.commit()

    def operations(self, limit: int = 50) -> list[OperationRecord]:
        rows = self._conn.execute(
            "SELECT ts, action, source, destination, content_hash, warnings"
            " FROM operations ORDER BY id LIMIT ?", (limit,)).fetchall()
        return [OperationRecord(*row) for row in rows]

    def close(self) -> None:
        self._conn.close()
