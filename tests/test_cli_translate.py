import json

from assetdeck.cli import main
from assetdeck.core.settings import Settings, save_settings


def seed(tmp_path):
    root = tmp_path / "github"
    cmd = root / "src-repo" / ".claude" / "commands"
    cmd.mkdir(parents=True)
    (cmd / "fix-issue.md").write_text("---\ndescription: d\n---\nFix $ARGUMENTS.\n")
    skill = root / "src-repo" / ".claude" / "skills" / "port-me"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: port-me\ndescription: d\n---\nP.\n")
    (root / "dst-repo" / ".git").mkdir(parents=True)
    save_settings(Settings(roots=[root]), home=tmp_path)
    return root


def test_translate_dry_run_prints_report_writes_nothing(tmp_path, capsys):
    root = seed(tmp_path)
    rc = main(["--home", str(tmp_path), "translate", "skill", "port-me",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo"),
               "--to-framework", "kiro-ide"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "write:" in out and "dry run" in out
    assert not (root / "dst-repo" / ".kiro").exists()


def test_translate_yes_writes_skill_to_kiro(tmp_path):
    root = seed(tmp_path)
    rc = main(["--home", str(tmp_path), "translate", "skill", "port-me",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo"),
               "--to-framework", "kiro-ide", "--yes"])
    assert rc == 0
    assert (root / "dst-repo" / ".kiro" / "skills" / "port-me" / "SKILL.md").is_file()


def test_translate_command_to_codex_becomes_skill(tmp_path, capsys):
    root = seed(tmp_path)
    rc = main(["--home", str(tmp_path), "translate", "command", "fix-issue",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo"),
               "--to-framework", "codex", "--yes"])
    assert rc == 0
    assert (root / "dst-repo" / ".agents" / "skills" / "fix-issue" / "SKILL.md").is_file()
    out = capsys.readouterr().out
    assert "kind-change" in out


def test_translate_refusal_exits_2(tmp_path, capsys):
    root = seed(tmp_path)
    rc = main(["--home", str(tmp_path), "translate", "command", "fix-issue",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo"),
               "--to-framework", "kiro-ide"])
    assert rc == 2
    assert "LOSSY-7" in capsys.readouterr().err


def test_translate_same_file_refused(tmp_path, capsys):
    root = seed(tmp_path)
    rc = main(["--home", str(tmp_path), "translate", "skill", "port-me",
               "--from", str(root / "src-repo"), "--to", str(root / "src-repo"),
               "--to-framework", "claude"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "same file" in err
    # refusal happens before any plan is printed
    assert "write:" not in err


def test_translate_then_status_shows_unchanged_not_untracked(tmp_path, capsys):
    root = seed(tmp_path)
    rc = main(["--home", str(tmp_path), "translate", "skill", "port-me",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo"),
               "--to-framework", "kiro-ide", "--yes"])
    assert rc == 0
    capsys.readouterr()  # discard translate output

    rc = main(["--home", str(tmp_path), "status"])
    assert rc == 0
    out = capsys.readouterr().out
    dst_line = next(l for l in out.splitlines() if l.strip().startswith("dst-repo"))
    assert "unchanged" in dst_line
    assert "untracked" not in dst_line
    assert "edited" not in dst_line

    from assetdeck.core.model import AssetKind, Framework
    from assetdeck.core.provenance import ProvenanceStore, instance_identity
    from assetdeck.core.scanner import scan
    from assetdeck.core.settings import load_settings

    settings = load_settings(home=tmp_path)
    result = scan(settings.roots, home=tmp_path)
    dst_inst = next(
        i for i in result.instances
        if i.kind is AssetKind.SKILL and i.name == "port-me"
        and Framework.KIRO_IDE in i.frameworks)
    store = ProvenanceStore(home=tmp_path)
    try:
        rec = store.deployment(instance_identity(dst_inst))
        assert rec is not None
        assert not rec.defunct  # reconcile (run inside `status`) must not
                                 # have marked the just-written destination
        assert rec.content_hash == dst_inst.content_hash
    finally:
        store.close()


def test_translate_malformed_dest_hook_settings_refused_cleanly(tmp_path, capsys):
    root = tmp_path / "github"
    src_claude = root / "src-repo" / ".claude"
    src_claude.mkdir(parents=True)
    (src_claude / "settings.json").write_text(json.dumps({
        "hooks": {"PreToolUse": [
            {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo hi"}]}]}}))
    dst_claude = root / "dst-repo" / ".claude"
    dst_claude.mkdir(parents=True)
    dst_claude.joinpath("settings.json").write_text("{not valid json")
    save_settings(Settings(roots=[root]), home=tmp_path)

    for extra in ([], ["--yes"]):
        rc = main(["--home", str(tmp_path), "translate", "hook",
                   "settings.json:PreToolUse[0]",
                   "--from", str(root / "src-repo"), "--to", str(root / "dst-repo"),
                   "--to-framework", "claude"] + extra)
        err = capsys.readouterr().err
        assert rc == 2
        assert err.startswith("error:")
        assert "Traceback" not in err


def test_translate_mcp_null_env_value_refused_cleanly_toward_codex(tmp_path, capsys):
    root = tmp_path / "github"
    src = root / "src-repo"
    src.mkdir(parents=True)
    (src / ".git").mkdir()
    (src / ".mcp.json").write_text(json.dumps(
        {"mcpServers": {"broken": {"command": "npx", "env": {"A": None}}}}))
    dst = root / "dst-repo"
    (dst / ".git").mkdir(parents=True)
    save_settings(Settings(roots=[root]), home=tmp_path)

    for extra in ([], ["--yes"]):
        rc = main(["--home", str(tmp_path), "translate", "mcp_server", "broken",
                   "--from", str(src), "--to", str(dst),
                   "--to-framework", "codex"] + extra)
        err = capsys.readouterr().err
        assert rc == 2
        assert err.startswith("error:")
        assert "Traceback" not in err


def test_translate_context_rename_records_dest_identity(tmp_path):
    root = seed(tmp_path)
    (root / "src-repo" / "CLAUDE.md").write_text("# Notes\n")
    rc = main(["--home", str(tmp_path), "translate", "context", "CLAUDE.md",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo"),
               "--to-framework", "codex", "--yes"])
    assert rc == 0

    from assetdeck.core.model import AssetKind
    from assetdeck.core.provenance import ProvenanceStore, instance_identity
    from assetdeck.core.scanner import scan
    from assetdeck.core.settings import load_settings

    settings = load_settings(home=tmp_path)
    result = scan(settings.roots, home=tmp_path)
    dst_inst = next(
        i for i in result.instances
        if i.kind is AssetKind.CONTEXT and i.name == "AGENTS.md"
        and i.container.repo_path == (root / "dst-repo").resolve())
    store = ProvenanceStore(home=tmp_path)
    try:
        rec = store.deployment(instance_identity(dst_inst))
        assert rec is not None
        assert not rec.defunct
    finally:
        store.close()
