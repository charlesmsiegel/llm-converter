"""Task 3: mutation web API — plan-then-execute over two calls, token-bound
confirm. Web layer is DUMB (CLAUDE.md invariant): these tests assert
response shapes and the write/no-write boundary, not re-derive core logic."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from assetdeck.core.model import Container
from assetdeck.core.provenance import container_key
from assetdeck.core.settings import Settings, save_settings
from assetdeck.web.api import create_app


@pytest.fixture
def repos(tmp_path: Path):
    """A src-repo (under version control) carrying a claude skill and a
    claude command, and a dst-repo with NO .git (so plan warnings have
    something to surface) as the transfer/translate target."""
    home = tmp_path / "home"
    code_root = tmp_path / "code"
    src = code_root / "src-repo"
    dst = code_root / "dst-repo"

    skill = src / ".claude" / "skills" / "port-me"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: port-me\ndescription: d\n---\nP.\n")
    cmd = src / ".claude" / "commands"
    cmd.mkdir(parents=True)
    (cmd / "fix-issue.md").write_text("---\ndescription: d\n---\nFix $ARGUMENTS.\n")
    (src / ".git").mkdir()
    dst.mkdir(parents=True)

    save_settings(Settings(roots=[code_root]), home=home)
    return {"home": home, "src": src, "dst": dst, "code_root": code_root}


@pytest.fixture
def client(repos):
    app = create_app(home=repos["home"])
    # base_url must resolve to a host TrustedHostMiddleware allows
    # (127.0.0.1/localhost) — the default "testserver" would 400 every
    # request in this file.
    return TestClient(app, base_url="http://localhost")


def _sel(container_key_, kind, name, framework="claude"):
    return {"container": container_key_, "kind": kind, "name": name,
            "framework": framework}


def test_plan_copy_returns_warnings(client, repos):
    src_key = container_key(Container.repo(repos["src"]))
    dst_key = container_key(Container.repo(repos["dst"]))
    resp = client.post("/api/plan", json={
        "op": "copy", "source": _sel(src_key, "skill", "port-me"),
        "dest_container": dst_key, "target_framework": None})
    assert resp.status_code == 200
    body = resp.json()
    assert body["error"] is None
    assert body["token"]
    assert body["actions"][0]["op"] == "create"
    assert any("version control" in w for w in body["warnings"])
    # nothing written by a plan call, ever
    assert not (repos["dst"] / ".claude").exists()


def test_execute_with_matching_token_writes_and_records_provenance(client, repos):
    src_key = container_key(Container.repo(repos["src"]))
    dst_key = container_key(Container.repo(repos["dst"]))
    plan_body = {
        "op": "copy", "source": _sel(src_key, "skill", "port-me"),
        "dest_container": dst_key, "target_framework": None}
    token = client.post("/api/plan", json=plan_body).json()["token"]

    resp = client.post("/api/execute", json={
        **plan_body, "token": token, "confirm": True})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True
    assert body["performed"]
    assert (repos["dst"] / ".claude" / "skills" / "port-me" / "SKILL.md").is_file()

    status = client.get("/api/status").json()
    group = next(g for g in status["groups"] if g["name"] == "port-me")
    dst_inst = next(i for i in group["instances"] if i["container"] == dst_key)
    assert dst_inst["badge"] == "unchanged"


def test_execute_token_mismatch_409_without_writes(client, repos):
    src_key = container_key(Container.repo(repos["src"]))
    dst_key = container_key(Container.repo(repos["dst"]))
    plan_body = {
        "op": "copy", "source": _sel(src_key, "skill", "port-me"),
        "dest_container": dst_key, "target_framework": None}
    client.post("/api/plan", json=plan_body)  # token not reused on purpose

    resp = client.post("/api/execute", json={
        **plan_body, "token": "0" * 64, "confirm": True})
    assert resp.status_code == 409
    assert "stale" in resp.json()["error"]
    assert not (repos["dst"] / ".claude").exists()


def test_execute_after_on_disk_mutation_409(client, repos):
    # give dst-repo a pre-existing skill so the plan carries a real preimage
    existing = repos["dst"] / ".claude" / "skills" / "port-me"
    existing.mkdir(parents=True)
    (existing / "SKILL.md").write_text("original on disk\n")

    src_key = container_key(Container.repo(repos["src"]))
    dst_key = container_key(Container.repo(repos["dst"]))
    plan_body = {
        "op": "copy", "source": _sel(src_key, "skill", "port-me"),
        "dest_container": dst_key, "target_framework": None}
    token = client.post("/api/plan", json=plan_body).json()["token"]

    # simulate a concurrent edit between plan and execute
    (existing / "SKILL.md").write_text("mutated after plan was built\n")

    resp = client.post("/api/execute", json={
        **plan_body, "token": token, "confirm": True})
    assert resp.status_code == 409
    assert (existing / "SKILL.md").read_text() == "mutated after plan was built\n"


def test_execute_after_source_mutation_409(client, repos):
    """Mirrors test_execute_after_on_disk_mutation_409, but mutates the
    SOURCE file (not the dest preimage) between plan and execute — the
    token now binds source.content_hash, so this must also refuse with
    409 and leave the destination untouched."""
    src_key = container_key(Container.repo(repos["src"]))
    dst_key = container_key(Container.repo(repos["dst"]))
    plan_body = {
        "op": "copy", "source": _sel(src_key, "skill", "port-me"),
        "dest_container": dst_key, "target_framework": None}
    token = client.post("/api/plan", json=plan_body).json()["token"]

    # simulate a concurrent edit of the SOURCE between plan and execute
    skill_file = repos["src"] / ".claude" / "skills" / "port-me" / "SKILL.md"
    skill_file.write_text(
        "---\nname: port-me\ndescription: d\n---\nmutated source.\n")

    resp = client.post("/api/execute", json={
        **plan_body, "token": token, "confirm": True})
    assert resp.status_code == 409
    assert not (repos["dst"] / ".claude").exists()


def test_execute_write_failure_maps_to_500_not_409(client, repos, monkeypatch):
    """A non-staleness execution failure (e.g. disk full, ROLLBACK
    INCOMPLETE) must NOT be reported as 409 "stale" — that implies rebuilding
    the plan would help, which is false for a real write error. It must
    surface as 500 with the actual error string."""
    src_key = container_key(Container.repo(repos["src"]))
    dst_key = container_key(Container.repo(repos["dst"]))
    plan_body = {
        "op": "copy", "source": _sel(src_key, "skill", "port-me"),
        "dest_container": dst_key, "target_framework": None}
    token = client.post("/api/plan", json=plan_body).json()["token"]

    import shutil

    def explode(src_arg, dst_arg, **kw):
        raise OSError("disk full")

    monkeypatch.setattr(shutil, "copytree", explode)

    resp = client.post("/api/execute", json={
        **plan_body, "token": token, "confirm": True})
    assert resp.status_code == 500
    assert "disk full" in resp.json()["error"]


def test_translate_end_to_end_with_notes(client, repos):
    src_key = container_key(Container.repo(repos["src"]))
    dst_key = container_key(Container.repo(repos["dst"]))
    plan_body = {
        "op": "translate", "source": _sel(src_key, "command", "fix-issue"),
        "dest_container": dst_key, "target_framework": "codex"}
    plan_resp = client.post("/api/plan", json=plan_body)
    assert plan_resp.status_code == 200
    plan = plan_resp.json()
    assert plan["files"]
    assert any("kind-change" in n for n in plan["notes"])

    resp = client.post("/api/execute", json={
        **plan_body, "token": plan["token"], "confirm": True})
    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True
    assert (repos["dst"] / ".agents" / "skills" / "fix-issue" / "SKILL.md").is_file()


def test_copy_to_framework_global_slice_writes_under_home(client, repos):
    """dest_container 'global:<framework>' — the GUI's per-framework global
    entries — lands in that framework's global paths, and the token round
    trips through execute."""
    src_key = container_key(Container.repo(repos["src"]))
    plan_body = {
        "op": "copy", "source": _sel(src_key, "skill", "port-me"),
        "dest_container": "global:claude", "target_framework": None}
    token = client.post("/api/plan", json=plan_body).json()["token"]

    resp = client.post("/api/execute", json={
        **plan_body, "token": token, "confirm": True})
    assert resp.status_code == 200, resp.text
    assert (repos["home"] / ".claude" / "skills" / "port-me" / "SKILL.md").is_file()


def test_copy_to_mismatched_global_slice_refused_400(client, repos):
    src_key = container_key(Container.repo(repos["src"]))
    resp = client.post("/api/plan", json={
        "op": "copy", "source": _sel(src_key, "skill", "port-me"),
        "dest_container": "global:kiro-cli", "target_framework": None})
    assert resp.status_code == 400
    assert "translate" in resp.json()["error"]
    assert not (repos["home"] / ".kiro").exists()


def test_translate_to_mismatched_global_slice_refused_400(client, repos):
    src_key = container_key(Container.repo(repos["src"]))
    resp = client.post("/api/plan", json={
        "op": "translate", "source": _sel(src_key, "command", "fix-issue"),
        "dest_container": "global:codex", "target_framework": "kiro-cli"})
    assert resp.status_code == 400
    assert "codex" in resp.json()["error"]


def test_translate_to_matching_global_slice_ok(client, repos):
    src_key = container_key(Container.repo(repos["src"]))
    resp = client.post("/api/plan", json={
        "op": "translate", "source": _sel(src_key, "command", "fix-issue"),
        "dest_container": "global:codex", "target_framework": "codex"})
    assert resp.status_code == 200
    assert resp.json()["files"]


def test_unknown_global_slice_refused_400(client, repos):
    src_key = container_key(Container.repo(repos["src"]))
    resp = client.post("/api/plan", json={
        "op": "copy", "source": _sel(src_key, "skill", "port-me"),
        "dest_container": "global:not-a-framework", "target_framework": None})
    assert resp.status_code == 400
    assert "unknown global scope" in resp.json()["error"]


def test_adopt_records_deployment(client, repos):
    src_key = container_key(Container.repo(repos["src"]))
    resp = client.post("/api/adopt", json=_sel(src_key, "skill", "port-me"))
    assert resp.status_code == 200
    assert resp.json()["ok"] is True

    status = client.get("/api/status").json()
    group = next(g for g in status["groups"] if g["name"] == "port-me")
    (inst,) = group["instances"]
    assert inst["badge"] == "unchanged"


def test_plan_translate_refusal_400_with_lossy_tag(client, repos):
    src_key = container_key(Container.repo(repos["src"]))
    dst_key = container_key(Container.repo(repos["dst"]))
    resp = client.post("/api/plan", json={
        "op": "translate", "source": _sel(src_key, "command", "fix-issue"),
        "dest_container": dst_key, "target_framework": "kiro-ide"})
    assert resp.status_code == 400
    assert "LOSSY-7" in resp.json()["error"]
