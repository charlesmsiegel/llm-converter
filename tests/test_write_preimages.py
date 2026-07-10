"""WriteSet.preimages plumbing (Plan 6 Task 1): every translate writer must
record a verify-before-replace hash for each dest file it wants to write --
file-shaped writers (agents/commands/context/skills) hash whatever currently
sits at that dest path; config-surgery writers (mcp/hooks) hash the dest
config bytes they already read into memory rather than re-reading. This
module also covers the "CLI-level" scenario noted in the plan: since the CLI
builds a WriteSet and executes it in the same call, the realistic test is at
the transfer-function level -- capture preimages via from_ir/to_ir, mutate
the dest out from under it, then confirm execute_writes refuses."""
from assetdeck.core.hashing import hash_bytes, hash_file
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.transfer import execute_writes
from assetdeck.core.translate import from_ir, to_ir

MD = ("---\nname: reviewer\ndescription: reviews code\nmodel: sonnet\n"
      "tools: [Read, Grep]\n---\nYou review code.\n")


def agent_instance(tmp_path, relpath, text, fw, name="reviewer"):
    p = tmp_path / "src" / relpath
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return AssetInstance(
        kind=AssetKind.AGENT, name=name,
        container=Container.repo(tmp_path / "src"),
        frameworks=frozenset({fw}), path=p.resolve(), content_hash="h")


def test_file_shaped_writer_records_absent_sentinel(tmp_path):
    inst = agent_instance(tmp_path, ".claude/agents/reviewer.md", MD, Framework.CLAUDE)
    ws = from_ir(to_ir(inst), Framework.CODEX, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".codex" / "agents" / "reviewer.toml"
    assert not dest.exists()
    assert ws.preimages[dest] == ""


def test_file_shaped_writer_records_hash_of_existing_dest(tmp_path):
    dest_container = Container.repo(tmp_path / "dst")
    dest = (tmp_path / "dst").resolve() / ".claude" / "agents" / "reviewer.md"
    dest.parent.mkdir(parents=True)
    dest.write_text("stale existing content\n", encoding="utf-8")

    inst = agent_instance(tmp_path, ".claude/agents/reviewer.md", MD, Framework.CLAUDE)
    ws = from_ir(to_ir(inst), Framework.CLAUDE, dest_container)

    assert ws.preimages[dest] == hash_file(dest)


def test_skills_writer_records_per_file_preimages(tmp_path):
    skill = tmp_path / "src" / ".claude" / "skills" / "my-skill"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: my-skill\ndescription: d\n---\nBody.\n", encoding="utf-8")
    (skill / "helper.py").write_text("print('hi')\n", encoding="utf-8")
    inst = AssetInstance(
        kind=AssetKind.SKILL, name="my-skill",
        container=Container.repo(tmp_path / "src"),
        frameworks=frozenset({Framework.CLAUDE}), path=skill.resolve(),
        content_hash="h")

    dest_container = Container.repo(tmp_path / "dst")
    dest_root = (tmp_path / "dst").resolve() / ".claude" / "skills" / "my-skill"
    ws = from_ir(to_ir(inst), Framework.CLAUDE, dest_container)

    assert set(ws.preimages) == {dest_root / "SKILL.md", dest_root / "helper.py"}
    assert all(v == "" for v in ws.preimages.values())  # nothing exists yet


def test_surgery_writer_records_hash_of_dest_config_bytes(tmp_path):
    import json

    dest_container = Container.repo(tmp_path / "dst")
    dest_config = dest_container.repo_path / ".mcp.json"
    dest_config.parent.mkdir(parents=True)
    existing = json.dumps(
        {"mcpServers": {"other": {"command": "kept"}}}).encode("utf-8")
    dest_config.write_bytes(existing)

    src = tmp_path / "src" / ".mcp.json"
    src.parent.mkdir(parents=True)
    src.write_text(json.dumps({"mcpServers": {"github": {"command": "npx"}}}))
    inst = AssetInstance(
        kind=AssetKind.MCP_SERVER, name="github",
        container=Container.repo(tmp_path / "src"),
        frameworks=frozenset({Framework.CLAUDE}), path=src.resolve(),
        content_hash="h")

    ws = from_ir(to_ir(inst), Framework.CLAUDE, dest_container)

    assert ws.preimages[dest_config] == hash_bytes(existing)


def test_translate_flow_execute_writes_refuses_after_dest_mutation(tmp_path):
    """Transfer-function-level stand-in for the CLI race noted in the plan:
    the CLI's `translate --yes` builds ws (capturing preimages) then calls
    execute_writes(ws.files, preimages=ws.preimages) immediately -- but if
    something else touches the dest in between (the scenario the GUI's
    plan-then-confirm flow makes real), the write must be refused and
    nothing written."""
    dest_container = Container.repo(tmp_path / "dst")
    dest = (tmp_path / "dst").resolve() / ".claude" / "agents" / "reviewer.md"
    inst = agent_instance(tmp_path, ".claude/agents/reviewer.md", MD, Framework.CLAUDE)

    ws = from_ir(to_ir(inst), Framework.CLAUDE, dest_container)
    assert ws.preimages[dest] == ""  # plan-time: dest didn't exist yet

    # Someone else writes to dest between "plan" and "execute".
    dest.parent.mkdir(parents=True)
    dest.write_text("raced in from elsewhere\n", encoding="utf-8")

    result = execute_writes(ws.files, preimages=ws.preimages)

    assert not result.ok
    assert "rebuild the plan" in result.error
    assert dest.read_text() == "raced in from elsewhere\n"
