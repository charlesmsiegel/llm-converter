import pytest

from assetdeck.cli import main
from assetdeck.core.provenance import ProvenanceStore
from assetdeck.core.settings import Settings, save_settings


def seed(tmp_path):
    root = tmp_path / "github"
    skill = root / "src-repo" / ".claude" / "skills" / "port-me"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: port-me\ndescription: d\n---\nP.\n")
    dest = root / "dst-repo"
    (dest / ".git").mkdir(parents=True)
    save_settings(Settings(roots=[root]), home=tmp_path)
    return root


def test_cp_dry_run_writes_nothing(tmp_path, capsys):
    root = seed(tmp_path)
    rc = main(["--home", str(tmp_path), "cp", "skill", "port-me",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo")])
    assert rc == 0
    out = capsys.readouterr().out
    assert "create" in out and "dry run" in out
    assert not (root / "dst-repo" / ".claude").exists()


def test_cp_yes_executes_and_records(tmp_path, capsys):
    root = seed(tmp_path)
    rc = main(["--home", str(tmp_path), "cp", "skill", "port-me",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo"),
               "--yes"])
    assert rc == 0
    assert (root / "dst-repo" / ".claude" / "skills" / "port-me" / "SKILL.md").is_file()
    store = ProvenanceStore(home=tmp_path)
    assert [o.action for o in store.operations()] == ["copy"]
    store.close()


def test_cp_move(tmp_path):
    root = seed(tmp_path)
    rc = main(["--home", str(tmp_path), "cp", "skill", "port-me",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo"),
               "--move", "--yes"])
    assert rc == 0
    assert not (root / "src-repo" / ".claude" / "skills" / "port-me").exists()


def test_cp_unknown_source_errors(tmp_path, capsys):
    root = seed(tmp_path)
    rc = main(["--home", str(tmp_path), "cp", "skill", "nope",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo")])
    assert rc == 2
    assert "no matching asset" in capsys.readouterr().err


def test_cp_invalid_framework_rejected(tmp_path):
    root = seed(tmp_path)
    with pytest.raises(SystemExit) as exc:
        main(["--home", str(tmp_path), "cp", "skill", "port-me",
              "--from", str(root / "src-repo"), "--to", str(root / "dst-repo"),
              "--framework", "nonsense"])
    assert exc.value.code == 2


def test_adopt_then_status_shows_unchanged(tmp_path, capsys):
    root = seed(tmp_path)
    rc = main(["--home", str(tmp_path), "adopt", "skill", "port-me",
               "--at", str(root / "src-repo")])
    assert rc == 0
    rc = main(["--home", str(tmp_path), "status"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "port-me" in out and "unchanged" in out
