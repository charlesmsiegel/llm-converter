from pathlib import Path

from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework


def test_framework_values():
    assert Framework.CLAUDE == "claude"
    assert Framework.KIRO_IDE == "kiro-ide"
    assert Framework.KIRO_CLI == "kiro-cli"
    assert Framework.CODEX == "codex"


def test_global_container():
    c = Container.global_scope()
    assert c.is_global
    assert c.repo_path is None
    assert c.label == "global"


def test_repo_container_resolves_path(tmp_path):
    c = Container.repo(tmp_path)
    assert not c.is_global
    assert c.repo_path == tmp_path.resolve()
    assert c.label == tmp_path.name


def test_containers_are_hashable_and_equal(tmp_path):
    assert Container.repo(tmp_path) == Container.repo(tmp_path)
    assert len({Container.repo(tmp_path), Container.global_scope()}) == 2


def test_asset_instance_is_frozen_and_hashable(tmp_path):
    inst = AssetInstance(
        kind=AssetKind.SKILL,
        name="my-skill",
        container=Container.repo(tmp_path),
        frameworks=frozenset({Framework.CLAUDE}),
        path=tmp_path / ".claude" / "skills" / "my-skill",
        content_hash="abc123",
    )
    assert inst.kind is AssetKind.SKILL
    assert Framework.CLAUDE in inst.frameworks
    assert hash(inst)
