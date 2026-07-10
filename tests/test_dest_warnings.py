"""Task 5: adapter dest_warnings hook + codex trust-gate notice (Plan 5)."""
import json

from assetdeck.cli import main
from assetdeck.core.settings import Settings, save_settings


def test_cp_codex_agent_into_repo_shows_trust_warning(tmp_path, capsys):
    root = tmp_path / "github"
    agent = root / "src-repo" / ".codex" / "agents" / "my-agent.toml"
    agent.parent.mkdir(parents=True)
    agent.write_text('name = "my-agent"\n')
    (root / "dst-repo" / ".git").mkdir(parents=True)
    save_settings(Settings(roots=[root]), home=tmp_path)

    rc = main(["--home", str(tmp_path), "cp", "agent", "my-agent",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo")])
    assert rc == 0
    out = capsys.readouterr().out
    assert "trust-gate" in out


def test_translate_claude_hook_to_codex_shows_trust_warning(tmp_path, capsys):
    root = tmp_path / "github"
    settings_json = root / "src-repo" / ".claude" / "settings.json"
    settings_json.parent.mkdir(parents=True)
    entry = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo hi"}]}
    settings_json.write_text(json.dumps({"hooks": {"PreToolUse": [entry]}}))
    (root / "dst-repo" / ".git").mkdir(parents=True)
    save_settings(Settings(roots=[root]), home=tmp_path)

    rc = main(["--home", str(tmp_path), "translate", "hook",
               "settings.json:PreToolUse[0]",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo"),
               "--to-framework", "codex"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "trust-gate" in out


def test_translate_to_claude_target_shows_no_trust_warning(tmp_path, capsys):
    root = tmp_path / "github"
    settings_json = root / "src-repo" / ".codex" / "hooks.json"
    settings_json.parent.mkdir(parents=True)
    entry = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo hi"}]}
    settings_json.write_text(json.dumps({"PreToolUse": [entry]}))
    (root / "dst-repo" / ".git").mkdir(parents=True)
    save_settings(Settings(roots=[root]), home=tmp_path)

    rc = main(["--home", str(tmp_path), "translate", "hook",
               "hooks.json:PreToolUse[0]",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo"),
               "--to-framework", "claude"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "trust-gate" not in out
