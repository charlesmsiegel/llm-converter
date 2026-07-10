"""Drift computation: live scan + provenance decoration (spec §4). All disk
truth comes from the scan; the store only adds authorship badges."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from assetdeck.core.model import AssetInstance, AssetKind
from assetdeck.core.provenance import ProvenanceStore, instance_identity
from assetdeck.core.scanner import ScanResult


class Badge(StrEnum):
    UNCHANGED = "unchanged"
    EDITED = "edited"
    UNTRACKED = "untracked"


@dataclass
class InstanceStatus:
    instance: AssetInstance
    badge: Badge
    deployed_at: str | None


@dataclass
class AssetGroup:
    kind: AssetKind
    name: str
    statuses: list[InstanceStatus]
    in_sync: bool


def compute_status(scan: ScanResult, store: ProvenanceStore) -> list[AssetGroup]:
    grouped: dict[tuple[AssetKind, str], list[AssetInstance]] = {}
    for inst in scan.instances:
        grouped.setdefault((inst.kind, inst.name), []).append(inst)
    groups = []
    for (kind, name), instances in sorted(
            grouped.items(), key=lambda kv: (kv[0][0].value, kv[0][1])):
        statuses = []
        for inst in instances:
            rec = store.deployment(instance_identity(inst))
            if rec is None or rec.defunct:
                badge, deployed_at = Badge.UNTRACKED, None
            elif rec.content_hash == inst.content_hash:
                badge, deployed_at = Badge.UNCHANGED, rec.deployed_at
            else:
                badge, deployed_at = Badge.EDITED, rec.deployed_at
            statuses.append(InstanceStatus(inst, badge, deployed_at))
        hashes = {i.content_hash for i in instances}
        groups.append(AssetGroup(kind, name, statuses, in_sync=len(hashes) == 1))
    return groups


def reconcile(scan: ScanResult, store: ProvenanceStore) -> list[str]:
    live = {instance_identity(i) for i in scan.instances}
    for identity in store.defunct_identities():
        if identity in live:
            store.clear_defunct(identity)
    marked = []
    for identity in store.deployment_identities():
        if identity not in live:
            store.mark_defunct(identity)
            marked.append(identity)
    return marked
