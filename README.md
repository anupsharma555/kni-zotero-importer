# KNI Zotero Importer

KNI Zotero Importer is a local Python tool for deterministically creating or updating Zotero items from pasted structured text. It provides a small desktop GUI, terminal input mode, and file-based batch input. The importer writes to Zotero through the Zotero Web API, enriches PMID-backed records from PubMed when available, places items into the correct Zotero collections, applies tags, and appends child notes without creating duplicates.

The project is intended for structured reference intake where the destination collection matters and the import path should remain auditable. It supports journal articles, blog posts, webpages, books, reports, conference papers, preprints, and generic documents.

## Core behavior

- parses pasted entries into structured records
- validates PMID, URL, and item type fields
- resolves collection names deterministically against the live Zotero collection list
- enriches PMID-backed entries from PubMed
- checks duplicates by PMID, DOI, ISBN, and normalized title
- updates existing Zotero items instead of creating duplicates
- adds missing collection membership, tags, and child notes
- retrieves PubMed watchlists for specialty psychiatry and cross-disciplinary journals
- supports journal articles, blog posts, webpages, books, reports, conference papers, preprints, and generic documents
- writes run summaries to `logs/import_report.csv` and `logs/errors.csv`

## Requirements

- Python 3.10+
- a Zotero library with API write access
- a Zotero private API key with read/write permissions for the target library
- optional PubMed / NCBI API access for PMID enrichment

Required environment variables:

- `ZOTERO_LIBRARY_ID`
- `ZOTERO_API_KEY`
- `ZOTERO_LIBRARY_TYPE=user`

Optional environment variables:

- `NCBI_API_KEY`
- `NCBI_TOOL`
- `NCBI_EMAIL`

Secrets should be supplied locally via `.env` or shell environment variables. They are not committed to the repository.

## Input format

Each entry is a block of `Field: value` lines separated by a blank line.

The importer also accepts a compact one-line format:

```text
00 KNI - Foundational Texts & Major Reviews | PMID 8632988 | tags seminal; biomarker-neuroimaging | note Early structural MRI anchor paper linking recurrent MDD with hippocampal atrophy.
```

Supported fields:

- `Collection` or `Collections`
- `PMID`
- `Title`
- `Tags`
- `Note`
- `Type`
- `URL`
- `DOI`
- `ISBN`
- `Attachment` or `PDF`

Example:

```text
Collection: 00 KNI - Foundational Texts & Major Reviews
PMID: 8632988
Tags: seminal; biomarker-neuroimaging
Note: Early structural MRI anchor paper linking recurrent MDD with hippocampal atrophy.

Collection: 08 KNI - Interventional Psychiatry, Neuromodulation & Novel Treatments
PMID: 29282469
Tags: frontier; ketamine; TRD
Note: Esketamine pivotal trial in treatment-resistant depression.

Collection: PMC (recent, interesting)
Type: blog post
Title: Example implementation note
URL: https://example.org/implementation-note
Tags: commentary; implementation
Note: Example of a non-PubMed source with URL-driven import.

Collection: SlackClinicalAI
Type: report
Title: Slack PDF backup
URL: https://example.org/source
Attachment: /absolute/path/to/slack-pdf-backup.pdf
Note: Creates a Zotero item and uploads the local PDF as a child attachment.
```

Rules:

- `Collection` must resolve to an existing Zotero collection name, unless `Create Missing Collections` is enabled.
- Use semicolons or repeated collection fields to add one item to multiple collections, such as `Collections: FHD; KNI 10 - AI, Digital Phenotyping & Psychiatric Monitoring`.
- The resolver does not guess semantically. It matches exact names first, then deterministic aliases and normalized variants.
- Use `Type` for non-PMID items when the type matters, such as `blog post`, `webpage`, or `book`.
- `Tags` are split on semicolons.
- `Attachment` accepts a local file path or URL. Local file paths are uploaded as Zotero child file attachments after the parent item is created by default; URL attachments are created as child URL attachments.
- Use `--link-local-attachments` when local files should be added as linked-file child attachments instead of being uploaded to Zotero File Storage. This is useful for local PDF archives or when Zotero File Storage quota rejects uploads.

