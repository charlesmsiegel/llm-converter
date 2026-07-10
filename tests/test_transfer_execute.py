import sqlite3

from assetdeck.core.hashing import hash_dir
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.provenance import ProvenanceStore
from assetdeck.core.transfer import build_plan, execute_plan


def skill_instance(repo_path):
    """Duplicated from test_transfer_plan.py — test modules aren't importable
    from each other under pytest's default import mode."""
    skill = repo_path / ".claude" / "skills" / "my-skill"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: my-skill\ndescription: d\n---\nX.\n")
    return AssetInstance(
        kind=AssetKind.SKILL, name="my-skill", container=Container.repo(repo_path),
        frameworks=frozenset({Framework.CLAUDE}), path=skill.resolve(),
        content_hash="h")


def test_copy_executes_and_records(tmp_path):
    src = skill_instance(tmp_path / "a")
    dest_repo = tmp_path / "b"
    (dest_repo / ".git").mkdir(parents=True)
    store = ProvenanceStore(home=tmp_path / "home")
    plan = build_plan(src, Container.repo(dest_repo))
    result = execute_plan(plan, store=store)
    assert result.ok, result.error
    dest = dest_repo / ".claude" / "skills" / "my-skill"
    assert (dest / "SKILL.md").is_file()
    assert (tmp_path / "a" / ".claude" / "skills" / "my-skill").exists()  # copy keeps src
    rec = store.deployment(plan.dest_identity)
    assert rec is not None and rec.content_hash == hash_dir(dest)
    ops = store.operations()
    assert [o.action for o in ops] == ["copy"]
    store.close()


def test_move_deletes_source(tmp_path):
    src = skill_instance(tmp_path / "a")
    dest_repo = tmp_path / "b"
    (dest_repo / ".git").mkdir(parents=True)
    plan = build_plan(src, Container.repo(dest_repo), move=True)
    result = execute_plan(plan)
    assert result.ok
    assert not (tmp_path / "a" / ".claude" / "skills" / "my-skill").exists()
    assert (dest_repo / ".claude" / "skills" / "my-skill" / "SKILL.md").is_file()


def test_overwrite_replaces_content(tmp_path):
    src = skill_instance(tmp_path / "a")
    dest_repo = tmp_path / "b"
    old = dest_repo / ".claude" / "skills" / "my-skill"
    old.mkdir(parents=True)
    (old / "SKILL.md").write_text("old content\n")
    (old / "stale.md").write_text("stale\n")
    plan = build_plan(src, Container.repo(dest_repo))
    result = execute_plan(plan)
    assert result.ok
    assert "old content" not in (old / "SKILL.md").read_text()
    assert not (old / "stale.md").exists()  # replaced wholesale, not merged


def test_failure_rolls_back_overwrite(tmp_path, monkeypatch):
    src = skill_instance(tmp_path / "a")
    dest_repo = tmp_path / "b"
    old = dest_repo / ".claude" / "skills" / "my-skill"
    old.mkdir(parents=True)
    (old / "SKILL.md").write_text("precious original\n")
    plan = build_plan(src, Container.repo(dest_repo))

    import shutil

    real_copytree = shutil.copytree

    def explode(src_arg, dst_arg, **kw):
        if "rollback" in str(dst_arg):
            return real_copytree(src_arg, dst_arg, **kw)
        raise OSError("disk full")

    monkeypatch.setattr(shutil, "copytree", explode)
    result = execute_plan(plan)
    assert not result.ok
    assert (old / "SKILL.md").read_text() == "precious original\n"


def test_failed_move_keeps_source(tmp_path, monkeypatch):
    src = skill_instance(tmp_path / "a")
    dest_repo = tmp_path / "b"
    plan = build_plan(src, Container.repo(dest_repo), move=True)

    import shutil

    def explode(path, **kw):
        raise OSError("locked")

    monkeypatch.setattr(shutil, "rmtree", explode)
    result = execute_plan(plan)
    assert not result.ok
    assert (tmp_path / "a" / ".claude" / "skills" / "my-skill" / "SKILL.md").is_file()
    assert not (dest_repo / ".claude" / "skills" / "my-skill").exists()


def test_failure_rolls_back_nested_overwrite(tmp_path, monkeypatch):
    src = skill_instance(tmp_path / "a")
    dest_repo = tmp_path / "b"
    old = dest_repo / ".claude" / "skills" / "my-skill"
    (old / "scripts" / "deep").mkdir(parents=True)
    (old / "SKILL.md").write_text("precious\n")
    (old / "scripts" / "deep" / "run.py").write_text("print('hi')\n")
    plan = build_plan(src, Container.repo(dest_repo))

    import shutil

    real_copytree = shutil.copytree

    def explode(src_arg, dst_arg, *a, **kw):
        if "rollback" in str(dst_arg):
            return real_copytree(src_arg, dst_arg, *a, **kw)
        raise OSError("disk full")

    monkeypatch.setattr(shutil, "copytree", explode)
    result = execute_plan(plan)
    assert not result.ok
    assert (old / "SKILL.md").read_text() == "precious\n"
    assert (old / "scripts" / "deep" / "run.py").read_text() == "print('hi')\n"


