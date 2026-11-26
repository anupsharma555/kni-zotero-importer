from src.article_import import build_article_import_text


class FakeResponse:
    def __init__(self, text, url="https://example.org/article") -> None:
        self.text = text
        self.url = url

    def raise_for_status(self) -> None:
        return None


class FakeSession:
    def get(self, url, timeout=30):
        return FakeResponse(
            """
            <html>
              <head>
                <meta name="citation_title" content="Using AI to Detect Psychosis Relapse: Scoping Review">
                <meta name="citation_doi" content="10.2196/92192">
                <meta name="keywords" content="artificial intelligence; psychosis; digital phenotyping">
              </head>
            </html>
            """,
            url=url,
        )


class FakePubMed:
    def find_pmid_by_doi(self, doi: str) -> str:
        assert doi == "10.2196/92192"
        return "42302167"


def test_build_article_import_text_uses_metadata_pmid_and_note() -> None:
    text = build_article_import_text(
        url="https://mental.jmir.org/2026/1/e92192/",
        collection="KNI 10 - AI, Digital Phenotyping & Psychiatric Monitoring",
        tags="artificial intelligence; digital phenotyping",
        note="Semi-detailed summary.",
        session=FakeSession(),
        pubmed=FakePubMed(),
    )

    assert "Collection: KNI 10 - AI, Digital Phenotyping & Psychiatric Monitoring" in text
    assert "PMID: 42302167" in text
    assert "Title: Using AI to Detect Psychosis Relapse: Scoping Review" in text
    assert "DOI: 10.2196/92192" in text
    assert "Tags: artificial intelligence; digital phenotyping" in text
    assert "Note: Semi-detailed summary." in text


def test_build_article_import_text_accepts_multiple_collections() -> None:
    text = build_article_import_text(
        url="https://mental.jmir.org/2026/1/e92192/",
        collection=["FHD", "KNI 10 - AI, Digital Phenotyping & Psychiatric Monitoring"],
        session=FakeSession(),
        pubmed=FakePubMed(),
    )

    assert "Collections: FHD; KNI 10 - AI, Digital Phenotyping & Psychiatric Monitoring" in text
