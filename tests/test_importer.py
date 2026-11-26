import csv

from src.importer import ImportRuntime, _write_csv
from src.models import ExistingItem, ImportResult


def test_write_csv_includes_raw_block_for_error_rows(tmp_path) -> None:
    path = tmp_path / "errors.csv"
    raw_block = "\n".join(
        [
            "Collection: FDA",
            "Type: webpage",
            "Title: FDA Announces Major Steps to Implement Real-Time Clinical Trials",
            "URL: https://www.fda.gov/news-events/press-announcements/fda-announces-major-steps-implement-real-time-clinical-trials",
        ]
    )
    rows = [
        ImportResult(
            index=1,
            status="error",
            action="failed",
            collection_name="FDA",
            title="FDA Announces Major Steps to Implement Real-Time Clinical Trials",
            message="Collection not found",
            raw_block=raw_block,
        )
    ]

    _write_csv(path, rows)

    with path.open(encoding="utf-8", newline="") as handle:
        written = list(csv.DictReader(handle))

    assert written[0]["raw_block"] == raw_block


class FakeRefreshZotero:
    def __init__(self) -> None:
        self._collections_cache = {"Stale": "STALE123"}
        self._items_cache = ["stale-item"]
        self.collections_requested_with_clear_cache = False
        self.items_requested_with_clear_cache = False

    def get_all_collections(self):
        self.collections_requested_with_clear_cache = self._collections_cache is None
        return {"Live": "LIVE1234"}

    def get_all_top_level_items(self):
        self.items_requested_with_clear_cache = self._items_cache is None
        return [
            ExistingItem(
                key="ITEM1234",
                version=2,
                item_type="journalArticle",
                data={"title": "Live item", "collections": ["LIVE1234"]},
                title="Live item",
                title_norm="live item",
            )
        ]


def test_refresh_clears_seeded_client_caches_before_loading() -> None:
    zotero = FakeRefreshZotero()
    runtime = ImportRuntime(zotero=zotero, pubmed=object(), cache_store=None)

    runtime.refresh()

    assert zotero.collections_requested_with_clear_cache is True
    assert zotero.items_requested_with_clear_cache is True
    assert runtime.resolver.resolve("Live").key == "LIVE1234"
    assert runtime.item_index.items[0].key == "ITEM1234"
