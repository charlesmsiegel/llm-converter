"""Scan-root management endpoints. The web layer is DUMB (CLAUDE.md
invariant) — these tests assert response shapes and that the endpoints
delegate to core settings helpers, not re-derive core logic."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from assetdeck.core.settings import Settings, load_settings, save_settings
from assetdeck.web.api import create_app


@pytest.fixture
def env(tmp_path: Path):
    home = tmp_path / "home"
    code_root = tmp_path / "code"
    repo = code_root / "myrepo"
    (repo / ".git").mkdir(parents=True)
    skill = repo / ".claude" / "skills" / "my-skill"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: my-skill\ndescription: d\n---\nX.\n")
    save_settings(Settings(roots=[]), home=home)
    return {"home": home, "code_root": code_root}


@pytest.fixture
def client(env):
    app = create_app(home=env["home"])
    # base_url must resolve to a host TrustedHostMiddleware allows.
    return TestClient(app, base_url="http://localhost")


def test_add_root_persists_and_feeds_the_scan(client, env):
    resp = client.post("/api/roots", json={"path": str(env["code_root"])})
    assert resp.status_code == 200
    assert resp.json()["roots"] == [env["code_root"].resolve().as_posix()]
    assert load_settings(home=env["home"]).roots == [env["code_root"].resolve()]

    state = client.get("/api/state").json()
    assert state["roots"] == [env["code_root"].resolve().as_posix()]
    inv = client.get("/api/inventory").json()
    assert any(i["name"] == "my-skill" for i in inv["instances"])


def test_add_root_rejects_missing_directory(client, env):
    resp = client.post(
        "/api/roots", json={"path": str(env["home"].parent / "nope")})
    assert resp.status_code == 400
    assert "not a directory" in resp.json()["error"]
    assert load_settings(home=env["home"]).roots == []


def test_add_root_requires_path(client):
    assert client.post("/api/roots", json={}).status_code == 400
    assert client.post("/api/roots", json={"path": 3}).status_code == 400


def test_add_root_is_idempotent(client, env):
    body = {"path": str(env["code_root"])}
    assert client.post("/api/roots", json=body).status_code == 200
    resp = client.post("/api/roots", json=body)
    assert resp.status_code == 200
    assert resp.json()["roots"] == [env["code_root"].resolve().as_posix()]


def test_remove_root_accepts_served_string(client, env):
    client.post("/api/roots", json={"path": str(env["code_root"])})
    served = client.get("/api/state").json()["roots"][0]
    resp = client.post("/api/roots/remove", json={"path": served})
    assert resp.status_code == 200
    assert resp.json()["roots"] == []
    assert load_settings(home=env["home"]).roots == []


def test_remove_root_of_deleted_directory_still_works(client, env, tmp_path):
    doomed = tmp_path / "doomed"
    doomed.mkdir()
    client.post("/api/roots", json={"path": str(doomed)})
    served = client.get("/api/state").json()["roots"][0]
    doomed.rmdir()
    resp = client.post("/api/roots/remove", json={"path": served})
    assert resp.status_code == 200
    assert load_settings(home=env["home"]).roots == []


def test_remove_unknown_root_is_404(client, env):
    resp = client.post(
        "/api/roots/remove", json={"path": str(env["code_root"])})
    assert resp.status_code == 404
    assert client.post("/api/roots/remove", json={}).status_code == 400
