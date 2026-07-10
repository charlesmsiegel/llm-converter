from assetdeck.core.frontmatter import parse_frontmatter
from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.translate import from_ir, to_ir


def make_skill_instance(tmp_path, fw_dir=".claude", frameworks=(Framework.CLAUDE,)):
    d = tmp_path / "src" / fw_dir / "skills" / "port-me"
    (d / "references").mkdir(parents=True)
    (d / "SKILL.md").write_bytes(
        b"---\nname: port-me\ndescription: does things\n---\nBody.\n")
    (d / "references" / "extra.md").write_bytes(b"extra\n")
    return AssetInstance(
        kind=AssetKind.SKILL, name="port-me",
        container=Container.repo(tmp_path / "src"),
        frameworks=frozenset(frameworks), path=d.resolve(), content_hash="h")


def test_round_trip_same_framework_is_byte_identical(tmp_path):
    inst = make_skill_instance(tmp_path)
    ir = to_ir(inst)
    ws = from_ir(ir, Framework.CLAUDE, Container.repo(tmp_path / "dst"))
    dest_root = (tmp_path / "dst").resolve() / ".claude" / "skills" / "port-me"
    assert ws.files[dest_root / "SKILL.md"] == \
        (inst.path / "SKILL.md").read_bytes()
    assert ws.files[dest_root / "references" / "extra.md"] == b"extra\n"


def test_claude_to_codex_targets_agents_skills(tmp_path):
    inst = make_skill_instance(tmp_path)
    ws = from_ir(to_ir(inst), Framework.CODEX, Container.repo(tmp_path / "dst"))
    assert any(".agents" in str(p) for p in ws.files)


def test_claude_to_kiro_rewrites_mismatched_name(tmp_path):
    inst = make_skill_instance(tmp_path)
    (inst.path / "SKILL.md").write_bytes(
        b"---\nname: wrong-name\ndescription: d\n---\nBody.\n")
    ws = from_ir(to_ir(inst), Framework.KIRO_IDE, Container.repo(tmp_path / "dst"))
    dest_root = (tmp_path / "dst").resolve() / ".kiro" / "skills" / "port-me"
    meta, _ = parse_frontmatter(ws.files[dest_root / "SKILL.md"].decode())
    assert meta["name"] == "port-me"
    assert any(n.level == "transformed" for n in ws.report.notes)


def test_kiro_reader_accepts_shared_instance(tmp_path):
    inst = make_skill_instance(
        tmp_path, fw_dir=".kiro",
        frameworks=(Framework.KIRO_IDE, Framework.KIRO_CLI))
    ir = to_ir(inst)
    assert ir.name == "port-me"
    assert ir.source_framework in ("kiro-ide", "kiro-cli")


def test_name_rewrite_preserves_every_other_byte(tmp_path):
    inst = make_skill_instance(tmp_path)
    original = (
        b"---\n"
        b"name: wrong-name\n"
        b"# keep this comment\n"
        b"version: 1.10\n"
        b"tags: [a, b]\n"
        b"description: d\n"
        b"---\nBody stays.\n")
    (inst.path / "SKILL.md").write_bytes(original)
    ws = from_ir(to_ir(inst), Framework.KIRO_IDE, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".kiro" / "skills" / "port-me" / "SKILL.md"
    expected = original.replace(b"name: wrong-name", b"name: port-me")
    assert ws.files[dest] == expected


def test_name_rewrite_survives_triple_dash_in_values(tmp_path):
    inst = make_skill_instance(tmp_path)
    original = b"---\ndescription: a---b\nname: wrong-name\n---\nBody.\n"
    (inst.path / "SKILL.md").write_bytes(original)
    ws = from_ir(to_ir(inst), Framework.KIRO_IDE, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".kiro" / "skills" / "port-me" / "SKILL.md"
    assert ws.files[dest] == b"---\ndescription: a---b\nname: port-me\n---\nBody.\n"


def test_name_rewrite_handles_spaced_colon(tmp_path):
    inst = make_skill_instance(tmp_path)
    original = b"---\nname : wrong-name\ndescription: d\n---\nBody.\n"
    (inst.path / "SKILL.md").write_bytes(original)
    ws = from_ir(to_ir(inst), Framework.KIRO_IDE, Container.repo(tmp_path / "dst"))
    dest = (tmp_path / "dst").resolve() / ".kiro" / "skills" / "port-me" / "SKILL.md"
    content = ws.files[dest]
    assert content.count(b"name") == 1  # edited in place, no duplicate key
    assert b"name: port-me" in content
    assert b"description: d" in content
