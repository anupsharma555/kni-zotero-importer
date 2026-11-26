"""Retrieve psychiatry journal searches as JSON for a Codex review."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlencode
from xml.etree.ElementTree import ParseError

from dotenv import load_dotenv
from requests import RequestException

from .models import PubMedRecord
from .pubmed_client import PubMedClient


SAVED_SEARCH_URL = "https://pubmed.ncbi.nlm.nih.gov/searches/7881832/?mode=full&sort=date"
JOURNALS = (
    "JAMA Psychiatry",
    "Am J Psychiatry",
    "Lancet Psychiatry",
    "World Psychiatry",
    "Br J Psychiatry",
    "J Clin Psychiatry",
    "Biol Psychiatry",
    "Mol Psychiatry",
    "Neuropsychopharmacology",
    "Prog Brain Res",
    "JMIR Ment Health",
    "J Affect Disord",
    "Bipolar Disord",
    "J Mood Anxiety Disord",
)
GENERAL_JOURNALS = (
    "Science",
    "Nature",
    "Nature Neuroscience",
    "Nature Medicine",
    "Nature Human Behaviour",
    "Science Translational Medicine",
    "Proc Natl Acad Sci U S A",
    "N Engl J Med",
    "Lancet",
    "JAMA",
    "BMJ",
    "Cell",
    "Neuron",
)
PSYCHIATRY_TERMS = (
    "psychiatr*[tiab]",
    '"mental health"[tiab]',
    "depression[tiab]",
    "depressive[tiab]",
    "antidepressant*[tiab]",
    '"bipolar disorder"[tiab]',
    "schizophren*[tiab]",
    "psychosis[tiab]",
    "psychotic[tiab]",
    "anxiety[tiab]",
    '"post-traumatic stress"[tiab]',
    '"posttraumatic stress"[tiab]',
    "PTSD[tiab]",
    '"obsessive-compulsive"[tiab]',
    "suicid*[tiab]",
    "addiction[ti]",
    '"substance use disorder"[tiab]',
    '"alcohol use disorder"[tiab]',
    '"opioid use disorder"[tiab]',
    '"eating disorder"[tiab]',
    "ADHD[tiab]",
    "autis*[tiab]",
)
LANES = ("specialty", "cross-disciplinary")


def watchlist_query(days: int, topic: str = "", lane: str = "specialty") -> str:
    if lane not in LANES:
        raise ValueError(f"Unknown watchlist lane: {lane}")
    selected_journals = JOURNALS if lane == "specialty" else GENERAL_JOURNALS
    journals = " OR ".join(f'"{journal}"[ta]' for journal in selected_journals)
    query = f'({journals}) AND "last {days} days"[crdt]'
    if lane == "cross-disciplinary":
        query += " AND (" + " OR ".join(PSYCHIATRY_TERMS) + ")"
    if topic.strip():
        query += f" AND ({topic.strip()})"
    return query


def retrieve(client: PubMedClient, query: str) -> list[PubMedRecord]:
    pmids = client.search_pmids(query)
    records = []
    batch_size = 100
    for start in range(0, len(pmids), batch_size):
        time.sleep(0.35)
        records.extend(client.fetch_batch(pmids[start:start + batch_size]))
    return records


def read_pubmed_export(path: Path) -> list[PubMedRecord]:
    # PubMed Save > PubMed and Citation Manager both use tagged records.
    records = {}
    for block in re.split(r"(?m)(?=^PMID-\s*\d+)", path.read_text(encoding="utf-8-sig")):
        fields: dict[str, list[str]] = {}
        active = ""
        for line in block.splitlines():
            match = re.match(r"^([A-Z0-9]{2,4})\s*-\s*(.*)$", line)
            if match:
                active, value = match.groups()
                fields.setdefault(active, []).append(value.rstrip())
            elif active and line.startswith("      "):
                fields[active][-1] += " " + line.strip()
        if "PMID" not in fields:
            continue
        pmid = fields["PMID"][0].strip()
        doi = next((value.removesuffix(" [doi]") for value in fields.get("LID", []) + fields.get("AID", []) if value.endswith(" [doi]")), "")
        first_author = next((value.strip() for tag in ("FAU", "AU", "CN") for value in fields.get(tag, []) if value.strip()), "")
        records[pmid] = PubMedRecord(
            pmid=pmid,
            title=" ".join(fields.get("TI", [])),
            abstract="\n\n".join(fields.get("AB", [])),
            journal=" ".join(fields.get("JT", fields.get("TA", []))),
            date=" ".join(fields.get("DP", [])),
            doi=doi,
            pmcid=" ".join(fields.get("PMC", [])),
            url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
            creators=[{"creatorType": "author", "name": first_author}] if first_author else [],
            article_types=fields.get("PT", []),
        )
    if not records:
        raise ValueError("No citations found in the export. Use PubMed format or Citation Manager.")
    if any(not record.title for record in records.values()):
        raise ValueError("The export contains citations with no title.")
    return list(records.values())


def article_data(record: PubMedRecord, titles_only: bool) -> dict:
    first_author = ""
    if record.creators:
        creator = record.creators[0]
        first_author = creator.get("name", "") or " ".join(
            part for part in (creator.get("firstName", ""), creator.get("lastName", "")) if part
        )
    article = {
        "pmid": record.pmid,
        "first_author": first_author,
        "title": record.title,
        "journal": record.journal,
        "date": record.date,
        "url": record.url,
    }
    if not titles_only:
        article.update(abstract=record.abstract, article_types=record.article_types, doi=record.doi, pmcid=record.pmcid)
    return article


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=30, help="PubMed create-date window (default: 30)")
    parser.add_argument("--lane", choices=LANES, default="specialty", help="Journal search lane (default: specialty)")
    parser.add_argument("--topic", default="", help="Optional PubMed expression, for example 'depress*[tiab]'")
    parser.add_argument("--titles", action="store_true", help="Output every matching title with its citation link")
    parser.add_argument("--url", action="store_true", help="Print a PubMed results URL without making an API request")
    parser.add_argument("--from-pubmed", type=Path, metavar="PATH", help="Read a PubMed-format or Citation Manager export for this query")
    parser.add_argument("--expected-count", type=int, help="Verify the export against the PubMed results count")
    args = parser.parse_args()
    if args.days < 1:
        parser.error("--days must be positive")

    query = watchlist_query(args.days, args.topic, args.lane)
    query_url = "https://pubmed.ncbi.nlm.nih.gov/?" + urlencode({"term": query, "sort": "date"})
    if args.url:
        print(query_url)
        return 0

    try:
        if args.from_pubmed:
            records = read_pubmed_export(args.from_pubmed)
            source = "PubMed export"
        else:
            load_dotenv()
            client = PubMedClient(
                api_key=os.getenv("NCBI_API_KEY", "").strip(),
                tool=os.getenv("NCBI_TOOL", "KNI_Zotero_Importer").strip() or "KNI_Zotero_Importer",
                email=os.getenv("NCBI_EMAIL", "").strip(),
            )
            records = retrieve(client, query)
            source = "NCBI E-utilities"
        if args.expected_count is not None and len(records) != args.expected_count:
            raise ValueError(f"Expected {args.expected_count} citations, retrieved {len(records)}.")
    except RequestException as error:
        print(f"PubMed API request failed ({type(error).__name__}). Use --url and a PubMed export.", file=sys.stderr)
        return 1
    except (OSError, ValueError, ParseError) as error:
        print(str(error), file=sys.stderr)
        return 1

    print(json.dumps({
        "source": source,
        "lane": args.lane,
        "query": query,
        "query_url": query_url,
        "saved_search_url": SAVED_SEARCH_URL if args.lane == "specialty" else None,
        "count": len(records),
        "articles": [article_data(record, args.titles) for record in records],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
