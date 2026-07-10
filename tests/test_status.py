from assetdeck.core.model import AssetInstance, AssetKind, Container, Framework
from assetdeck.core.provenance import ProvenanceStore, instance_identity
from assetdeck.core.scanner import ScanResult
from assetdeck.core.status import Badge, compute_status, reconcile


def inst(tmp_path, repo, name, content_hash):
    return AssetInstance(
        kind=AssetKind.SKILL, name=name, container=Container.repo(tmp_path / repo),
        frameworks=frozenset({Framework.CLAUDE}), path=tmp_path / repo / name,
        content_hash=content_hash)


def test_groups_and_badges(tmp_path):
    a = inst(tmp_path, "ra", "skill", "h1")
    b = inst(tmp_path, "rb", "skill", "h1")
    c = inst(tmp_path, "rc", "skill", "h2")
    store = ProvenanceStore(home=tmp_path / "home")
    store.record_deployment(instance_identity(b), "h1")   # unchanged
    store.record_deployment(instance_identity(c), "h1")   # edited since deploy
    scan = ScanResult(instances=[a, b, c])
    (group,) = compute_status(scan, store)
    assert group.kind is AssetKind.SKILL and group.name == "skill"
    assert not group.in_sync
    badges = {s.instance.container.label: s.badge for s in group.statuses}
    assert badges == {"ra": Badge.UNTRACKED, "rb": Badge.UNCHANGED,
                      "rc": Badge.EDITED}
    store.close()


def test_in_sync_group(tmp_path):
    a = inst(tmp_path, "ra", "s", "same")
    b = inst(tmp_path, "rb", "s", "same")
    store = ProvenanceStore(home=tmp_path / "home")
    (group,) = compute_status(ScanResult(instances=[a, b]), store)
    assert group.in_sync
    store.close()


def test_reconcile_marks_vanished_deployments(tmp_path):
    live = inst(tmp_path, "ra", "s", "h")
    store = ProvenanceStore(home=tmp_path / "home")
    store.record_deployment(instance_identity(live), "h")
    store.record_deployment("gone|claude|skill|ghost", "h")
    marked = reconcile(ScanResult(instances=[live]), store)
    assert marked == ["gone|claude|skill|ghost"]
    assert store.deployment("gone|claude|skill|ghost").defunct
    assert not store.deployment(instance_identity(live)).defunct
    store.close()


def test_reconcile_resurrects_returning_deployment(tmp_path):
    live = inst(tmp_path, "ra", "s", "h")
    store = ProvenanceStore(home=tmp_path / "home")
    store.record_deployment(instance_identity(live), "h")
    store.mark_defunct(instance_identity(live))
    assert store.deployment(instance_identity(live)).defunct

    reconcile(ScanResult(instances=[live]), store)

    rec = store.deployment(instance_identity(live))
    assert not rec.defunct
    (group,) = compute_status(ScanResult(instances=[live]), store)
    assert group.statuses[0].badge is Badge.UNCHANGED
    store.close()
