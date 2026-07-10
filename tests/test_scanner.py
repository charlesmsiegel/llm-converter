from assetdeck.core.model import AssetKind, Container, Framework
from assetdeck.core.scanner import list_locations, scan


def make_repo_with_skill(root, repo_name, skill_name):
    skill = root / repo_name / ".claude" / "skills" / skill_name
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(f"---\nname: {skill_name}\ndescription: d\n---\nX.\n")


def test_scans_repos_under_root_plus_global(tmp_path):
    root = tmp_path / "github"
    home = tmp_path / "home"
    make_repo_with_skill(root, "repo-a", "skill-a")
    make_repo_with_skill(root, "repo-b", "skill-b")
    gskill = home / ".claude" / "skills" / "gskill"
    gskill.mkdir(parents=True)
    (gskill / "SKILL.md").write_text("---\nname: gskill\ndescription: d\n---\nG.\n")

    result = scan([root], home=home)
    skills = {(i.container.label, i.name) for i in result.instances
              if i.kind is AssetKind.SKILL}
    assert skills == {("repo-a", "skill-a"), ("repo-b", "skill-b"), ("global", "gskill")}


def test_dirs_without_markers_are_not_repos(tmp_path):
    root = tmp_path / "github"
    (root / "random-folder").mkdir(parents=True)
    result = scan([root], home=tmp_path / "home")
    assert result.instances == []


def test_git_marker_alone_makes_a_repo_but_yields_no_assets(tmp_path):
    root = tmp_path / "github"
    (root / "plain" / ".git").mkdir(parents=True)
    result = scan([root], home=tmp_path / "home")
    assert result.instances == []
    assert result.notices == []
    labels = {c.label for c in result.containers}
    assert labels == {"global", "plain"}


def test_missing_root_is_a_notice(tmp_path):
    result = scan([tmp_path / "nope"], home=tmp_path / "home")
    assert result.instances == []
    assert any("nope" in n for n in result.notices)


def test_duplicate_roots_scan_once(tmp_path):
    root = tmp_path / "github"
    make_repo_with_skill(root, "repo-a", "skill-a")
    result = scan([root, root], home=tmp_path / "home")
    assert len([i for i in result.instances if i.name == "skill-a"]) == 1


def test_same_content_hashes_identically_across_repos(tmp_path):
    root = tmp_path / "github"
    make_repo_with_skill(root, "repo-a", "same-skill")
    make_repo_with_skill(root, "repo-b", "same-skill")
    # identical name+description content written by helper differs only per skill name,
    # so write identical bodies explicitly:
    for r in ("repo-a", "repo-b"):
        (root / r / ".claude" / "skills" / "same-skill" / "SKILL.md").write_text(
            "---\nname: same-skill\ndescription: d\n---\nSame.\n")
    result = scan([root], home=tmp_path / "home")
    hashes = {i.content_hash for i in result.instances if i.name == "same-skill"}
    assert len(hashes) == 1


def test_list_locations_splits_global_per_framework(tmp_path):
    root = tmp_path / "github"
    home = tmp_path / "home"
    make_repo_with_skill(root, "repo-a", "skill-a")
    result = scan([root], home=home)
    locations = list_locations(result, home=home)

    globals_ = [loc for loc in locations if loc.container.is_global]
    assert [loc.framework for loc in globals_] == list(Framework)
    assert [loc.key for loc in globals_] == [
        "global:claude", "global:kiro-ide", "global:kiro-cli", "global:codex"]
    by_fw = {loc.framework: loc for loc in globals_}
    assert by_fw[Framework.CLAUDE].label == "global · claude"
    assert by_fw[Framework.CLAUDE].path == "~/.claude"
    assert by_fw[Framework.KIRO_IDE].path == "~/.kiro"
    assert by_fw[Framework.KIRO_CLI].path == "~/.kiro"
    assert by_fw[Framework.CODEX].path == "~/.codex, ~/.agents"
    assert by_fw[Framework.CODEX].frameworks == ("codex",)

    # global slices come first, repos after — in scan order, with full paths
    repo = locations[len(globals_)]
    assert repo.framework is None
    assert repo.label == "repo-a"
    assert repo.key == (root / "repo-a").resolve().as_posix()
    assert repo.path == repo.key  # repo not under home → absolute path
    assert repo.frameworks == ("claude",)


def test_list_locations_repo_under_home_abbreviated(tmp_path):
    home = tmp_path / "home"
    root = home / "code"
    make_repo_with_skill(root, "repo-a", "skill-a")
    result = scan([root], home=home)
    (repo,) = [loc for loc in list_locations(result, home=home)
               if not loc.container.is_global]
    assert repo.path == "~/code/repo-a"


def test_unreadable_root_is_a_notice_not_a_crash(tmp_path, monkeypatch):
    good = tmp_path / "good"
    bad = tmp_path / "bad"
    make_repo_with_skill(good, "repo-a", "skill-a")
    bad.mkdir()

    import pathlib

    real_iterdir = pathlib.Path.iterdir

    def deny(self):
        if self == bad:
            raise PermissionError(13, "denied", str(self))
        return real_iterdir(self)

    monkeypatch.setattr(pathlib.Path, "iterdir", deny)
    result = scan([bad, good], home=tmp_path / "home")
    assert any("bad" in n and "unreadable" in n for n in result.notices)
    assert {i.name for i in result.instances} == {"skill-a"}


def test_unstatable_child_is_a_notice_not_a_crash(tmp_path, monkeypatch):
    root = tmp_path / "github"
    make_repo_with_skill(root, "repo-a", "skill-a")
    cursed = root / "cursed"
    cursed.mkdir()

    from assetdeck.core import scanner

    real_is_repo = scanner._is_repo

    def deny(path, markers):
        if path == cursed:
            raise PermissionError(13, "denied", str(path))
        return real_is_repo(path, markers)

    monkeypatch.setattr(scanner, "_is_repo", deny)
    result = scan([root], home=tmp_path / "home")
    assert any("cursed" in n for n in result.notices)
    assert {i.name for i in result.instances} == {"skill-a"}
