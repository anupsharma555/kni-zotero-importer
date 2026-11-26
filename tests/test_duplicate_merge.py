from __future__ import annotations

import hashlib
import json
from pathlib import Path

from src.duplicate_merge import execute_duplicate_merge_plan, validate_duplicate_merge_plan
from src.importer import ImportRuntime
from src.models import ExistingItem


class FakeZotero:
    def __init__(self, *, survivor_version: int = 2) -> None:
        self._items_cache = None
        self.items = [
            ExistingItem("KEEP", survivor_version, "journalArticle", {}, title="Keep"),
            ExistingItem("DROP", 3, "journalArticle", {}, title="Drop"),
        ]
        self.children = {"DROP": [{
            "key": "NOTE1",
            "version": 4,
            "data": {"itemType": "note", "parentItem": "DROP", "note": "body"},
        }]}
        self.trashed = {}
        self.update_payloads = []

    def get_all_top_level_items(self):
        return [item for item in self.items if item.key not in self.trashed]

    def get_library_version(self):
        return 10

    def get_child_items(self, parent_key):
        return [
            child
            for children in self.children.values()
            for child in children
            if child["data"].get("parentItem") == parent_key
        ]

    def update_item(self, payload):
        self.update_payloads.append(dict(payload))
        key = payload["key"]
        if "parentItem" in payload:
            for children in self.children.values():
                for child in children:
                    if child["key"] == key:
                        assert child["version"] == payload["version"]
                        child["version"] += 1
                        child["data"]["parentItem"] = payload["parentItem"]
                        return {"key": key, "version": child["version"], "data": child["data"]}
        if payload.get("deleted") == 1:
            parent = next(item for item in self.items if item.key == key)
            assert parent.version == payload["version"]
            parent.version += 1
            self.trashed[key] = {
                "key": key,
                "version": parent.version,
                "data": {"itemType": parent.item_type, "deleted": 1},
            }
            return self.trashed[key]
        raise AssertionError(f"unexpected update: {payload}")

    def get_trashed_items(self):
        return list(self.trashed.values())


class FakePubMed:
    pass


def _plan(path: Path) -> Path:
    identity = "sha256:" + hashlib.sha256(b"body").hexdigest()
    payload = {
        "plan_version": "zotero-duplicate-merge-plan-v1",
        "library_version": "10",
        "read_only_plan": True,
        "live_zotero_changes_performed": False,
        "execution_requires_safe_delete_approvals": True,
        "problems": [],
        "excluded_manual_groups": [],
        "operations": [{
            "duplicate_group_id": "dup-1",
            "survivor": {"item_key": "KEEP", "expected_version": 2},
            "merge_parents": [{"item_key": "DROP", "expected_version": 3}],
            "metadata_updates": {"canonical_title": "", "add_collection_keys": [], "add_tags": []},
            "attachment_actions": [],
            "note_actions": [{
                "child_key": "NOTE1",
                "expected_version": 4,
                "source_parent_key": "DROP",
                "identity": identity,
                "action": "transfer_to_survivor_before_trash",
            }],
            "trash_parent_keys_after_preservation": ["DROP"],
        }],
        "summary": {
            "merge_operation_count": 1,
            "survivor_count": 1,
            "parent_records_to_trash_count": 1,
            "collection_memberships_to_add_count": 0,
            "tags_to_add_count": 0,
            "attachments_to_transfer_count": 0,
            "duplicate_attachments_to_discard_count": 0,
            "notes_to_transfer_count": 1,
            "duplicate_notes_to_discard_count": 0,
        },
    }
    payload["plan_checksum_sha256"] = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_dry_run_validates_without_writes(tmp_path):
    runtime = ImportRuntime(FakeZotero(), FakePubMed())
    receipt = validate_duplicate_merge_plan(_plan(tmp_path / "plan.json"), runtime=runtime)
    assert receipt["validated"] is True
    assert receipt["live_zotero_write_performed"] is False
    assert receipt["verified_child_count"] == 1


def test_dry_run_fails_closed_on_stale_parent_version(tmp_path):
    runtime = ImportRuntime(FakeZotero(survivor_version=9), FakePubMed())
    receipt = validate_duplicate_merge_plan(_plan(tmp_path / "plan.json"), runtime=runtime)
    assert receipt["validated"] is False
    assert "version mismatch" in receipt["errors"][0]


def test_live_execution_transfers_child_then_uses_reversible_trash(tmp_path):
    zotero = FakeZotero()
    runtime = ImportRuntime(zotero, FakePubMed())
    journal = execute_duplicate_merge_plan(
        _plan(tmp_path / "plan.json"),
        journal_path=tmp_path / "journal.json",
        runtime=runtime,
        confirm_reversible_trash=True,
    )
    assert journal["status"] == "complete"
    assert journal["permanent_deletion_performed"] is False
    assert zotero.update_payloads == [
        {"key": "NOTE1", "version": 4, "parentItem": "KEEP"},
        {"key": "DROP", "version": 3, "deleted": 1},
    ]
    assert journal["verification"]["transferred_children_verified_count"] == 1