def test_double_fault_returns_result_not_exception(tmp_path, monkeypatch):
    """Main copy fails, then rollback's own restore step fails too. The
    caller must still get an ExecutionResult(ok=False) — never an uncaught
    exception — with both failures reported."""
    src = skill_instance(tmp_path / "a")
    dest_repo = tmp_path / "b"
    old = dest_repo / ".claude" / "skills" / "my-skill"
    old.mkdir(parents=True)
    (old / "SKILL.md").write_text("precious\n")
    plan = build_plan(src, Container.repo(dest_repo))

    import shutil

    real_copytree = shutil.copytree

    def explode_copytree(src_arg, dst_arg, **kw):
        # Backup creation copies into the rollback temp dir and must succeed
        # so there is a backup to restore; the main copy into the real
        # destination is the injected failure.
        if "rollback" in str(dst_arg):
            return real_copytree(src_arg, dst_arg, **kw)
        raise OSError("disk full")

    def explode_copy2(src_arg, dst_arg, **kw):
        # Only reached while rollback restores backed-up files into the
        # original tree; nothing else in the success path uses copy2 for a
        # directory-shaped asset like this one.
        raise OSError("cannot restore during rollback")

    monkeypatch.setattr(shutil, "copytree", explode_copytree)
    monkeypatch.setattr(shutil, "copy2", explode_copy2)

    result = execute_plan(plan)  # must not raise
    assert not result.ok
    assert "disk full" in result.error
    assert "ROLLBACK INCOMPLETE" in result.error


def test_provenance_failure_does_not_fail_transfer(tmp_path, monkeypatch):
    src = skill_instance(tmp_path / "a")
    dest_repo = tmp_path / "b"
    (dest_repo / ".git").mkdir(parents=True)
    store = ProvenanceStore(home=tmp_path / "home")
    plan = build_plan(src, Container.repo(dest_repo))

    def explode(self, *a, **kw):
        raise sqlite3.OperationalError("locked")

    monkeypatch.setattr(ProvenanceStore, "record_operation", explode)
    result = execute_plan(plan, store=store)
    assert result.ok
    dest = dest_repo / ".claude" / "skills" / "my-skill"
    assert (dest / "SKILL.md").is_file()
    assert any("provenance not recorded" in line for line in result.performed)
    store.close()


def test_overwrite_refuses_on_drifted_dest_dir(tmp_path):
    """execute_plan verifies the overwrite action's preimage before writing
    anything -- a dest dir mutated after build_plan ran must refuse the
    whole plan, leaving the drifted content on disk untouched."""
    src = skill_instance(tmp_path / "a")
    dest_repo = tmp_path / "b"
    old = dest_repo / ".claude" / "skills" / "my-skill"
    old.mkdir(parents=True)
    (old / "SKILL.md").write_text("old content\n")
    plan = build_plan(src, Container.repo(dest_repo))

    (old / "SKILL.md").write_text("mutated after the plan was built\n")

    result = execute_plan(plan)

    assert not result.ok
    assert "changed on disk since the plan was built — rebuild the plan" in result.error
    assert (old / "SKILL.md").read_text() == "mutated after the plan was built\n"
    assert result.performed == []  # nothing written at all


def test_create_refuses_when_expected_absent_dest_appeared(tmp_path):
    """build_plan recorded op='create' because dest didn't exist yet; if
    something else creates it before execute_plan runs, that's still a
    verify-before-replace mismatch (expected-absent-now-exists)."""
    src = skill_instance(tmp_path / "a")
    dest_repo = tmp_path / "b"
    (dest_repo / ".git").mkdir(parents=True)
    plan = build_plan(src, Container.repo(dest_repo))
    assert plan.actions[0].op == "create"
    assert plan.actions[0].preimage == ""

    surprise = dest_repo / ".claude" / "skills" / "my-skill"
    surprise.mkdir(parents=True)
    (surprise / "SKILL.md").write_text("appeared from elsewhere\n")

    result = execute_plan(plan)

    assert not result.ok
    assert "changed on disk since the plan was built — rebuild the plan" in result.error
    assert (surprise / "SKILL.md").read_text() == "appeared from elsewhere\n"
    assert result.performed == []


def test_backup_cleanup_failure_never_masks_result(tmp_path, monkeypatch):
    src = skill_instance(tmp_path / "a")
    dest_repo = tmp_path / "b"
    (dest_repo / ".git").mkdir(parents=True)
    plan = build_plan(src, Container.repo(dest_repo))

    from assetdeck.core import transfer as transfer_mod

    real_force_remove = transfer_mod._force_remove

    def deny_backup_cleanup(path):
        if "assetdeck-rollback-" in str(path):
            raise OSError("temp dir locked")
        return real_force_remove(path)

    monkeypatch.setattr(transfer_mod, "_force_remove", deny_backup_cleanup)
    result = execute_plan(plan)   # must not raise
    assert result.ok
    assert (dest_repo / ".claude" / "skills" / "my-skill" / "SKILL.md").is_file()
