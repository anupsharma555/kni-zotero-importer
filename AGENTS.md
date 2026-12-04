# Repository workflows

## Standing attachment preference

- Download articles to a persistent local archive and add Zotero linked-file child attachments by default. Do not upload PDFs or webpage snapshots to Zotero File Storage unless the user explicitly changes this preference; the account's cloud-storage limit is expected to remain unchanged.
- Use `--link-local-attachments` for both importer dry runs and live runs with local files. Preserve normal API syncing of bibliographic records, collection memberships, and summary notes.
- Keep linked files outside `.cache/` and temporary directories. Use this checkout's git-ignored `local-articles/` archive unless the user selects another durable location. Keep original downloads until the archive copy is verified.
- Verify each linked-file path resolves to the downloaded file, along with the expected parent item, note, and collection. Do not describe linked files as cloud-synced attachments.
- After a partial failure, refresh live provider state and reuse existing parent records and notes. Replace only the known failed empty upload placeholder, and only after its working local link has been verified. Use recoverable trash rather than permanent deletion.

- If the user invokes `$zotero-pubmed-watchlist-run` or asks to open, query, or rank the psychiatry PubMed watchlist, read `skills/zotero-pubmed-watchlist-run/SKILL.md` and follow it from this checkout.
- If the user invokes another Zotero skill by name, read the corresponding instructions from this checkout.
  - `$zotero-import-batch-formatting` → `.codex/skills/zotero-import-batch-formatting/SKILL.md`
  - `$zotero-import-live-runbook` → `.codex/skills/zotero-import-live-runbook/SKILL.md`
  - `$zotero-import-safe-maintenance` → `.codex/skills/zotero-import-safe-maintenance/SKILL.md`
  - `$zotero-reference-library-curation` → `.codex/skills/zotero-reference-library-curation/SKILL.md`
