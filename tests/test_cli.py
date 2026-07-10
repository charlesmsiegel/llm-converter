from assetdeck.cli import main
from assetdeck.core.settings import Settings, load_settings, save_settings


def make_skill(root, repo, name):
    d = root / repo / ".claude" / "skills" / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: d\n---\nX.\n")


def test_roots_add_and_list(tmp_path, capsys):
    assert main(["--home", str(tmp_path), "roots", "--add", str(tmp_path / "github")]) == 0
    assert load_settings(home=tmp_path).roots == [tmp_path / "github"]
    assert main(["--home", str(tmp_path), "roots"]) == 0
    assert str(tmp_path / "github") in capsys.readouterr().out


def test_roots_add_is_idempotent(tmp_path):
    root = str(tmp_path / "github")
    assert main(["--home", str(tmp_path), "roots", "--add", root]) == 0
    assert main(["--home", str(tmp_path), "roots", "--add", root]) == 0
    assert load_settings(home=tmp_path).roots == [(tmp_path / "github").resolve()]


def test_ls_prints_instances(tmp_path, capsys):
    root = tmp_path / "github"
    make_skill(root, "repo-a", "my-skill")
    save_settings(Settings(roots=[root]), home=tmp_path)
    assert main(["--home", str(tmp_path), "ls"]) == 0
    out = capsys.readouterr().out
    assert "repo-a" in out
    assert "skill" in out
    assert "my-skill" in out


def test_ls_kind_filter(tmp_path, capsys):
    root = tmp_path / "github"
    make_skill(root, "repo-a", "my-skill")
    (root / "repo-a" / "CLAUDE.md").write_text("ctx\n")
    save_settings(Settings(roots=[root]), home=tmp_path)
    assert main(["--home", str(tmp_path), "ls", "--kind", "context"]) == 0
    out = capsys.readouterr().out
    assert "CLAUDE.md" in out
    assert "my-skill" not in out


def test_ls_with_no_roots_hints(tmp_path, capsys):
    assert main(["--home", str(tmp_path), "ls"]) == 0
    assert "roots --add" in capsys.readouterr().err


def test_malformed_config_is_a_clean_error(tmp_path, capsys):
    from assetdeck.core.settings import settings_path

    p = settings_path(home=tmp_path)
    p.parent.mkdir(parents=True)
    p.write_text('{"roots": "not-a-list"}')
    assert main(["--home", str(tmp_path), "ls"]) == 1
    err = capsys.readouterr().err
    assert "bad assetdeck config" in err