## Setup

Python 3.11+ is recommended.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
cp .env.example .env
```

Populate `.env` locally with your Zotero credentials. Do not commit it.

If you prefer shell exports instead of a project-local `.env`, use your shell startup file. Since this environment uses `zsh`, prefer `.zshrc` rather than `.bashrc`.

## Run

Launch the GUI:

```bash
python3 run_kni_zotero_importer.py
```

The GUI now runs imports on a background worker thread, so the window remains responsive while Zotero and PubMed requests are running.

Run in terminal paste mode:

```bash
python3 run_kni_zotero_importer.py --cli
```

Run from a text file:

```bash
python3 run_kni_zotero_importer.py --stdin-file sample_input.txt
```

Dry run without writing to Zotero:

```bash
python3 run_kni_zotero_importer.py --stdin-file sample_input.txt --dry-run
```

Dry run while planning to link local file attachments instead of uploading them:

```bash
python3 run_kni_zotero_importer.py --stdin-file sample_input.txt --dry-run --link-local-attachments
```

Refresh cached Zotero collections and duplicate indexes before a dry run or live run:

```bash
python3 run_kni_zotero_importer.py --stdin-file sample_input.txt --dry-run --refresh-cache
```

List current Zotero collections before assigning articles:

```bash
python3 run_kni_zotero_importer.py --list-collections --refresh-cache
```

Allow the importer to create missing top-level collections:

```bash
python3 run_kni_zotero_importer.py --stdin-file sample_input.txt --create-missing-collections
```

Remove legacy items from a collection without deleting the Zotero items:

```bash
python3 run_kni_zotero_importer.py \
  --cleanup-collection-report /path/to/slackclinicalai-zotero-non-archive-cleanup.json \
  --dry-run \
  --refresh-cache
```

Review the dry-run output first. Remove `--dry-run` only when the listed keys should be removed from the named collection. This updates collection membership only; it does not delete items from the library.

Force a collection to retain only a reviewed set of parent item keys:

```bash
python3 run_kni_zotero_importer.py \
  --cleanup-collection SlackClinicalAI \
  --keep-item-key ITEMKEY1 \
  --keep-item-key ITEMKEY2 \
  --dry-run \
  --refresh-cache
```

Delete duplicate child notes or attachments under reviewed parent records:

```bash
python3 run_kni_zotero_importer.py \
  --cleanup-duplicate-children \
  --parent-item-key ITEMKEY1 \
  --parent-item-key KICWQFH4 \
  --dry-run \
  --refresh-cache
```

Review the dry-run output first. This operation only deletes duplicate child note or attachment items under the supplied parent keys. It keeps linked local PDF attachments ahead of stale imported-file shells with the same filename.

Use this after a report-based cleanup if the collection still contains legacy entries that were not listed in the cleanup report.

Prepare an article from a URL and verify it without writing to Zotero:

```bash
python3 run_kni_zotero_importer.py \
  --article-url https://mental.jmir.org/2026/1/e92192/ \
  --collection "FHD; KNI 10 - AI, Digital Phenotyping & Psychiatric Monitoring" \
  --tags "artificial intelligence; digital phenotyping; psychosis relapse" \
  --note-file /path/to/summary-note.txt
