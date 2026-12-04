# Live Runbook

Use this reference for operational work in `$ZOTERO_IMPORT_REPO`.

## Environment

Required variables are loaded from shell environment or `.env` by `ImportRuntime.from_env()`:

- `ZOTERO_LIBRARY_ID`
- `ZOTERO_API_KEY`
- `ZOTERO_LIBRARY_TYPE=user`

Optional PubMed variables:

- `NCBI_API_KEY`
- `NCBI_TOOL`
- `NCBI_EMAIL`

Do not open or print `.env` to validate configuration. If validation is needed, run the importer in dry-run mode and use the resulting missing-variable or auth error without exposing secret values.

## Local file workflow

1. Download each available PDF or webpage snapshot to `local-articles/<collection-slug>/`, or another user-selected durable archive. Keep files outside `.cache/` and temporary folders; exclude downloaded file bytes from Git.
2. Validate PDFs as actual PDF bytes, and distinguish PDF files from HTML snapshots and source URLs. Reuse existing downloads only after checking their contents; verify a copied archive file by checksum before linking it.
3. Record each source identifier, source URL, local absolute path, file checksum, and intended collection in a resumable manifest. Retain the collection key when known. If the user renames a collection, refresh its name by key; do not recreate the old name on a later run.
4. Put the archive path in `Attachment:` (or `PDF:`) and pass `--link-local-attachments` in both dry-run and live commands. The underlying CLI can still default to uploads if this flag is omitted.
5. Sync bibliographic records, collection memberships, and child summary notes through the API. Verify local attachment paths separately; linked file bytes are not synced through Zotero File Storage.
6. Prefer the explicit CLI flow for linked files. Launching the GUI alone does not select local linking; use the GUI only when its local-file option can be verified.

## Commands

Run from `$ZOTERO_IMPORT_REPO`.

```bash
python3 -m pytest
python3 run_kni_zotero_importer.py --stdin-file sample_input.txt --dry-run --refresh-cache --link-local-attachments
python3 run_kni_zotero_importer.py --cli --dry-run --refresh-cache --link-local-attachments
python3 run_kni_zotero_importer.py --list-collections --refresh-cache
python3 run_kni_zotero_importer.py
$ZOTERO_IMPORT_REPO/launch_kni_zotero_importer.sh
```

Use live writes when the user has authorized the specific import; do not ask again for the same authorized batch:

```bash
python3 run_kni_zotero_importer.py --stdin-file <input-file> --refresh-cache --link-local-attachments
python3 run_kni_zotero_importer.py --stdin-file <input-file> --create-missing-collections --refresh-cache --link-local-attachments
```

For reviewed membership removals, use a cleanup report containing the exact item keys and target collection. Dry-run first, then remove only the `--dry-run` flag after approval:

```bash
python3 run_kni_zotero_importer.py \
  --cleanup-collection-report <cleanup-report.json> \
  --dry-run \
  --refresh-cache
```

Add a replacement or centralized hub membership before removing a superseded membership. A cleanup report changes collection membership only; it must not delete the Zotero item.

## Partial failures and resuming

- On an attachment failure, assume the parent record and note may already exist. Refresh provider state before retrying and reuse the existing identifiers, parent, and note.
- HTTP 413 from the file-upload authorization endpoint indicates a cloud-storage quota failure. Follow the standing local-link policy; do not repeatedly attempt cloud uploads or ask the user to increase storage.
- An empty imported-file shell is not a working attachment. Create and verify the local link first. Replace only a known failed empty shell using recoverable trash when cleanup is within the authorized task; do not permanently delete items or broadly clean historical children.
- Print progress before and during a full-library duplicate scan, imports, and final verification. Absence of new receipts during a read-only scan is not proof that a command is hung.
- Record successful item keys as work proceeds. Read receipts as progress, and fresh provider readback as completion evidence.

## Generated State

- `.cache/zotero_collections.json`: collection cache, up to 24 hours.
- `.cache/zotero_items.json`: top-level item cache, up to 10 minutes.
- `logs/import_report.csv`: all results from latest run.
- `logs/errors.csv`: failed rows from latest run.
- `logs/gui_launcher.log`: detached GUI launcher output.

Use logs for diagnosis, not as source code. Avoid committing generated files.

`--refresh-cache` must bypass these disk-seeded values and retrieve current Zotero collection and item versions. Use it before versioned updates and final provider verification.

## Debugging Failures

1. Identify whether the failure is parse, collection resolution, PubMed fetch, duplicate/update payload, Zotero write, or report writing.
2. For parse failures, preserve the retry block and fix the input format or parser tests.
3. For collection failures, refresh collections from the GUI or rerun after clearing stale cache only if needed.
4. For PubMed failures, verify whether a title fallback exists; PMID-only entries fail if PubMed metadata is unavailable.
5. For Zotero write failures, report the API message and avoid automatic retries that could create duplicate side effects.
6. If `--create-missing-collections` is involved, confirm each new top-level collection name with the user first.
7. For `Item has been modified since specified version`, stop, force a live refresh, rebuild the remaining plan, and retry only the still-needed operations.

## Completion Readback

After live writes, verify the observable outcome from a fresh runtime:

- intended primary collection still contains every expected item
- every added membership resolves to the expected item key
- superseded memberships are absent after cleanup
- unrelated historical memberships remain unless broader cleanup was authorized
- child notes or attachments remain present when the operation was membership-only
- every requested summary note matches after HTML normalization
- each requested file has a linked-file child whose path resolves to the verified archive copy
- PDF and HTML-snapshot counts are reported separately; no cloud-file upload is claimed
