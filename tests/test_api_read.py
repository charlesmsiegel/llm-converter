"""Task 2: read-side web API. The web layer is DUMB (CLAUDE.md invariant) —
these tests assert response *shapes*, not re-derive core logic."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from assetdeck.core.provenance import container_key
from assetdeck.core.model import Container
from assetdeck.core.settings import Settings, save_settings
from assetdeck.web.api import create_app


@pytest.fixture
def polyglot(tmp_path: Path):
    """One repo carrying a claude skill, a shared kiro skill, and a codex
    context file — plus a scan root pointing at a directory that doesn't
    exist, so the "notices surfaced" behavior has something to surface."""
    home = tmp_path / "home"
    code_root = tmp_path / "code"
    repo = code_root / "myrepo"
    (repo / ".git").mkdir(parents=True)

    skill = repo / ".claude" / "skills" / "my-skill"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: my-skill\ndescription: does things\n---\nInstructions.\n")
    (skill / "references").mkdir()
    (skill / "references" / "ref.md").write_text("extra\n")

    kshared = repo / ".kiro" / "skills" / "shared-skill"
    kshared.mkdir(parents=True)
    (kshared / "SKILL.md").write_text(
        "---\nname: shared-skill\ndescription: d\n---\nShared.\n")

    (repo / "AGENTS.md").write_text("# myrepo\n")

    empty_repo = code_root / "dst-repo"
    (empty_repo / ".git").mkdir(parents=True)

    missing_root = tmp_path / "does-not-exist"
    save_settings(Settings(roots=[code_root, missing_root]), home=home)
    return {"home": home, "repo": repo, "code_root": code_root, "empty_repo": empty_repo}


@pytest.fixture
def client(polyglot):
    app = create_app(home=polyglot["home"])
    # base_url must resolve to a host TrustedHostMiddleware allows
    # (127.0.0.1/localhost) — the default "testserver" would 400 every
    # request in this file.
    return TestClient(app, base_url="http://localhost")


def test_state_shapes(client, polyglot):
    resp = client.get("/api/state")
    assert resp.status_code == 200
    body = resp.json()
    assert body["roots"] == [
        polyglot["code_root"].as_posix(), (polyglot["home"].parent / "does-not-exist").as_posix()]

    by_container = {loc["container"]: loc for loc in body["locations"]}
    # the global scope is split into one location per framework
    assert "global" not in by_container
    for fw in ("claude", "kiro-ide", "kiro-cli", "codex"):
        assert f"global:{fw}" in by_container
    gclaude = by_container["global:claude"]
    assert gclaude["scan_container"] == "global"
    assert gclaude["framework"] == "claude"
    assert gclaude["label"] == "global · claude"
    assert gclaude["path"] == "~/.claude"
    assert gclaude["frameworks"] == ["claude"]
    assert by_container["global:kiro-cli"]["path"] == "~/.kiro"
    assert by_container["global:codex"]["path"] == "~/.codex, ~/.agents"

    repo_key = container_key(Container.repo(polyglot["repo"]))
    assert repo_key in by_container
    repo_loc = by_container[repo_key]
    assert repo_loc["label"] == "myrepo"
    assert repo_loc["scan_container"] == repo_key
    assert repo_loc["framework"] is None
    assert repo_loc["path"] == polyglot["repo"].as_posix()
    assert set(repo_loc["frameworks"]) == {"claude", "kiro-ide", "kiro-cli", "codex"}


def test_state_lists_asset_less_repo_as_a_destination(client, polyglot):
    """A repo containing only .git (no assets) must still appear as a
    location so the GUI can target it as a copy/translate destination —
    the CLI's `cp --to <path>` already supports this."""
    resp = client.get("/api/state")
    assert resp.status_code == 200
    body = resp.json()
    by_container = {loc["container"]: loc for loc in body["locations"]}

    empty_key = container_key(Container.repo(polyglot["empty_repo"]))
    assert empty_key in by_container
    empty_loc = by_container[empty_key]
    assert empty_loc["label"] == "dst-repo"
    assert empty_loc["frameworks"] == []


