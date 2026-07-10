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
