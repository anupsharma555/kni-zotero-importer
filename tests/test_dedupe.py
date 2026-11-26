from src.dedupe import find_duplicate, normalize_title
from src.models import ExistingItem, ImportEntry


def test_title_match_with_same_url_is_duplicate():
    existing = ExistingItem(
        key="ITEM1",
        version=1,
        item_type="webpage",
        data={"title": "Healthcare AI in Psychiatry", "url": "https://example.test/article?utm_source=slack"},
        title="Healthcare AI in Psychiatry",
        title_norm=normalize_title("Healthcare AI in Psychiatry"),
    )
    entry = ImportEntry(
        collection_name="SlackClinicalAI",
        title="Healthcare AI in Psychiatry",
        url="https://example.test/article",
    )

    assert find_duplicate(entry, None, _index([existing])) == existing


def test_title_match_with_different_url_is_not_duplicate():
    existing = ExistingItem(
        key="ITEM1",
        version=1,
        item_type="webpage",
        data={"title": "Healthcare AI in Psychiatry", "url": "https://example.test/article-a"},
        title="Healthcare AI in Psychiatry",
        title_norm=normalize_title("Healthcare AI in Psychiatry"),
    )
    entry = ImportEntry(
        collection_name="SlackClinicalAI",
        title="Healthcare AI in Psychiatry",
        url="https://example.test/article-b",
    )

    assert find_duplicate(entry, None, _index([existing])) is None


def test_title_match_with_multiple_existing_urls_returns_matching_url():
    first = ExistingItem(
        key="ITEM1",
        version=1,
        item_type="webpage",
        data={"title": "Healthcare AI in Psychiatry", "url": "https://example.test/article-a"},
        title="Healthcare AI in Psychiatry",
        title_norm=normalize_title("Healthcare AI in Psychiatry"),
    )
    second = ExistingItem(
        key="ITEM2",
        version=1,
        item_type="webpage",
        data={"title": "Healthcare AI in Psychiatry", "url": "https://example.test/article-b"},
        title="Healthcare AI in Psychiatry",
        title_norm=normalize_title("Healthcare AI in Psychiatry"),
    )
    entry = ImportEntry(
        collection_name="SlackClinicalAI",
        title="Healthcare AI in Psychiatry",
        url="https://example.test/article-a",
    )

    assert find_duplicate(entry, None, _index([first, second])) == first


def _index(items):
    from src.dedupe import ItemIndex

    return ItemIndex(items)
