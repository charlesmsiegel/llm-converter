import pytest

from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.transfer import TransferError, build_plan


def skill_instance(repo_path):
    skill = repo_path / ".claude" / "skills" / "my-skill"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: my-skill\ndescription: d\n---\nX.\n")
    return AssetInstance(
        kind=AssetKind.SKILL, name="my-skill", container=Container.repo(repo_path),
        frameworks=frozenset({Framework.CLAUDE}), path=skill.resolve(),
        content_hash="h")


def test_copy_plan_to_fresh_repo(tmp_path):
    src = skill_instance(tmp_path / "a")
    dest_repo = tmp_path / "b"
    (dest_repo / ".git").mkdir(parents=True)
    plan = build_plan(src, Container.repo(dest_repo))
    (action,) = plan.actions
    assert action.op == "create"
    assert action.is_dir
    assert action.dest_path == dest_repo.resolve() / ".claude" / "skills" / "my-skill"
    assert plan.warnings == []
    assert plan.dest_identity.startswith(dest_repo.resolve().as_posix())


def test_overwrite_and_no_git_warnings(tmp_path):
    src = skill_instance(tmp_path / "a")
    dest_repo = tmp_path / "b"  # no .git
    existing = dest_repo / ".claude" / "skills" / "my-skill"
    existing.mkdir(parents=True)
    (existing / "SKILL.md").write_text("old\n")
    plan = build_plan(src, Container.repo(dest_repo))
    (action,) = plan.actions
    assert action.op == "overwrite"
    assert any("version control" in w for w in plan.warnings)
    assert any("overwritten" in w for w in plan.warnings)


def test_global_dest_warns(tmp_path):
    src = skill_instance(tmp_path / "a")
    plan = build_plan(src, Container.global_scope(), home=tmp_path / "home")
    assert any("version control" in w for w in plan.warnings)
    assert plan.actions[0].dest_path == tmp_path / "home" / ".claude" / "skills" / "my-skill"


def test_dest_framework_matching_source_allowed(tmp_path):
    src = skill_instance(tmp_path / "a")
    plan = build_plan(src, Container.global_scope(), home=tmp_path / "home",
                      dest_framework=Framework.CLAUDE)
    assert plan.actions[0].dest_path == tmp_path / "home" / ".claude" / "skills" / "my-skill"


def test_dest_framework_mismatch_refused_before_any_path_work(tmp_path):
    src = skill_instance(tmp_path / "a")  # claude-only
    with pytest.raises(TransferError, match="use translate"):
        build_plan(src, Container.global_scope(), home=tmp_path / "home",
                   dest_framework=Framework.KIRO_CLI)


def test_same_location_refused(tmp_path):
    src = skill_instance(tmp_path / "a")
    with pytest.raises(TransferError, match="same"):
        build_plan(src, Container.repo(tmp_path / "a"))


def test_config_embedded_refused(tmp_path):
    hook = AssetInstance(
        kind=AssetKind.HOOK, name="settings.json:Stop[0]",
        container=Container.repo(tmp_path / "a"),
        frameworks=frozenset({Framework.CLAUDE}),
        path=tmp_path / "a" / ".claude" / "settings.json", content_hash="h")
    with pytest.raises(TransferError, match="Plan 4"):
        build_plan(hook, Container.repo(tmp_path / "b"))


def test_move_plan_warns_source_removed(tmp_path):
    src = skill_instance(tmp_path / "a")
    dest_repo = tmp_path / "b"
    (dest_repo / ".git").mkdir(parents=True)
    plan = build_plan(src, Container.repo(dest_repo), move=True)
    assert any("will be removed" in w for w in plan.warnings)


def test_overlapping_source_and_destination_refused(tmp_path):
    src = skill_instance(tmp_path / "a")
    nested_repo = src.path / "nested-repo"
    nested_repo.mkdir(parents=True)
    with pytest.raises(TransferError, match="overlap"):
        build_plan(src, Container.repo(nested_repo))


def test_kiro_dialects_do_not_cross(tmp_path):
    ide_agent_file = tmp_path / "a" / ".kiro" / "agents" / "deploy.md"
    ide_agent_file.parent.mkdir(parents=True)
    ide_agent_file.write_text("---\nname: deploy\n---\nD.\n")
    ide_agent = AssetInstance(
        kind=AssetKind.AGENT, name="deploy", container=Container.repo(tmp_path / "a"),
        frameworks=frozenset({Framework.KIRO_IDE}), path=ide_agent_file.resolve(),
        content_hash="h")
    plan = build_plan(ide_agent, Container.repo(tmp_path / "b"))
    assert plan.actions[0].dest_path.name == "deploy.md"  # NOT deploy.json


def agents_md_instance(repo_path):
    """Repo AGENTS.md as the scanner now tags it: codex + kiro-cli."""
    repo_path.mkdir(parents=True, exist_ok=True)
    path = repo_path / "AGENTS.md"
    path.write_text("# shared\n")
    return AssetInstance(
        kind=AssetKind.CONTEXT, name="AGENTS.md",
        container=Container.repo(repo_path),
        frameworks=frozenset({Framework.CODEX, Framework.KIRO_CLI}),
        path=path.resolve(), content_hash="h")


def test_dual_tagged_agents_md_copies_via_codex_adapter(tmp_path):
    """No adapter emits exactly {codex, kiro-cli}; build_plan must fall back
    to the subset adapter that owns the file (CodexAdapter)."""
    src = agents_md_instance(tmp_path / "a")
    dest_repo = tmp_path / "b"
    (dest_repo / ".git").mkdir(parents=True)
    plan = build_plan(src, Container.repo(dest_repo))
    (action,) = plan.actions
    assert action.dest_path == dest_repo.resolve() / "AGENTS.md"


def test_dual_tagged_agents_md_to_kiro_cli_global_slice_refused(tmp_path):
    """The kiro-cli pin passes the tag check, but kiro-cli has no global
    AGENTS.md home — the plan must refuse rather than land the file in
    another framework's paths (~/.codex)."""
    src = agents_md_instance(tmp_path / "a")
    with pytest.raises(TransferError, match="not file-shaped"):
        build_plan(src, Container.global_scope(), home=tmp_path / "home",
                   dest_framework=Framework.KIRO_CLI)


def test_dual_tagged_agents_md_to_codex_global_slice_allowed(tmp_path):
    src = agents_md_instance(tmp_path / "a")
    plan = build_plan(src, Container.global_scope(), home=tmp_path / "home",
                      dest_framework=Framework.CODEX)
    assert plan.actions[0].dest_path == (
        tmp_path / "home" / ".codex" / "AGENTS.md")


def test_nested_context_copy_preserves_in_repo_location(tmp_path):
    """A nested asset (scanner subpath prefix) lands at the same relative
    spot in the destination repo."""
    src_repo = tmp_path / "a"
    nested = src_repo / "frontend"
    nested.mkdir(parents=True)
    path = nested / "AGENTS.md"
    path.write_text("# frontend\n")
    src = AssetInstance(
        kind=AssetKind.CONTEXT, name="frontend/AGENTS.md",
        container=Container.repo(src_repo),
        frameworks=frozenset({Framework.CODEX, Framework.KIRO_CLI}),
        path=path.resolve(), content_hash="h", subpath="frontend")
    dest_repo = tmp_path / "b"
    (dest_repo / ".git").mkdir(parents=True)
    plan = build_plan(src, Container.repo(dest_repo))
    assert plan.actions[0].dest_path == (
        dest_repo.resolve() / "frontend" / "AGENTS.md")
