import json

from src.importer import (
    ImportRuntime,
    cleanup_collection_from_report,
    cleanup_collection_to_keep_keys,
    cleanup_duplicate_child_items,
)
from src.models import ExistingItem


class FakeZotero:
    def __init__(self):
        self.collections = {"SlackClinicalAI": "COLL1234"}
        self.updated_items = []
        self.deleted_items = []
        self.existing_items = [
            ExistingItem(
                key="OLD123",
                version=7,
                item_type="webpage",
                data={
                    "key": "OLD123",
                    "version": 7,
                    "itemType": "webpage",
                    "title": "Old summary item",
                    "collections": ["COLL1234", "OTHER999"],
                    "tags": [],
                    "extra": "",
                },
                title="Old summary item",
                title_norm="old summary item",
            ),
            ExistingItem(
                key="KEEP123",
                version=3,
                item_type="report",
                data={
                    "key": "KEEP123",
                    "version": 3,
                    "itemType": "report",
                    "title": "Archive parent item",
                    "collections": ["COLL1234"],
                    "tags": [],
                    "extra": "",
                },
                title="Archive parent item",
                title_norm="archive parent item",
            ),
        ]
        self.children = {
            "PARENT1": [
                {
                    "key": "LINKED1",
                    "version": 9,
                    "data": {
                        "key": "LINKED1",
                        "version": 9,
                        "itemType": "attachment",
                        "linkMode": "linked_file",
                        "title": "paper.pdf",
                        "path": "/tmp/paper.pdf",
                    },
                },
                {
                    "key": "STALE1",
                    "version": 3,
                    "data": {
                        "key": "STALE1",
                        "version": 3,
                        "itemType": "attachment",
                        "linkMode": "imported_file",
                        "title": "paper.pdf",
                        "filename": "paper.pdf",
                    },
                },
                {
                    "key": "NOTE_NEW",
                    "version": 8,
                    "data": {
                        "key": "NOTE_NEW",
                        "version": 8,
                        "itemType": "note",
                        "note": "<p>Clinical AI source-card handoff from sources/clinical_ai/cards/card-a.md. Source ID: clinical_ai_123.</p>",
                    },
                },
                {
                    "key": "NOTE_OLD",
                    "version": 2,
                    "data": {
                        "key": "NOTE_OLD",
                        "version": 2,
                        "itemType": "note",
                        "note": "<p>Clinical AI source-card handoff from sources/clinical_ai/cards/card-a.md. Source ID: clinical_ai_123.</p>",
                    },
                },
                {
                    "key": "KEEP_URL",
                    "version": 1,
                    "data": {
                        "key": "KEEP_URL",
                        "version": 1,
                        "itemType": "attachment",
                        "linkMode": "linked_url",
                        "title": "supplement",
                        "url": "https://example.org/supplement",
                    },
                },
            ]
        }

    def get_all_collections(self):
        return dict(self.collections)

    def get_all_top_level_items(self):
        return list(self.existing_items)

    def update_item(self, payload):
        self.updated_items.append(payload)
        return {
            "key": payload["key"],
            "version": payload["version"] + 1,
            "data": {
                "key": payload["key"],
                "version": payload["version"] + 1,
                "itemType": "webpage",
                "title": "Old summary item",
                "collections": payload["collections"],
                "tags": [],
                "extra": "",
            },
        }

    def get_child_items(self, parent_key):
        return list(self.children.get(parent_key, []))

    def delete_item(self, item_key, version):
        self.deleted_items.append({"key": item_key, "version": version})


class FakePubMed:
    def fetch_by_pmid(self, pmid):
        return None


def _runtime(fake_zotero):
    return ImportRuntime(zotero=fake_zotero, pubmed=FakePubMed(), cache_store=None)


def _write_cleanup_report(path):
    path.write_text(
        json.dumps(
            {
                "collection": "SlackClinicalAI",
                "items": [
                    {"title": "Old summary item", "zotero_item_key": "OLD123"},
                    {"title": "Missing old item", "zotero_item_key": "MISSING1"},
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )


def test_cleanup_collection_from_report_dry_run_does_not_update_items(tmp_path):
    report_path = tmp_path / "cleanup.json"
    _write_cleanup_report(report_path)
    zotero = FakeZotero()

    report = cleanup_collection_from_report(report_path, dry_run=True, runtime=_runtime(zotero))

    assert report.errors == []
    actions = {result.item_key: result.action for result in report.results}
    assert actions["OLD123"] == "would-remove-from-collection"
    assert actions["MISSING1"] == "skipped"
    assert zotero.updated_items == []


def test_cleanup_collection_from_report_removes_membership_without_deleting_item(tmp_path):
    report_path = tmp_path / "cleanup.json"
    _write_cleanup_report(report_path)
    zotero = FakeZotero()

    report = cleanup_collection_from_report(report_path, dry_run=False, runtime=_runtime(zotero))

    assert report.errors == []
    actions = {result.item_key: result.action for result in report.results}
    assert actions["OLD123"] == "removed-from-collection"
    assert zotero.updated_items == [
        {
            "key": "OLD123",
            "version": 7,
            "collections": ["OTHER999"],
        }
    ]


def test_cleanup_collection_to_keep_keys_removes_unlisted_members_only():
    zotero = FakeZotero()

    report = cleanup_collection_to_keep_keys(
        "SlackClinicalAI",
        ["KEEP123"],
        dry_run=False,
        runtime=_runtime(zotero),
    )

    actions = {result.item_key: result.action for result in report.results}
    assert actions["KEEP123"] == "kept"
    assert actions["OLD123"] == "removed-from-collection"
    assert zotero.updated_items == [
        {
            "key": "OLD123",
            "version": 7,
            "collections": ["OTHER999"],
        }
    ]


def test_cleanup_collection_to_keep_keys_requires_keep_keys():
    zotero = FakeZotero()

    try:
        cleanup_collection_to_keep_keys("SlackClinicalAI", [], dry_run=True, runtime=_runtime(zotero))
    except ValueError as exc:
        assert "keep item key" in str(exc)
    else:
        raise AssertionError("expected keep-key validation failure")


def test_cleanup_duplicate_child_items_dry_run_keeps_preferred_children():
    zotero = FakeZotero()

    report = cleanup_duplicate_child_items(["PARENT1"], dry_run=True, runtime=_runtime(zotero))

    actions = {result.item_key: result.action for result in report.results}
    assert actions["STALE1"] == "would-delete-child"
    assert actions["NOTE_OLD"] == "would-delete-child"
    assert actions["PARENT1"] == "reviewed-children"
    assert "LINKED1" not in actions
    assert "NOTE_NEW" not in actions
    assert "KEEP_URL" not in actions
    assert zotero.deleted_items == []


def test_cleanup_duplicate_child_items_deletes_only_duplicate_children():
    zotero = FakeZotero()

    report = cleanup_duplicate_child_items(["PARENT1"], dry_run=False, runtime=_runtime(zotero))

    assert report.errors == []
    assert zotero.deleted_items == [
        {"key": "STALE1", "version": 3},
        {"key": "NOTE_OLD", "version": 2},
    ]


def test_cleanup_duplicate_child_items_requires_parent_keys():
    zotero = FakeZotero()

    try:
        cleanup_duplicate_child_items([], dry_run=True, runtime=_runtime(zotero))
    except ValueError as exc:
        assert "parent item key" in str(exc)
    else:
        raise AssertionError("expected parent-key validation failure")
