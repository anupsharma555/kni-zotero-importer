---
name: zotero-pubmed-watchlist-run
description: Query the specialty psychiatry and cross-disciplinary journal PubMed watchlists from Codex, rank papers, list topic matches, open saved searches, or prepare selected PMIDs for Zotero.
---

# PubMed Psychiatry Watchlists

## Dispatch

- **Choose the lane**. `specialty` is the original 14-journal search. `cross-disciplinary` covers 13 general medicine and neuroscience journals with a psychiatry keyword clause. Use the named lane, or both for an unqualified watchlist request. When combining them, deduplicate by PMID and report each lane's count and the combined count.
- **Run or rank**. Retrieve the complete result set for each selected lane and rank the top 10 by default. Use the requested day window or number of picks when specified. Screen all titles, then read abstracts for plausible candidates. Never treat one results page or a sample as the whole pool.
- **List every match for a topic**. Add the requested PubMed clause to each selected lane and return every matched title with its PubMed link and each lane's count. For depression in the specialty lane, start with `depress*[tiab]`; in the cross-disciplinary lane use `(depression[tiab] OR depressive[tiab])` to avoid unrelated uses of “depress.” For literal words in titles, use `[ti]`. Respect explicit PubMed syntax supplied by the user. Group long results without dropping matches; deduplicate by PMID when combining lanes.
- **Show or open a search**. Report the count and query link; list every title when requested. Open the compiled `query_url` for a topic or day-window variant. The 30-day baselines are saved in My NCBI as **Psychiatry Watchlist - New in PubMed (30 days)** and **Psychiatry in Top General Journals - 30 Days**. The CLI supplies the specialty saved-search URL; locate the general-journal search by name in My NCBI. Verify the page loaded. On macOS outside computer-use sessions, use `open -a 'Google Chrome' <url>` when asked to open a search.

## Retrieve records

Run from this repository root with `.venv/bin/python` when present; otherwise use `python3`.

```sh
.venv/bin/python -m src.pubmed_watchlist --lane specialty
.venv/bin/python -m src.pubmed_watchlist --lane cross-disciplinary
.venv/bin/python -m src.pubmed_watchlist --lane cross-disciplinary --days 7
.venv/bin/python -m src.pubmed_watchlist --lane cross-disciplinary --topic '(depression[tiab] OR depressive[tiab])' --titles
.venv/bin/python -m src.pubmed_watchlist --lane specialty --topic 'depress*[ti]' --titles
.venv/bin/python -m src.pubmed_watchlist --lane cross-disciplinary --topic '(depression[tiab] OR depressive[tiab])' --url
```

Capture large JSON responses in a temporary file and read titles in chunks; read plausible candidates' abstracts from that same response. Run API commands sequentially and leave at least 0.35 seconds between them. The command pauses 0.35 seconds before each 100-record fetch batch. Reuse a response only for follow-up analysis of that **same retrieval**, not for a request for the latest results or a changed topic. The API reads `NCBI_API_KEY` from the environment or project `.env` if available. Keep credentials out of URLs, reports, and tool output.

Use the API for both topic queries and ranked runs. If the user specifies API-only access, report API failures directly. Otherwise, if direct API access fails, open the exact `--url` and export **Save → All results → PubMed**. If the download is outside the accessible workspace, collect the browser-visible **PubMed** display format page by page into a temporary tagged-text file, and check that all PMIDs are unique and their count matches the result total. Run with `--from-pubmed <file> --expected-count <visible result count>` and the same lane, topic, and day arguments. Export promptly and report the source and any incomplete coverage.

## Repeat runs and time

- `"last N days"[crdt]` moves with PubMed's current date. It finds records **created in PubMed**, including papers published earlier; the journal publication date in the output is a different field. Give the retrieval date and time with each report. Do not call every result newly published. [PubMed's date guidance](https://pubmed.ncbi.nlm.nih.gov/help/)
- The My NCBI searches store queries, not frozen result sets. The CLI builds separate queries from this checkout. After changing journals, keywords, or date logic, compare the exact saved and CLI query text, update both intentionally, then compare counts and PMID sets close together in time. For routine unchanged runs, rely on the API's complete-count checks; an optional My NCBI check should not cause repeated API polling. A mismatch can reflect query drift or citations arriving between checks.
- For each successful baseline run, store a compact local JSON snapshot under ignored `.cache/pubmed-watchlist/`, named with the UTC retrieval time and lane. Include only `retrieved_at_utc`, `lane`, `query`, `count`, and sorted `pmids`; do not duplicate abstracts. Compare only snapshots with the same exact query; identify PMIDs newly appearing and leaving the rolling pool separately. Neither alone proves a new publication. If no earlier snapshot exists, say so.
- The command retrieves at most 10,000 PubMed IDs per query and fails if PubMed reports more. It cannot split a historical date range, so report this limit rather than claiming full coverage. Do not add a schedule or email alert unless requested. [NCBI E-utilities guidance](https://www.ncbi.nlm.nih.gov/books/NBK25499/)

## Report format

- Use the user's requested focus first. In the specialty lane, default interests are TRD/DTD and emerging treatments, clinical AI evaluation and digital psychiatry, and neuropsychiatry with implications for care.
- In the cross-disciplinary lane, allow any substantive psychiatry paper or psychiatric topic to rank highly. Give extra priority to mood disorders, anxiety disorders, and psychosis, including prevention, diagnosis, treatment, and mechanisms with a clear connection to those conditions. Treat this as a ranking preference rather than a required topic. Apply the same criteria to cross-disciplinary papers when ranking results from both lanes together.
- Prioritize direct relevance, credible design, and implications for a clinical, research, or implementation decision. Distinguish original studies, reviews, commentary, and protocols. Use abstracts to verify the main finding and describe limitations that materially affect relevance.
- The cross-disciplinary `[tiab]` clause searches titles, abstracts, and author keywords; it is a discovery filter, not a relevance judgment. Screen out incidental mentions, news, corrections, and non-psychiatric uses of a term when ranking; retain them when asked for every literal search match. [PubMed field definitions](https://pubmed.ncbi.nlm.nih.gov/help/)
- Open with one short run line: retrieval time (UTC), lane(s), rolling PubMed create-date window, topic if used, records screened and shown, source (API or export), and a link to each exact search. Give per-lane and deduplicated counts when combining lanes. Put caveats on a separate line only when they affect coverage or interpretation.
- Use one compact entry per returned article: **lead author · journal (publication date) · title**; one evidence-bounded sentence summarizing the paper; direct `[PubMed](...)` link. The JSON `first_author` is the lead-author name; omit the author label if it is empty. For papers without an abstract, say “No abstract available; title-only assessment” instead of inventing a result. Add a brief limitation only when it changes the reading of the paper. This format applies to ranked picks and exhaustive topic lists.
- Keep the default ranked list to 10 papers when 10 merit inclusion; if fewer do, say so. Avoid repeating the user's interests or the search method under every entry.
- For a Zotero request, use the existing importer flow with the selected PMIDs and the confirmed destination. A watchlist run or query produces a preview.
- When the user authorizes importing selected articles, download available full text into a persistent, git-ignored `local-articles/` archive and use `--link-local-attachments`. Keep notes and bibliographic syncing intact; do not upload file bytes to Zotero File Storage. Label unavailable PDFs and HTML alternatives accurately. Keep `.cache/pubmed-watchlist/` for retrieval snapshots only, never as the final linked-file archive.
