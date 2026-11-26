from src.importer import ImportRuntime, run_import_from_text_with_options
from src.models import ExistingItem


class FakeZotero:
    def __init__(self, *, existing_items=None, child_attachments=None):
        self.collections = {
            "SlackClinicalAI": "COLL1234",
            "FHD": "FHD12345",
            "Topic Collection": "TOPIC123",
        }
        self.existing_items = list(existing_items or [])
        self.child_attachments = child_attachments or {}
        self.created_items = []
        self.created_child_notes = []
        self.created_child_attachments = []
        self.updated_items = []

    def get_all_collections(self):
        return dict(self.collections)

    def get_all_top_level_items(self):
        return list(self.existing_items)

    def get_item_template(self, item_type):
        if item_type == "report":
            return {
                "itemType": "report",
                "title": "",
                "url": "",
                "DOI": "",
                "collections": [],
                "tags": [],
                "extra": "",
            }
        if item_type == "webpage":
            return {
                "itemType": "webpage",
                "title": "",
                "url": "",
                "accessDate": "",
                "collections": [],
                "tags": [],
                "extra": "",
            }
        raise AssertionError(f"unexpected template: {item_type}")

    def create_item(self, payload):
        key = f"ITEM{len(self.created_items) + 1}"
        saved = {"key": key, "version": 1, "data": dict(payload, key=key, version=1)}
        self.created_items.append(saved)
        return saved

    def update_item(self, payload):
        self.updated_items.append(payload)
        return {
            "key": payload["key"],
            "version": payload["version"] + 1,
            "data": dict(payload, title="Existing report", itemType="report"),
        }

    def create_child_note(self, parent_key, note_text):
        self.created_child_notes.append((parent_key, note_text))
        return {"key": "NOTE1", "version": 1, "data": {"itemType": "note", "note": note_text}}

    def create_child_attachment(self, parent_key, *, source, title="", content_type="", link_local_file=False):
        self.created_child_attachments.append(
            {
                "parent_key": parent_key,
                "source": source,
                "title": title,
                "content_type": content_type,
                "link_local_file": link_local_file,
            }
        )
        return {
            "key": f"ATT{len(self.created_child_attachments)}",
            "version": 1,
            "data": {"itemType": "attachment", "parentItem": parent_key, "filename": source.rsplit("/", 1)[-1]},
        }

    def get_child_notes(self, parent_key):
        return []

    def get_child_attachments(self, parent_key):
        return list(self.child_attachments.get(parent_key, []))


class FakePubMed:
    def fetch_by_pmid(self, pmid):
        return None


def _runtime(fake_zotero):
    return ImportRuntime(zotero=fake_zotero, pubmed=FakePubMed(), cache_store=None)


def test_dry_run_reports_attachment_without_creating_it():
    zotero = FakeZotero()
    text = """
Collection: SlackClinicalAI
Type: report
Title: Slack PDF backup
URL: https://example.org/source
Attachment: /tmp/slack-pdf-backup.pdf
"""

    report = run_import_from_text_with_options(text, dry_run=True, runtime=_runtime(zotero))

    assert report.errors == []
    assert report.results[0].action == "would-create"
    assert "1 attachment(s) would be added" in report.results[0].message
    assert zotero.created_items == []
    assert zotero.created_child_attachments == []


def test_live_import_creates_child_attachment_after_parent_item():
    zotero = FakeZotero()
    text = """
Collection: SlackClinicalAI
Type: report
Title: Slack PDF backup
URL: https://example.org/source
Attachment: /tmp/slack-pdf-backup.pdf
"""

    report = run_import_from_text_with_options(text, dry_run=False, runtime=_runtime(zotero))

    assert report.errors == []
    assert report.results[0].action == "created"
    assert report.results[0].item_key == "ITEM1"
    assert zotero.created_child_attachments == [
        {
            "parent_key": "ITEM1",
            "source": "/tmp/slack-pdf-backup.pdf",
            "title": "",
            "content_type": "",
            "link_local_file": False,
        }
    ]


def test_live_import_creates_item_in_multiple_collections():
    zotero = FakeZotero()
    text = """
Collections: FHD; Topic Collection
Type: report
Title: Multi-collection paper
URL: https://example.org/source
"""

    report = run_import_from_text_with_options(text, dry_run=False, runtime=_runtime(zotero))

    assert report.errors == []
    assert report.results[0].action == "created"
    assert report.results[0].collection_name == "FHD; Topic Collection"
    assert zotero.created_items[0]["data"]["collections"] == ["FHD12345", "TOPIC123"]


def test_existing_item_adds_missing_multiple_collection_memberships():
    existing = ExistingItem(
        key="EXIST1",
        version=3,
        item_type="report",
        data={
            "key": "EXIST1",
            "version": 3,
            "itemType": "report",
            "title": "Multi-collection paper",
            "collections": ["FHD12345"],
            "tags": [],
            "extra": "",
        },
        title="Multi-collection paper",
        title_norm="multi collection paper",
    )
    zotero = FakeZotero(existing_items=[existing])
    text = """
Collections: FHD; Topic Collection
Type: report
Title: Multi-collection paper
"""

    report = run_import_from_text_with_options(text, dry_run=False, runtime=_runtime(zotero))

    assert report.errors == []
    assert report.results[0].action == "updated"
    assert zotero.updated_items[0]["collections"] == ["FHD12345", "TOPIC123"]


