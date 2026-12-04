---
name: zotero-import-live-runbook
description: Safely operate the KNI Zotero Importer at $ZOTERO_IMPORT_REPO. Use for GUI or CLI runs, batch dry-runs, authorized live imports, collection-membership cleanup, report inspection, cache refreshes, and provider readback. Use zotero-import-batch-formatting to prepare input, zotero-reference-library-curation for a complete library workflow, and zotero-import-safe-maintenance for code changes.
---

## Standing attachment policy

- Download PDFs and webpage snapshots to a persistent local archive and create Zotero linked-file child attachments. This is the user's standing preference: do not use Zotero File Storage or suggest increasing its quota unless the user explicitly changes the preference.
- Use `--link-local-attachments` for both dry runs and live imports containing local files. This policy governs attachment examples in this skill and its references.
- Keep linked files outside `.cache/` and temporary folders. Default to the checkout's git-ignored `local-articles/` directory; preserve downloads until the archived copies have been verified.
- Continue syncing bibliographic items, collection memberships, and summary notes through the API. Be explicit that the local file bytes do not sync through Zotero File Storage.
- Verify that every linked path resolves to the downloaded file, in addition to checking the parent, note, and collection. Do not treat an empty upload record or a URL as a local-file attachment.
- After a partial upload failure, refresh live state and reuse the existing parent and note. Replace only a known failed empty upload placeholder after verifying its working local link; use recoverable trash, never permanent deletion.


# Zotero Import Live Runbook

Resolve the active importer checkout before using repository commands:

```sh
export ZOTERO_IMPORT_REPO="$(git rev-parse --show-toplevel)"
test -f "$ZOTERO_IMPORT_REPO/run_kni_zotero_importer.py" || exit 1
```


## Overview

Use this skill for running or debugging this repo's local importer. It answers: **How do we safely execute and verify this Zotero operation?** Default to dry-run and log inspection before any operation that can write to Zotero.

## Scope Check

Before acting, confirm the current workspace is `$ZOTERO_IMPORT_REPO` or the user explicitly named that path. If not, stop using this skill.

## Backend routing and recovery

- Prefer the repository Python backend and Zotero Web API. The desktop app, browser login, and desktop unlocking are not prerequisites.
- Load credentials through `ImportRuntime.from_env()`. Use a bounded read-only request to distinguish missing configuration, DNS/connectivity failures, HTTP 401/403, and file-storage quota errors. Never print credentials or raw headers. A DNS failure does not establish credential validity.
- If this executor cannot reach Zotero, discover a purpose-built connected Zotero tool. Probe another supported backend surface only when its network policy permits access on the same authorized host. Preserve the repository's dry-run, dedupe, note, attachment, and provider-readback contracts. Do not bypass network restrictions or copy credentials to another host.
- Use web tools or the browser for public source identification and downloads when available. Do not request desktop unlocking to remedy backend network failures. Treat a native-automation lock error as an automation limitation when the user confirms the desktop is unlocked.
- When all permitted backend routes are unavailable, preserve the inventory, summaries, batch, and attachment status. Report which steps completed and whether provider writes remain unverified; say no live writes occurred only when failure preceded all writes. Provide one concrete resumable command for a network-enabled user terminal. Avoid repeated connectivity probes or unrelated GUI troubleshooting.
- Once access returns, refresh provider state and require a zero-error dry run. Read back any uncertain writes before retrying only the verified remaining operations.
- For downloaded articles, pass verified archive paths as `Attachment` fields and use `--link-local-attachments`. Report missing PDFs and webpage snapshots separately. Do not silently switch to cloud uploads or another storage service.

## Operating Modes

Read `references/runbook.md` when performing a real run, interpreting logs, or debugging an import failure.

- GUI launch: use `python3 run_kni_zotero_importer.py` from the repo, or `launch_kni_zotero_importer.sh` when the user wants the detached local launcher.
- File dry-run: use `python3 run_kni_zotero_importer.py --stdin-file <path> --dry-run --link-local-attachments`.
- CLI paste mode: use `python3 run_kni_zotero_importer.py --cli --dry-run --link-local-attachments` unless live write is explicitly requested.
- Missing collections: only use `--create-missing-collections` after confirming the requested collection names.
- Membership cleanup: use `--cleanup-collection-report`, dry-run first, and confirm that only collection membership—not the item—is removed.

## Safety Rules

- Never print `.env` values.
- Require authorization for the specific batch. An explicit request to create a new collection and import its identified readings authorizes the live import after a zero-error dry run. Do not request the same permission again; clarify only unresolved scope or destination choices.
- Use `--refresh-cache` before live duplicate checks or versioned membership updates.
- Add the new destination membership before removing an old one.
- On a version conflict, force a live refresh and rebuild the plan; do not retry a stale payload.
- Avoid showing generated logs wholesale; extract only relevant rows and redact secrets if any appear.
- Treat `.cache/` as local generated state that may be stale.
- If live Zotero or PubMed calls fail due to network or auth, report the root cause and the command used; do not retry write operations blindly.

## Validation

For operational changes or debugging, run `python3 -m pytest` when code changed. For user-provided batches, run a dry-run first and summarize processed count, errors, and retry blocks. After a live write, perform fresh provider readback and verify counts, identifiers, and intended collection memberships rather than relying only on the write receipt.
