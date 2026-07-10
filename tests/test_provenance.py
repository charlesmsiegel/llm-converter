from datetime import datetime, timezone
from pathlib import Path

from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.provenance import (
    ProvenanceStore, container_key, frameworks_key, instance_identity)

NOW = datetime(2026, 7, 10, 12, 0, 0, tzinfo=timezone.utc)


def make_instance(tmp_path, frameworks):
    return AssetInstance(
        kind=AssetKind.AGENT, name="deploy", container=Container.repo(tmp_path),
        frameworks=frozenset(frameworks), path=tmp_path / "x", content_hash="h1")


def test_identity_distinguishes_kiro_dialects(tmp_path):
    ide = make_instance(tmp_path, {Framework.KIRO_IDE})
    cli = make_instance(tmp_path, {Framework.KIRO_CLI})
    assert instance_identity(ide) != instance_identity(cli)


def test_identity_is_order_independent(tmp_path):
    assert frameworks_key(frozenset({Framework.KIRO_CLI, Framework.KIRO_IDE})) == \
        "kiro-cli+kiro-ide"
    assert container_key(Container.global_scope()) == "global"


def test_deployment_upsert_and_lookup(tmp_path):
    store = ProvenanceStore(home=tmp_path)
    store.record_deployment("id1", "hash-a", now=NOW)
    store.record_deployment("id1", "hash-b", now=NOW)
    rec = store.deployment("id1")
    assert rec.content_hash == "hash-b"
    assert rec.deployed_at == NOW.isoformat()
    assert not rec.defunct
    assert store.deployment("missing") is None
    store.close()


def test_mark_defunct(tmp_path):
    store = ProvenanceStore(home=tmp_path)
    store.record_deployment("id1", "hash-a", now=NOW)
    store.mark_defunct("id1")
    assert store.deployment("id1").defunct
    store.close()


def test_operations_log_appends(tmp_path):
    store = ProvenanceStore(home=tmp_path)
    store.record_operation("copy", "src-id", "dest-id", "h", ["warned"], now=NOW)
    store.record_operation("move", "src-id", "dest-id2", "h2", [], now=NOW)
    ops = store.operations()
    assert [o.action for o in ops] == ["copy", "move"]
    assert ops[0].warnings == '["warned"]'
    store.close()


def test_store_persists_across_reopen(tmp_path):
    store = ProvenanceStore(home=tmp_path)
    store.record_deployment("id1", "hash-a", now=NOW)
    store.close()
    store2 = ProvenanceStore(home=tmp_path)
    assert store2.deployment("id1").content_hash == "hash-a"
    store2.close()