def test_live_import_can_link_local_attachment_instead_of_uploading_file():
    zotero = FakeZotero()
    text = """
Collection: SlackClinicalAI
Type: report
Title: Slack PDF backup
URL: https://example.org/source
Attachment: /tmp/slack-pdf-backup.pdf
"""

    report = run_import_from_text_with_options(
        text,
        dry_run=False,
        runtime=_runtime(zotero),
        link_local_attachments=True,
    )

    assert report.errors == []
    assert report.results[0].action == "created"
    assert zotero.created_child_attachments == [
        {
            "parent_key": "ITEM1",
            "source": "/tmp/slack-pdf-backup.pdf",
            "title": "",
            "content_type": "",
            "link_local_file": True,
        }
    ]


def test_existing_item_skips_matching_child_attachment_filename():
    existing = ExistingItem(
        key="EXIST1",
        version=3,
        item_type="report",
        data={
            "key": "EXIST1",
            "version": 3,
            "itemType": "report",
            "title": "Slack PDF backup",
            "collections": ["COLL1234"],
            "tags": [],
            "extra": "",
        },
        title="Slack PDF backup",
        title_norm="slack pdf backup",
    )
    zotero = FakeZotero(
        existing_items=[existing],
        child_attachments={"EXIST1": [{"filename": "slack-pdf-backup.pdf"}]},
    )
    text = """
Collection: SlackClinicalAI
Type: report
Title: Slack PDF backup
Attachment: /tmp/slack-pdf-backup.pdf
"""

    report = run_import_from_text_with_options(text, dry_run=False, runtime=_runtime(zotero))

    assert report.errors == []
    assert report.results[0].action == "skipped"
    assert "attachments already present" in report.results[0].message
    assert zotero.created_child_attachments == []


def test_existing_item_skips_matching_linked_file_path():
    existing = ExistingItem(
        key="EXIST1",
        version=3,
        item_type="report",
        data={
            "key": "EXIST1",
            "version": 3,
            "itemType": "report",
            "title": "Slack PDF backup",
            "collections": ["COLL1234"],
            "tags": [],
            "extra": "",
        },
        title="Slack PDF backup",
        title_norm="slack pdf backup",
    )
    zotero = FakeZotero(
        existing_items=[existing],
        child_attachments={"EXIST1": [{"path": "/tmp/slack-pdf-backup.pdf"}]},
    )
    text = """
Collection: SlackClinicalAI
Type: report
Title: Slack PDF backup
Attachment: /tmp/slack-pdf-backup.pdf
"""

    report = run_import_from_text_with_options(text, dry_run=False, runtime=_runtime(zotero))

    assert report.errors == []
    assert report.results[0].action == "skipped"
    assert "attachments already present" in report.results[0].message
    assert zotero.created_child_attachments == []


def test_existing_item_updates_stale_title_and_url_from_import_entry():
    existing = ExistingItem(
        key="EXIST1",
        version=3,
        item_type="webpage",
        data={
            "key": "EXIST1",
            "version": 3,
            "itemType": "webpage",
            "title": "Old Slack fragment:",
            "url": "https://example.org/old",
            "DOI": "10.1234/canonical",
            "collections": ["COLL1234"],
            "tags": [],
            "extra": "",
        },
        title="Old Slack fragment:",
        title_norm="old slack fragment",
        doi="10.1234/canonical",
    )
    zotero = FakeZotero(existing_items=[existing])
    text = """
Collection: SlackClinicalAI
Type: webpage
Title: Canonical Article Title
URL: https://example.org/canonical
DOI: 10.1234/canonical
"""

    report = run_import_from_text_with_options(text, dry_run=False, runtime=_runtime(zotero))

    assert report.errors == []
    assert report.results[0].action == "updated"
    assert zotero.updated_items == [
        {
            "key": "EXIST1",
            "version": 3,
            "extra": "DOI: 10.1234/canonical",
            "title": "Canonical Article Title",
            "url": "https://example.org/canonical",
        }
    ]


def test_existing_item_does_not_skip_broken_imported_file_attachment():
    existing = ExistingItem(
        key="EXIST1",
        version=3,
        item_type="report",
        data={
            "key": "EXIST1",
            "version": 3,
            "itemType": "report",
            "title": "Slack PDF backup",
            "collections": ["COLL1234"],
            "tags": [],
            "extra": "",
        },
        title="Slack PDF backup",
        title_norm="slack pdf backup",
    )
    zotero = FakeZotero(
        existing_items=[existing],
        child_attachments={
            "EXIST1": [
                {
                    "linkMode": "imported_file",
                    "filename": "slack-pdf-backup.pdf",
                    "md5": None,
                    "mtime": None,
                }
            ]
        },
    )
    text = """
Collection: SlackClinicalAI
Type: report
Title: Slack PDF backup
Attachment: /tmp/slack-pdf-backup.pdf
"""

    report = run_import_from_text_with_options(
        text,
        dry_run=False,
        runtime=_runtime(zotero),
        link_local_attachments=True,
    )

    assert report.errors == []
    assert report.results[0].action == "updated"
    assert zotero.created_child_attachments == [
        {
            "parent_key": "EXIST1",
            "source": "/tmp/slack-pdf-backup.pdf",
            "title": "",
            "content_type": "",
            "link_local_file": True,
        }
    ]
