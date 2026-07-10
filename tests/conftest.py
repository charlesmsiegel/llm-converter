from pathlib import Path

import pytest


@pytest.fixture
def claude_repo(tmp_path: Path) -> Path:
    """A repo with one asset of every file-shaped Claude kind."""
    repo = tmp_path / "myrepo"
    skill = repo / ".claude" / "skills" / "my-skill"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: my-skill\ndescription: does things\n---\nInstructions.\n"
    )
    (skill / "references").mkdir()
    (skill / "references" / "ref.md").write_text("extra\n")

    agents = repo / ".claude" / "agents" / "summarizers"
    agents.mkdir(parents=True)
    (agents / "brief.md").write_text("---\nname: brief\ndescription: summarize\n---\nYou summarize.\n")

    commands = repo / ".claude" / "commands"
    commands.mkdir(parents=True)
    (commands / "fix-issue.md").write_text("Fix issue $ARGUMENTS\n")

    (repo / "CLAUDE.md").write_text("# Project notes\n")
    return repo
