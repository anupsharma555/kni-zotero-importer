from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any

import requests

from .http_utils import build_retry_session
from .models import PubMedRecord


class PubMedClient:
    def __init__(self, api_key: str = "", tool: str = "KNI_Zotero_Importer", email: str = "", session: requests.Session | None = None) -> None:
        self.api_key = api_key
        self.tool = tool
        self.email = email
        self.session = session or build_retry_session()

    def fetch_by_pmid(self, pmid: str) -> PubMedRecord | None:
        root = self._fetch_xml(pmid)
        article = root.find(".//PubmedArticle")
        return _parse_article(article, pmid) if article is not None else None

    def search_pmids(self, query: str) -> list[str]:
        params = self._params(term=query, retmode="json", retmax=10_000)
        response = self.session.get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi", params=params, timeout=30)
        response.raise_for_status()
        result = response.json().get("esearchresult", {})
        if result.get("errorlist") or result.get("warninglist", {}).get("phrasesnotfound"):
            raise ValueError("PubMed could not interpret one or more search terms.")
        pmids = list(dict.fromkeys(result.get("idlist", [])))
        if int(result.get("count", -1)) != len(pmids):
            raise ValueError("PubMed returned an incomplete PMID list. Use a shorter date window.")
        return pmids

    def fetch_batch(self, pmids: list[str]) -> list[PubMedRecord]:
        if not pmids:
            return []
        root = self._fetch_xml(",".join(pmids))
        records = {}
        for article in root.findall(".//PubmedArticle"):
            pmid = _node_text(article.find("./MedlineCitation/PMID"))
            records[pmid] = _parse_article(article, pmid)
        if any(pmid not in records for pmid in pmids):
            raise ValueError("PubMed returned an incomplete citation batch.")
        return [records[pmid] for pmid in pmids]

    def _fetch_xml(self, ids: str) -> ET.Element:
        params = self._params(id=ids, retmode="xml")
        response = self.session.get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi", params=params, timeout=30)
        response.raise_for_status()
        return ET.fromstring(response.text)

    def _params(self, **fields: Any) -> dict[str, Any]:
        params: dict[str, Any] = {
            "db": "pubmed",
            "tool": self.tool,
            **fields,
        }
        if self.api_key:
            params["api_key"] = self.api_key
        if self.email:
            params["email"] = self.email
        return params

    def find_pmid_by_doi(self, doi: str) -> str:
        if not doi.strip():
            return ""
        params = self._params(term=f"{doi.strip()}[AID]", retmode="json")
        response = self.session.get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi", params=params, timeout=30)
        response.raise_for_status()
        payload = response.json()
        ids = payload.get("esearchresult", {}).get("idlist", [])
        return str(ids[0]) if ids else ""


def _parse_article(article: ET.Element, pmid: str) -> PubMedRecord:
    abstract_parts = [_node_text(node) for node in article.findall(".//Article/Abstract/AbstractText")]
    identifiers = {
        (node.get("IdType") or "").lower(): _node_text(node)
        for node in article.findall("./PubmedData/ArticleIdList/ArticleId")
    }
    return PubMedRecord(
        pmid=pmid,
        title=_node_text(article.find(".//Article/ArticleTitle")),
        abstract="\n\n".join(part for part in abstract_parts if part),
        journal=_node_text(article.find(".//Journal/Title")),
        volume=_node_text(article.find(".//JournalIssue/Volume")),
        issue=_node_text(article.find(".//JournalIssue/Issue")),
        pages=_node_text(article.find(".//Pagination/MedlinePgn")),
        date=_extract_pub_date(article),
        doi=identifiers.get("doi", ""),
        pmcid=identifiers.get("pmc", ""),
        url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
        creators=_extract_creators(article),
        article_types=[_node_text(node) for node in article.findall(".//Article/PublicationTypeList/PublicationType")],
    )


def _node_text(node: ET.Element | None) -> str:
    if node is None:
        return ""
    return "".join(node.itertext()).strip()


def _extract_pub_date(article: ET.Element) -> str:
    year = _node_text(article.find(".//JournalIssue/PubDate/Year"))
    month = _node_text(article.find(".//JournalIssue/PubDate/Month"))
    day = _node_text(article.find(".//JournalIssue/PubDate/Day"))
    medline = _node_text(article.find(".//JournalIssue/PubDate/MedlineDate"))
    if year:
        return "-".join(part for part in [year, month, day] if part)
    return medline


def _extract_creators(article: ET.Element) -> list[dict[str, str]]:
    creators: list[dict[str, str]] = []
    for author in article.findall(".//AuthorList/Author"):
        collective = _node_text(author.find("CollectiveName"))
        if collective:
            creators.append({"creatorType": "author", "name": collective})
            continue
        last_name = _node_text(author.find("LastName"))
        fore_name = _node_text(author.find("ForeName"))
        if last_name or fore_name:
            creators.append({"creatorType": "author", "firstName": fore_name, "lastName": last_name})
    return creators