```

URL mode is dry-run by default. Add `--write` only after the generated block and dry-run report look correct. For article imports prepared through Codex, include a semi-detailed paper summary as the Zotero note, capped at 500 words.

Codex should list current Zotero collections and decide the destination collection(s) with the user before backend execution. Some articles should go into existing collections; others may justify a novel collection. For a reference-library intake, `FHD` can be used as the library-level collection while semicolon-separated topic collections add the same item to specific topic-level collections. For existing collections, run URL mode without `--write` and confirm the dry-run report resolves every collection. For a novel collection, first run URL mode without `--write` to confirm Zotero reports it missing, then rerun with `--create-missing-collections`; the dry run should report that the collection would be created. Only then add `--write --create-missing-collections` to create the collection and import the item in one live operation.

Keyboard Maestro or AppleScript launcher from the repository root:

```bash
./launch_kni_zotero_importer.sh
```

The launcher script starts the GUI detached from the terminal, so iTerm returns to the prompt immediately and does not remain occupied by the running app.

## PubMed watchlists

The watchlist command retrieves citations and abstracts as JSON for review. It can run with the project dependencies and optional `NCBI_API_KEY`, `NCBI_TOOL`, and `NCBI_EMAIL` environment variables. It does not require Zotero credentials.

| Lane | Coverage |
| --- | --- |
| `specialty` | 14 psychiatry and adjacent specialist journals |
| `cross-disciplinary` | 13 general medicine and neuroscience journals, filtered for psychiatry terms |

```bash
python3 -m src.pubmed_watchlist --lane specialty
python3 -m src.pubmed_watchlist --lane cross-disciplinary --days 7
python3 -m src.pubmed_watchlist --lane cross-disciplinary --topic 'depression[tiab] OR depressive[tiab]' --titles
python3 -m src.pubmed_watchlist --lane cross-disciplinary --url
```

The default window is 30 days, based on when citations were added to PubMed. `--topic` adds a PubMed search expression, `--titles` returns compact citation metadata, and `--url` prints the exact search URL. If API access fails, export the results in PubMed format and pass `--from-pubmed path/to/results.txt --expected-count N` with the same lane, date window, and topic. Replace `N` with the PubMed result count.

In Codex, ask `$zotero-pubmed-watchlist-run` to query a lane or rank the top 10 across both lanes. The cross-disciplinary ranking gives extra weight to mood disorders, anxiety disorders, and psychosis while considering any substantive psychiatry paper. Review the ranked list and select PMIDs before running a Zotero import.

## Codex skills

The project uses [AGENTS.md](AGENTS.md) to route named workflows in a Codex session opened in this checkout.

| Skill | Use |
| --- | --- |
| [`zotero-pubmed-watchlist-run`](skills/zotero-pubmed-watchlist-run/SKILL.md) | Query the watchlists, rank papers, and prepare selected PMIDs for review |
| [`zotero-import-batch-formatting`](.codex/skills/zotero-import-batch-formatting/SKILL.md) | Convert references to importer-ready text |
| [`zotero-reference-library-curation`](.codex/skills/zotero-reference-library-curation/SKILL.md) | Curate a reference library and organize collection membership |
| [`zotero-import-live-runbook`](.codex/skills/zotero-import-live-runbook/SKILL.md) | Run and verify Zotero imports and collection updates |
| [`zotero-import-safe-maintenance`](.codex/skills/zotero-import-safe-maintenance/SKILL.md) | Maintain the importer and validate its behavior |

## Notes on collection resolution

The importer accepts any existing collection in the target Zotero library. It fetches the library collection list at runtime and resolves pasted names deterministically:

1. exact collection name match
2. explicit alias match
3. normalized whitespace and punctuation match if unique

If no existing collection matches, the importer stops that entry and records an error. It does not guess a destination collection.

If `Create Missing Collections` is enabled, the importer creates a missing top-level Zotero collection and then continues the import into that new collection. This option should be used only after the collection choice has been confirmed.

## Caching and speed

To reduce repeated startup cost, the importer maintains local cache files under `.cache/`.

- Zotero collections are cached across launches for 24 hours
- the top-level Zotero dedupe index is cached across launches for 10 minutes
- in-memory caches remain active for the lifetime of the GUI session
- successful writes update the local dedupe cache immediately

This reduces repeated collection and item-index fetches on routine runs while keeping the cache reasonably fresh for duplicate prevention.

## Repository hygiene

The repository is intended to include only reusable source code, tests, documentation, and placeholder configuration.

Do not commit:

- `.env`
- `.cache/`
- `.venv/`
- generated logs
- local shell configuration or API keys

## Tests

```bash
pytest
```
