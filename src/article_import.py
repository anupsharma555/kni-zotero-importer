from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Iterable

import requests

from .http_utils import build_retry_session
from .pubmed_client import PubMedClient


@dataclass(slots=True)
class ArticleMetadata:
    url: str
    title: str = ""
    doi: str = ""
    keywords: list[str] = field(default_factory=list)


class _MetadataParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.meta: dict[str, list[str]] = {}
        self.title_parts: list[str] = []
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "title":
            self._in_title = True
            return
        if tag.lower() != "meta":
            return

        values = {key.lower(): value or "" for key, value in attrs}
        name = values.get("name") or values.get("property")
        content = values.get("content", "").strip()
        if name and content:
            self.meta.setdefault(name.lower(), []).append(content)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)


def fetch_article_metadata(url: str, session: requests.Session | None = None) -> ArticleMetadata:
    request_session = session or build_retry_session()
    response = request_session.get(url, timeout=30)
    response.raise_for_status()

    parser = _MetadataParser()
    parser.feed(response.text)

    title = _first_meta(parser, "citation_title", "dc.title", "og:title") or " ".join(parser.title_parts).strip()
    doi = _normalize_doi(_first_meta(parser, "citation_doi", "dc.identifier"))
    keywords = _split_keywords(_first_meta(parser, "citation_keywords", "keywords", "dc.subject"))
    final_url = getattr(response, "url", None) or url
    return ArticleMetadata(url=final_url, title=title.strip(), doi=doi, keywords=keywords)


def build_article_import_text(
    *,
    url: str,
    collection: str | Iterable[str],
    tags: Iterable[str] | str | None = None,
    note: str = "",
    session: requests.Session | None = None,
    pubmed: PubMedClient | None = None,
) -> str:
    metadata = fetch_article_metadata(url, session=session)
    pubmed_client = pubmed or PubMedClient()
    pmid = pubmed_client.find_pmid_by_doi(metadata.doi) if metadata.doi else ""
    tag_values = _normalize_tags(tags) if tags is not None else metadata.keywords

    collection_names = _normalize_collections(collection)
    collection_label = "Collections" if len(collection_names) > 1 else "Collection"
    lines = [f"{collection_label}: {'; '.join(collection_names)}"]
    if pmid:
        lines.append(f"PMID: {pmid}")
    else:
        lines.append("Type: journal article")
    if metadata.title:
        lines.append(f"Title: {metadata.title}")
    if metadata.doi:
        lines.append(f"DOI: {metadata.doi}")
    lines.append(f"URL: {metadata.url}")
    if tag_values:
        lines.append(f"Tags: {'; '.join(tag_values)}")
    if note.strip():
        lines.append(f"Note: {note.strip()}")
    return "\n".join(lines) + "\n"


def _first_meta(parser: _MetadataParser, *keys: str) -> str:
    for key in keys:
        values = parser.meta.get(key.lower())
        if values:
            return values[0].strip()
    return ""


def _normalize_doi(value: str) -> str:
    cleaned = value.strip()
    if cleaned.lower().startswith("doi:"):
        cleaned = cleaned.split(":", 1)[1].strip()
    return cleaned


def _split_keywords(value: str) -> list[str]:
    if not value:
        return []
    return _normalize_tags(value.replace(",", ";").split(";"))


def _normalize_collections(collection: str | Iterable[str]) -> list[str]:
    raw_parts = collection.split(";") if isinstance(collection, str) else collection
    collections: list[str] = []
    seen: set[str] = set()
    for raw in raw_parts:
        cleaned = str(raw).strip()
        if cleaned and cleaned.lower() not in seen:
            collections.append(cleaned)
            seen.add(cleaned.lower())
    return collections


def _normalize_tags(tags: Iterable[str] | str) -> list[str]:
    raw_parts = tags.replace(",", ";").split(";") if isinstance(tags, str) else tags
    normalized: list[str] = []
    seen: set[str] = set()
    for raw in raw_parts:
        cleaned = str(raw).strip()
        if cleaned and cleaned.lower() not in seen:
            normalized.append(cleaned)
            seen.add(cleaned.lower())
    return normalized