def test_inventory_shapes_and_notices(client, polyglot):
    resp = client.get("/api/inventory")
    assert resp.status_code == 200
    body = resp.json()
    names = {i["name"] for i in body["instances"]}
    assert {"my-skill", "shared-skill", "AGENTS.md"} <= names

    my_skill = next(i for i in body["instances"] if i["name"] == "my-skill")
    assert my_skill.keys() == {
        "container", "label", "frameworks", "kind", "name", "subpath",
        "hash", "path"}
    assert my_skill["subpath"] == ""
    assert my_skill["kind"] == "skill"
    assert my_skill["frameworks"] == ["claude"]
    assert my_skill["label"] == "myrepo"

    assert any("does-not-exist" in n for n in body["notices"])


def test_status_shapes(client):
    resp = client.get("/api/status")
    assert resp.status_code == 200
    body = resp.json()
    groups = {g["name"]: g for g in body["groups"]}
    assert "my-skill" in groups
    g = groups["my-skill"]
    assert g["kind"] == "skill"
    assert g["in_sync"] is True
    (inst,) = g["instances"]
    assert inst.keys() == {
        "container", "label", "badge", "deployed_at", "hash", "frameworks"}
    assert inst["badge"] == "untracked"
    assert inst["deployed_at"] is None
    assert inst["frameworks"] == ["claude"]


def test_asset_detail_skill_with_export_preview(client, polyglot):
    repo_key = container_key(Container.repo(polyglot["repo"]))
    resp = client.get("/api/asset", params={
        "container": repo_key, "kind": "skill", "name": "my-skill",
        "framework": "claude"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["content"] is None
    assert body["is_dir"] is True
    assert set(body["files"]) == {"SKILL.md", "references/ref.md"}
    assert body["history"] == []

    preview = body["export_preview"]
    assert "claude" not in preview
    assert set(preview.keys()) == {"kiro-ide", "kiro-cli", "codex"}
    for fw in ("kiro-ide", "kiro-cli", "codex"):
        entry = preview[fw]
        assert entry.keys() == {"ok", "files", "notes", "error"}
        assert entry["ok"] is True
        assert entry["files"]
        assert entry["error"] is None

    # export_preview must be a dry run: nothing written to disk anywhere.
    assert not (polyglot["repo"] / ".kiro").exists() or not any(
        (polyglot["repo"] / ".kiro" / "skills" / "my-skill").glob("*"))


def test_asset_detail_404_unknown_asset(client, polyglot):
    repo_key = container_key(Container.repo(polyglot["repo"]))
    resp = client.get("/api/asset", params={
        "container": repo_key, "kind": "skill", "name": "does-not-exist"})
    assert resp.status_code == 404


def test_asset_detail_400_bad_enum(client, polyglot):
    repo_key = container_key(Container.repo(polyglot["repo"]))
    resp = client.get("/api/asset", params={
        "container": repo_key, "kind": "not-a-kind", "name": "my-skill"})
    assert resp.status_code == 400


def test_untrusted_host_rejected(client):
    """TrustedHostMiddleware guards against DNS-rebinding-style requests
    that reach the localhost-only server with a spoofed Host header."""
    resp = client.get("/api/state", headers={"host": "evil.example"})
    assert resp.status_code == 400


def test_static_serving(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    assert "<title>assetdeck</title>" in resp.text

    resp = client.get("/static/app.js")
    assert resp.status_code == 200
    assert "javascript" in resp.headers["content-type"]

    resp = client.get("/static/style.css")
    assert resp.status_code == 200
    assert "css" in resp.headers["content-type"]


def test_inventory_serializes_nested_subpath(tmp_path):
    home = tmp_path / "home"
    repo = tmp_path / "code" / "myrepo"
    (repo / ".git").mkdir(parents=True)
    (repo / "frontend").mkdir()
    (repo / "frontend" / "AGENTS.md").write_text("# nested\n")
    save_settings(Settings(roots=[tmp_path / "code"]), home=home)

    client = TestClient(create_app(home=home), base_url="http://localhost")
    body = client.get("/api/inventory").json()
    (inst,) = body["instances"]
    assert inst["name"] == "frontend/AGENTS.md"
    assert inst["subpath"] == "frontend"
    assert inst["label"] == "myrepo"
    assert inst["container"] == repo.resolve().as_posix()
    assert set(inst["frameworks"]) == {"codex", "kiro-cli"}
