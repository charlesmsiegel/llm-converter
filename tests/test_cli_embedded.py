"""CLI end-to-end coverage for embedded kinds (hook, mcp_server) — Plan 5
Task 6. The translate verb already routes these kinds through the same
to_ir/from_ir dispatcher as file-shaped kinds (assetdeck/cli.py has no
kind-specific branching); these tests exercise that path end-to-end rather
than re-testing translator internals already covered by
test_translate_hooks_write.py / test_translate_mcp.py."""
import json

from assetdeck.cli import main
from assetdeck.core.settings import Settings, save_settings


def seed(tmp_path):
    root = tmp_path / "github"
    src = root / "src-repo"
    (src / ".git").mkdir(parents=True)
    claude_dir = src / ".claude"
    claude_dir.mkdir(parents=True)
    (claude_dir / "settings.json").write_text(json.dumps({
        "hooks": {
            "PreToolUse": [
                {"matcher": "Bash",
                 "hooks": [{"type": "command", "command": "echo hi"}]},
            ],
        },
    }, indent=2) + "\n")
    (src / ".mcp.json").write_text(json.dumps({
        "mcpServers": {
            "github": {"command": "npx",
                       "args": ["-y", "@modelcontextprotocol/server-github"]},
        },
    }, indent=2) + "\n")
    dst = root / "dst-repo"
    (dst / ".git").mkdir(parents=True)
    save_settings(Settings(roots=[root]), home=tmp_path)
    return root


def test_translate_hook_dry_run_writes_nothing(tmp_path, capsys):
    root = seed(tmp_path)
    # The hook NAME positional ("settings.json:PreToolUse[0]") carries ':'
    # and '[' — confirm argparse passes it through untouched to _find_instance.
    rc = main(["--home", str(tmp_path), "translate", "hook",
               "settings.json:PreToolUse[0]",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo"),
               "--to-framework", "codex"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "write:" in out and "dry run" in out
    assert not (root / "dst-repo" / ".codex").exists()


def test_translate_hook_end_to_end_then_status_unchanged(tmp_path, capsys):
    root = seed(tmp_path)
    rc = main(["--home", str(tmp_path), "translate", "hook",
               "settings.json:PreToolUse[0]",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo"),
               "--to-framework", "codex", "--yes"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "write:" in out and "done" in out

    dest = root / "dst-repo" / ".codex" / "hooks.json"
    assert dest.is_file()
    data = json.loads(dest.read_text())
    assert data["PreToolUse"][0]["hooks"][0]["command"] == "echo hi"

    capsys.readouterr()  # discard translate output
    rc = main(["--home", str(tmp_path), "status"])
    assert rc == 0
    out = capsys.readouterr().out
    lines = out.splitlines()
    header_idx = next(
        i for i, l in enumerate(lines)
        if l.startswith("hook\thooks.json:PreToolUse[0]"))
    detail = lines[header_idx + 1]
    assert "dst-repo" in detail
    assert "unchanged" in detail
    assert "untracked" not in detail

    from assetdeck.core.model import AssetKind, Framework
    from assetdeck.core.provenance import ProvenanceStore, instance_identity
    from assetdeck.core.scanner import scan
    from assetdeck.core.settings import load_settings

    settings = load_settings(home=tmp_path)
    result = scan(settings.roots, home=tmp_path)
    dst_inst = next(
        i for i in result.instances
        if i.kind is AssetKind.HOOK and i.name == "hooks.json:PreToolUse[0]"
        and Framework.CODEX in i.frameworks)
    store = ProvenanceStore(home=tmp_path)
    try:
        rec = store.deployment(instance_identity(dst_inst))
        assert rec is not None
        assert not rec.defunct
        assert rec.content_hash == dst_inst.content_hash
    finally:
        store.close()


def test_translate_mcp_server_end_to_end(tmp_path, capsys):
    root = seed(tmp_path)
    rc = main(["--home", str(tmp_path), "translate", "mcp_server", "github",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo"),
               "--to-framework", "kiro-ide", "--yes"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "write:" in out and "done" in out

    dest = root / "dst-repo" / ".kiro" / "settings" / "mcp.json"
    assert dest.is_file()
    data = json.loads(dest.read_text())
    assert data["mcpServers"]["github"]["command"] == "npx"
    assert data["mcpServers"]["github"]["args"] == [
        "-y", "@modelcontextprotocol/server-github"]


def test_translate_mcp_server_preserves_sibling_bytes(tmp_path):
    root = seed(tmp_path)
    dst_mcp = root / "dst-repo" / ".mcp.json"
    original = json.dumps({
        "mcpServers": {
            "other": {"command": "existing-cmd", "args": ["--flag"]},
        },
    }, indent=2) + "\n"
    dst_mcp.write_text(original)
    # every non-brace line of the pre-existing file must survive verbatim
    original_lines = [l for l in original.splitlines() if l.strip() not in ("{", "}")]

    rc = main(["--home", str(tmp_path), "translate", "mcp_server", "github",
               "--from", str(root / "src-repo"), "--to", str(root / "dst-repo"),
               "--to-framework", "claude", "--yes"])
    assert rc == 0

    new_text = dst_mcp.read_text()
    new_lines = new_text.splitlines()
    for line in original_lines:
        assert line in new_lines, f"sibling line lost or reformatted: {line!r}"

    data = json.loads(new_text)
    assert data["mcpServers"]["other"] == {
        "command": "existing-cmd", "args": ["--flag"]}
    assert data["mcpServers"]["github"]["command"] == "npx"
