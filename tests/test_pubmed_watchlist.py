import sys
from urllib.parse import parse_qs, urlparse

from src import pubmed_watchlist
from src.models import PubMedRecord


def test_cross_disciplinary_query_combines_journals_psychiatry_and_topic() -> None:
    query = pubmed_watchlist.watchlist_query(7, "ketamine[tiab]", "cross-disciplinary")

    assert '"Nature Neuroscience"[ta]' in query
    assert '"Proc Natl Acad Sci U S A"[ta]' in query
    assert '"N Engl J Med"[ta]' in query
    assert '"JAMA Psychiatry"[ta]' not in query
    assert '"last 7 days"[crdt]' in query
    assert '"mental health"[tiab]' in query
    assert '"bipolar disorder"[tiab]' in query
    assert "bipolar[tiab]" not in query
    assert "depress*[tiab]" not in query
    assert query.endswith("AND (ketamine[tiab])")


def test_specialty_query_stays_unchanged() -> None:
    query = pubmed_watchlist.watchlist_query(30)

    assert '"JAMA Psychiatry"[ta]' in query
    assert '"N Engl J Med"[ta]' not in query
    assert "[tiab]" not in query
    assert query.endswith('AND "last 30 days"[crdt]')


def test_cross_disciplinary_cli_emits_query_url_without_network(monkeypatch, capsys) -> None:
    monkeypatch.setattr(sys, "argv", ["pubmed_watchlist", "--lane", "cross-disciplinary", "--topic", "depression[tiab]", "--url"])

    assert pubmed_watchlist.main() == 0
    url = capsys.readouterr().out.strip()
    query = parse_qs(urlparse(url).query)["term"][0]
    assert query == pubmed_watchlist.watchlist_query(30, "depression[tiab]", "cross-disciplinary")
    assert parse_qs(urlparse(url).query)["sort"] == ["date"]


def test_article_data_includes_first_author_from_api_record() -> None:
    record = PubMedRecord(
        pmid="11111111",
        title="Example study",
        journal="Example Journal",
        url="https://pubmed.ncbi.nlm.nih.gov/11111111/",
        creators=[{"creatorType": "author", "firstName": "Jane", "lastName": "Example"}],
    )

    article = pubmed_watchlist.article_data(record, titles_only=True)

    assert article["first_author"] == "Jane Example"
    assert article["title"] == "Example study"
    assert article["url"] == "https://pubmed.ncbi.nlm.nih.gov/11111111/"


def test_pubmed_export_keeps_first_author_for_fallback(tmp_path) -> None:
    export = tmp_path / "articles.nbib"
    export.write_text(
        "PMID- 11111111\nTI  - First \n      example\nJT  - Example Journal\nFAU - Example, Jane\n\n"
        "PMID- 22222222\nTI  - Second example\nJT  - Example Journal\nAU  - Sample A\n"
    )

    articles = [pubmed_watchlist.article_data(record, titles_only=True) for record in pubmed_watchlist.read_pubmed_export(export)]

    assert [article["first_author"] for article in articles] == ["Example, Jane", "Sample A"]
    assert articles[0]["title"] == "First example"
