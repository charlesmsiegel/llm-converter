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


def test_root_that_is_itself_a_repo_is_scanned(tmp_path):
    """Onboarding the repo folder directly (not a parent-of-repos) must
    ingest its top-level CLAUDE.md / AGENTS.md / .mcp.json."""
    import json

    repo = tmp_path / "myrepo"
    repo.mkdir()
    (repo / "CLAUDE.md").write_text("# rules\n")
    (repo / "AGENTS.md").write_text("# agents\n")
    (repo / ".mcp.json").write_text(json.dumps(
        {"mcpServers": {"srv": {"command": "x"}}}))
    result = scan([repo], home=tmp_path / "home")
    got = {(i.kind, i.name) for i in result.instances}
    assert (AssetKind.CONTEXT, "CLAUDE.md") in got
    assert (AssetKind.CONTEXT, "AGENTS.md") in got
    assert (AssetKind.MCP_SERVER, "srv") in got
    assert all(i.container.label == "myrepo" for i in result.instances)


def test_mcp_json_alone_marks_a_repo(tmp_path):
    import json

    root = tmp_path / "github"
    repo = root / "mcp-only"
    repo.mkdir(parents=True)
    (repo / ".mcp.json").write_text(json.dumps(
        {"mcpServers": {"srv": {"command": "x"}}}))
    result = scan([root], home=tmp_path / "home")
    assert {(i.kind, i.name) for i in result.instances} == {
        (AssetKind.MCP_SERVER, "srv")}


def test_nested_asset_root_in_git_repo_groups_under_repo(tmp_path):
    """REPO/frontend/AGENTS.md belongs to REPO: one container, the asset
    named with its in-repo path and carrying subpath for display."""
    repo = tmp_path / "REPO"
    (repo / ".git").mkdir(parents=True)
    (repo / "AGENTS.md").write_text("# root\n")
    (repo / "frontend").mkdir()
    (repo / "frontend" / "AGENTS.md").write_text("# frontend\n")
    (repo / "frontend" / "CLAUDE.md").write_text("# frontend claude\n")
    result = scan([repo], home=tmp_path / "home")

    assert {c.label for c in result.containers} == {"global", "REPO"}
    ctx = {i.name: i for i in result.instances if i.kind is AssetKind.CONTEXT}
    assert set(ctx) == {"AGENTS.md", "frontend/AGENTS.md", "frontend/CLAUDE.md"}
    assert ctx["AGENTS.md"].subpath == ""
    assert ctx["frontend/AGENTS.md"].subpath == "frontend"
    assert ctx["frontend/AGENTS.md"].container.label == "REPO"
    assert ctx["frontend/AGENTS.md"].path == (
        repo.resolve() / "frontend" / "AGENTS.md")
    assert ctx["frontend/CLAUDE.md"].frameworks == frozenset({Framework.CLAUDE})


def test_nested_walk_goes_deeper_than_one_level(tmp_path):
    repo = tmp_path / "REPO"
    (repo / ".git").mkdir(parents=True)
    deep = repo / "services" / "api"
    deep.mkdir(parents=True)
    (deep / "CLAUDE.md").write_text("# deep\n")
    result = scan([repo], home=tmp_path / "home")
    (inst,) = [i for i in result.instances if i.kind is AssetKind.CONTEXT]
    assert inst.name == "services/api/CLAUDE.md"
    assert inst.subpath == "services/api"


def test_nested_walk_requires_git_repo(tmp_path):
    """Marker-only (non-git) repos have no boundary to attribute nested
    files to — no nested walk."""
    root = tmp_path / "github"
    repo = root / "no-git"
    (repo / "frontend").mkdir(parents=True)
    (repo / "CLAUDE.md").write_text("# root\n")
    (repo / "frontend" / "CLAUDE.md").write_text("# nested\n")
    result = scan([root], home=tmp_path / "home")
    assert {i.name for i in result.instances} == {"CLAUDE.md"}


def test_nested_git_repo_is_its_own_container_not_a_subpath(tmp_path):
    outer = tmp_path / "outer"
    (outer / ".git").mkdir(parents=True)
    inner = outer / "vendor" / "inner"
    (inner / ".git").mkdir(parents=True)
    (inner / "CLAUDE.md").write_text("# inner\n")
    result = scan([outer], home=tmp_path / "home")
    assert {c.label for c in result.containers} == {"global", "outer", "inner"}
    (inst,) = [i for i in result.instances if i.kind is AssetKind.CONTEXT]
    assert inst.container.label == "inner"
    assert inst.name == "CLAUDE.md"
    assert inst.subpath == ""


def test_nested_walk_prunes_hidden_and_dependency_dirs(tmp_path):
    repo = tmp_path / "REPO"
    (repo / ".git").mkdir(parents=True)
    for junk in ("node_modules/pkg", ".github/sub"):
        d = repo / junk
        d.mkdir(parents=True)
        (d / "CLAUDE.md").write_text("# junk\n")
    result = scan([repo], home=tmp_path / "home")
    assert [i for i in result.instances if i.kind is AssetKind.CONTEXT] == []


def test_repo_location_tags_include_kiro_cli_via_agents_md(tmp_path):
    root = tmp_path / "github"
    repo = root / "repo-a"
    repo.mkdir(parents=True)
    (repo / "AGENTS.md").write_text("# shared\n")
    result = scan([root], home=tmp_path / "home")
    (loc,) = [l for l in list_locations(result, home=tmp_path / "home")
              if not l.container.is_global]
    assert loc.frameworks == ("codex", "kiro-cli")
