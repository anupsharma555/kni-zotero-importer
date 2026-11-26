from __future__ import annotations

import csv
import html
import json
import os
import re
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from .cache_store import CacheStore
from .collection_map import CollectionResolver
from .dedupe import ItemIndex, find_duplicate, normalize_title
from .models import AttachmentSpec, ExistingItem, ImportEntry, ImportReport, ImportResult, PubMedRecord, ResolvedCollection
from .parser import parse_entries_with_errors
from .pubmed_client import PubMedClient
from .zotero_client import ZoteroClient


class ImportRuntime:
    def __init__(self, zotero: ZoteroClient, pubmed: PubMedClient, cache_store: CacheStore | None = None) -> None:
        self.zotero = zotero
        self.pubmed = pubmed
        self.cache_store = cache_store
        self._resolver: CollectionResolver | None = None
        self._item_index: ItemIndex | None = None
        self._collections_loaded = False
        self._items_loaded = False

    @classmethod
    def from_env(cls) -> "ImportRuntime":
        load_dotenv()
        cache_root = Path(__file__).resolve().parents[1] / ".cache"
        cache_store = CacheStore(cache_root)
        zotero = ZoteroClient(
            library_id=os.environ.get("ZOTERO_LIBRARY_ID", "").strip(),
            api_key=os.environ.get("ZOTERO_API_KEY", "").strip(),
            library_type=os.environ.get("ZOTERO_LIBRARY_TYPE", "user").strip() or "user",
        )
        pubmed = PubMedClient(
            api_key=os.environ.get("NCBI_API_KEY", "").strip(),
            tool=os.environ.get("NCBI_TOOL", "KNI_Zotero_Importer").strip() or "KNI_Zotero_Importer",
            email=os.environ.get("NCBI_EMAIL", "").strip(),
        )
        runtime = cls(zotero=zotero, pubmed=pubmed, cache_store=cache_store)
        runtime._seed_from_disk_cache()
        return runtime

    @property
    def resolver(self) -> CollectionResolver:
        if self._resolver is None:
            collections = self.zotero.get_all_collections()
            self._resolver = CollectionResolver(collections)
            self._collections_loaded = True
            self._persist_collections_cache(collections)
        return self._resolver

    @property
    def item_index(self) -> ItemIndex:
        if self._item_index is None:
            items = self.zotero.get_all_top_level_items()
            self._item_index = ItemIndex(items)
            self._items_loaded = True
            self._persist_items_cache(items)
        return self._item_index

    def sync_saved_item(self, item: ExistingItem) -> None:
        self.item_index.add_or_replace(item)
        self._persist_items_cache(self.item_index.items)

    def refresh(self) -> None:
        self.zotero._collections_cache = None
        self.zotero._items_cache = None
        collections = self.zotero.get_all_collections()
        items = self.zotero.get_all_top_level_items()
        self._resolver = CollectionResolver(collections)
        self._item_index = ItemIndex(items)
        self._collections_loaded = True
        self._items_loaded = True
        self._persist_collections_cache(collections)
        self._persist_items_cache(items)

    def refresh_collections(self) -> dict[str, str]:
        self.zotero._collections_cache = None
        collections = self.zotero.get_all_collections()
        self._resolver = CollectionResolver(collections)
        self._collections_loaded = True
        self._persist_collections_cache(collections)
        return collections

    def _seed_from_disk_cache(self) -> None:
        if self.cache_store is None:
            return
        collections = self.cache_store.load_collections(max_age_seconds=24 * 60 * 60)
        if collections:
            self.zotero.seed_collections_cache(collections)
            self._resolver = CollectionResolver(collections)
            self._collections_loaded = True
        items = self.cache_store.load_items(max_age_seconds=10 * 60)
        if items:
            self.zotero.seed_items_cache(items)
            self._item_index = ItemIndex(items)
            self._items_loaded = True

    def _persist_collections_cache(self, collections: dict[str, str]) -> None:
        if self.cache_store is not None:
            self.cache_store.save_collections(collections)

    def _persist_items_cache(self, items: list[ExistingItem]) -> None:
        if self.cache_store is not None:
            self.cache_store.save_items(items)


def run_import_from_text(
    text: str,
    dry_run: bool = False,
    runtime: ImportRuntime | None = None,
    link_local_attachments: bool = False,
) -> ImportReport:
    return run_import_from_text_with_options(
        text=text,
        dry_run=dry_run,
        runtime=runtime,
        create_missing_collections=False,
        link_local_attachments=link_local_attachments,
    )


def run_import_from_text_with_options(
    text: str,
    dry_run: bool = False,
    runtime: ImportRuntime | None = None,
    create_missing_collections: bool = False,
    link_local_attachments: bool = False,
) -> ImportReport:
    parsed_entries, errors = parse_entries_with_errors(text)
    runtime = runtime or ImportRuntime.from_env()

    results: list[ImportResult] = list(errors)
    errors = list(errors)

    for parsed_entry in parsed_entries:
        index = parsed_entry.index
        entry = parsed_entry.entry
        try:
            result = _process_entry(
                entry=entry,
                index=index,
                runtime=runtime,
                dry_run=dry_run,
                create_missing_collections=create_missing_collections,
                link_local_attachments=link_local_attachments,
            )
            results.append(result)
        except Exception as exc:
            error = ImportResult(
                index=index,
                status="error",
                action="failed",
                collection_name="; ".join(entry.collection_names),
                title=entry.title,
                message=str(exc),
                raw_block=entry.raw_block,
            )
            results.append(error)
            errors.append(error)

    report = ImportReport(results=results, errors=errors, dry_run=dry_run)
    _write_logs(report)
    return report


def cleanup_collection_from_report(
    report_path: Path,
    *,
    dry_run: bool = True,
    runtime: ImportRuntime | None = None,
    collection_name: str = "",
) -> ImportReport:
    payload = json.loads(report_path.read_text(encoding="utf-8"))
    target_collection = collection_name.strip() or str(payload.get("collection", "")).strip()
    if not target_collection:
        raise ValueError("Cleanup report does not name a collection.")
    raw_items = payload.get("items")
    if not isinstance(raw_items, list):
        raise ValueError("Cleanup report must contain an items list.")

    runtime = runtime or ImportRuntime.from_env()
    resolved_collection = runtime.resolver.resolve(target_collection)
    removable_keys = {
        str(item.get("zotero_item_key", "")).strip()
        for item in raw_items
        if isinstance(item, dict) and str(item.get("zotero_item_key", "")).strip()
    }
    report_titles = {
        str(item.get("zotero_item_key", "")).strip(): str(item.get("title", "")).strip()
        for item in raw_items
        if isinstance(item, dict)
    }
    existing_by_key = {item.key: item for item in runtime.zotero.get_all_top_level_items()}
    results: list[ImportResult] = []

    for index, item_key in enumerate(sorted(removable_keys), start=1):
        existing = existing_by_key.get(item_key)
        title = report_titles.get(item_key, "")
        if existing is None:
            results.append(
                ImportResult(
                    index=index,
                    status="ok",
                    action="skipped",
                    collection_name=resolved_collection.resolved_name,
                    item_key=item_key,
                    title=title,
                    message="item key not found in Zotero top-level items",
                )
            )
            continue
        title = title or existing.title
        collections = [str(value) for value in existing.data.get("collections", [])]
        if resolved_collection.key not in collections:
            results.append(
                ImportResult(
                    index=index,
                    status="ok",
                    action="skipped",
                    collection_name=resolved_collection.resolved_name,
                    item_key=item_key,
                    title=title,
                    message="item is not in target collection",
                )
            )
            continue

        remaining_collections = [key for key in collections if key != resolved_collection.key]
        if dry_run:
            action = "would-remove-from-collection"
        else:
            saved = runtime.zotero.update_item(
                {
                    "key": existing.key,
                    "version": existing.version,
                    "collections": remaining_collections,
                }
            )
            runtime.sync_saved_item(_existing_from_saved(saved))
            action = "removed-from-collection"
        results.append(
            ImportResult(
                index=index,
                status="ok",
                action=action,
                collection_name=resolved_collection.resolved_name,
                item_key=item_key,
                title=title,
                message="removed collection membership only; item was not deleted" if not dry_run else "collection membership would be removed; item would not be deleted",
            )
        )

    report = ImportReport(results=results, errors=[], dry_run=dry_run)
    _write_logs(report)
    return report


def cleanup_collection_to_keep_keys(
    collection_name: str,
    keep_item_keys: list[str],
    *,
    dry_run: bool = True,
    runtime: ImportRuntime | None = None,
) -> ImportReport:
    normalized_collection = collection_name.strip()
    if not normalized_collection:
        raise ValueError("Collection name is required.")
    keep_keys = {key.strip() for key in keep_item_keys if key.strip()}
    if not keep_keys:
        raise ValueError("At least one keep item key is required.")

    runtime = runtime or ImportRuntime.from_env()
    resolved_collection = runtime.resolver.resolve(normalized_collection)
    existing_items = runtime.zotero.get_all_top_level_items()
    members = [
        item
        for item in existing_items
        if resolved_collection.key in [str(value) for value in item.data.get("collections", [])]
    ]

    results: list[ImportResult] = []
    for index, existing in enumerate(sorted(members, key=lambda item: item.title.lower()), start=1):
        collections = [str(value) for value in existing.data.get("collections", [])]
        if existing.key in keep_keys:
            results.append(
                ImportResult(
                    index=index,
                    status="ok",
                    action="kept",
                    collection_name=resolved_collection.resolved_name,
                    item_key=existing.key,
                    title=existing.title,
                    message="item key is in keep list",
                )
            )
            continue

        remaining_collections = [key for key in collections if key != resolved_collection.key]
        if dry_run:
            action = "would-remove-from-collection"
            message = "collection membership would be removed; item would not be deleted"
        else:
            saved = runtime.zotero.update_item(
                {
                    "key": existing.key,
                    "version": existing.version,
                    "collections": remaining_collections,
                }
            )
            runtime.sync_saved_item(_existing_from_saved(saved))
            action = "removed-from-collection"
            message = "removed collection membership only; item was not deleted"
        results.append(
            ImportResult(
                index=index,
                status="ok",
                action=action,
                collection_name=resolved_collection.resolved_name,
                item_key=existing.key,
                title=existing.title,
                message=message,
            )
        )

    report = ImportReport(results=results, errors=[], dry_run=dry_run)
    _write_logs(report)
    return report


def cleanup_duplicate_child_items(
    parent_item_keys: list[str],
    *,
    dry_run: bool = True,
    runtime: ImportRuntime | None = None,
) -> ImportReport:
    parent_keys = [key.strip() for key in parent_item_keys if key.strip()]
    if not parent_keys:
        raise ValueError("At least one parent item key is required.")

    runtime = runtime or ImportRuntime.from_env()
    results: list[ImportResult] = []
    errors: list[ImportResult] = []
    index = 1

    for parent_key in parent_keys:
        try:
            children = runtime.zotero.get_child_items(parent_key)
            for child in _duplicate_child_items(children):
                data = child["data"]
                child_key = str(child["key"])
                version = int(child["version"])
                title = _child_title(data)
                action = "would-delete-child" if dry_run else "deleted-child"
                if not dry_run:
                    runtime.zotero.delete_item(child_key, version)
                results.append(
                    ImportResult(
                        index=index,
                        status="ok",
                        action=action,
                        collection_name="",
                        item_key=child_key,
                        title=title,
                        message=f"parent={parent_key}; {data.get('itemType')} duplicate; kept preferred sibling",
                    )
                )
                index += 1
            kept_count = len(children) - len(_duplicate_child_items(children))
            results.append(
                ImportResult(
                    index=index,
                    status="ok",
                    action="reviewed-children",
                    collection_name="",
                    item_key=parent_key,
                    title=parent_key,
                    message=f"reviewed {len(children)} child item(s); kept {kept_count}",
                )
            )
            index += 1
        except Exception as exc:
            error = ImportResult(
                index=index,
                status="error",
                action="failed",
                collection_name="",
                item_key=parent_key,
                title=parent_key,
                message=str(exc),
            )
            results.append(error)
            errors.append(error)
            index += 1

    report = ImportReport(results=results, errors=errors, dry_run=dry_run)
    _write_logs(report)
    return report


def _duplicate_child_items(children: list[dict[str, Any]]) -> list[dict[str, Any]]:
    duplicates: list[dict[str, Any]] = []
    attachments = [child for child in children if child.get("data", {}).get("itemType") == "attachment"]
    notes = [child for child in children if child.get("data", {}).get("itemType") == "note"]

    for group in _group_by_signature(attachments, _attachment_signature).values():
        if len(group) <= 1:
            continue
        keep = max(group, key=_attachment_preference)
        duplicates.extend(child for child in group if child is not keep)

    for group in _group_by_signature(notes, _note_signature).values():
        if len(group) <= 1:
            continue
        keep = max(group, key=_note_preference)
        duplicates.extend(child for child in group if child is not keep)

    return sorted(duplicates, key=lambda child: (child.get("data", {}).get("itemType", ""), child.get("key", "")))


def _group_by_signature(
    children: list[dict[str, Any]],
    signature_fn: Any,
) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for child in children:
        signature = signature_fn(child.get("data", {}))
        if not signature:
            continue
        grouped.setdefault(signature, []).append(child)
    return grouped


def _attachment_signature(data: dict[str, Any]) -> str:
    path = str(data.get("path", "")).strip()
    filename = str(data.get("filename", "")).strip()
    title = str(data.get("title", "")).strip()
    url = str(data.get("url", "")).strip()
    if path:
        return Path(path).name.lower()
    if filename:
        return filename.lower()
    if url:
        return url.lower()
    return title.lower()


def _attachment_preference(child: dict[str, Any]) -> tuple[int, int, int]:
    data = child.get("data", {})
    link_mode = data.get("linkMode")
    has_path = bool(str(data.get("path", "")).strip())
    has_file_metadata = bool(data.get("md5") or data.get("mtime"))
    version = int(child.get("version", 0))
    if link_mode == "linked_file" and has_path:
        rank = 4
    elif link_mode == "imported_file" and has_file_metadata:
        rank = 3
    elif data.get("url"):
        rank = 2
    else:
        rank = 1
    return rank, version, len(str(data.get("title", "")))


def _note_signature(data: dict[str, Any]) -> str:
    normalized = _normalize_note_for_cleanup(str(data.get("note", "")))
    source_id_match = re.search(r"\bSource ID:\s*([A-Za-z0-9_-]+)", normalized)
    if source_id_match:
        return f"source-id:{source_id_match.group(1).lower()}"
    source_card_match = re.search(r"source-card handoff from ([^.\n]+\.md)", normalized, flags=re.IGNORECASE)
    if source_card_match:
        return f"source-card:{source_card_match.group(1).lower()}"
    return f"note:{normalize_title(normalized)}" if normalized else ""


def _note_preference(child: dict[str, Any]) -> tuple[int, int]:
    data = child.get("data", {})
    note = _normalize_note_for_cleanup(str(data.get("note", "")))
    has_source_id = 1 if "Source ID:" in note else 0
    return has_source_id, int(child.get("version", 0))


def _normalize_note_for_cleanup(value: str) -> str:
    stripped = _strip_html(value)
    unescaped = html.unescape(stripped)
    return re.sub(r"\s+", " ", unescaped).strip()


def _child_title(data: dict[str, Any]) -> str:
    if data.get("itemType") == "note":
        return _normalize_note_for_cleanup(str(data.get("note", "")))[:80]
    return str(data.get("title") or data.get("filename") or data.get("path") or data.get("url") or "")


def _process_entry(
    entry: ImportEntry,
    index: int,
    runtime: ImportRuntime,
    dry_run: bool,
    create_missing_collections: bool,
    link_local_attachments: bool,
) -> ImportResult:
    resolved_collections, collection_message = _resolve_or_create_collections(
        runtime=runtime,
        requested_names=entry.collection_names,
        allow_create_missing=create_missing_collections,
        dry_run=dry_run,
    )
    collection_keys = [collection.key for collection in resolved_collections]
    resolved_collection_names = "; ".join(collection.resolved_name for collection in resolved_collections)
    entry_type = entry.resolved_item_type()
    record = runtime.pubmed.fetch_by_pmid(entry.pmid) if entry.pmid else None
    if entry.pmid and record is None and not entry.title:
        raise ValueError(f"Unable to fetch PubMed metadata for PMID {entry.pmid}")

    duplicate = find_duplicate(entry, record, runtime.item_index)
    target_title = entry.title or (record.title if record else "")

    if duplicate:
        item_key = duplicate.key
        update_payload = _build_update_payload(duplicate, entry, record, collection_keys)
        notes_to_add = _note_needed(runtime.zotero, duplicate.key, entry.note) if entry.note else False
        attachments_to_add = _attachments_needed(runtime.zotero, duplicate.key, entry.attachments)
        if dry_run:
            action = "would-update" if update_payload or notes_to_add or attachments_to_add else "would-skip"
        else:
            if update_payload:
                saved = runtime.zotero.update_item(update_payload)
                duplicate = _existing_from_saved(saved)
                runtime.sync_saved_item(duplicate)
                item_key = duplicate.key
            if notes_to_add:
                runtime.zotero.create_child_note(duplicate.key, entry.note)
            for attachment in attachments_to_add:
                runtime.zotero.create_child_attachment(
                    duplicate.key,
                    source=attachment.source,
                    title=attachment.title,
                    content_type=attachment.content_type,
                    link_local_file=link_local_attachments,
                )
            action = "updated" if update_payload or notes_to_add or attachments_to_add else "skipped"
        return ImportResult(
            index=index,
            status="ok",
            action=action,
            collection_name=resolved_collection_names,
            item_key=item_key,
            title=target_title or duplicate.title,
            message=_combine_messages(
                _combine_messages("matched existing item", _attachment_message(entry.attachments, attachments_to_add, dry_run=dry_run)),
                collection_message,
            ),
        )

    create_payload = _build_create_payload(runtime.zotero, entry, record, collection_keys, entry_type)
    if dry_run:
        return ImportResult(
            index=index,
            status="ok",
            action="would-create",
            collection_name=resolved_collection_names,
            title=target_title,
            message=_combine_messages(
                _combine_messages("new item", _attachment_message(entry.attachments, entry.attachments, dry_run=True)),
                collection_message,
            ),
        )

    saved = runtime.zotero.create_item(create_payload)
    created = _existing_from_saved(saved)
    runtime.sync_saved_item(created)
    if entry.note:
        runtime.zotero.create_child_note(created.key, entry.note)
    for attachment in entry.attachments:
        runtime.zotero.create_child_attachment(
            created.key,
            source=attachment.source,
            title=attachment.title,
            content_type=attachment.content_type,
            link_local_file=link_local_attachments,
        )
    return ImportResult(
        index=index,
        status="ok",
        action="created",
        collection_name=resolved_collection_names,
        item_key=created.key,
        title=target_title,
        message=_combine_messages(
            _combine_messages("new item", _attachment_message(entry.attachments, entry.attachments, dry_run=False)),
            collection_message,
        ),
    )


def _resolve_or_create_collections(
    runtime: ImportRuntime,
    requested_names: list[str],
    allow_create_missing: bool,
    dry_run: bool,
) -> tuple[list[ResolvedCollection], str]:
    resolved: list[ResolvedCollection] = []
    messages: list[str] = []
    for requested_name in requested_names:
        collection, message = _resolve_or_create_collection(
            runtime=runtime,
            requested_name=requested_name,
            allow_create_missing=allow_create_missing,
            dry_run=dry_run,
        )
        resolved.append(collection)
        if message:
            messages.append(f"{collection.resolved_name}: {message}")
    return resolved, "; ".join(messages)


def _resolve_or_create_collection(
    runtime: ImportRuntime,
    requested_name: str,
    allow_create_missing: bool,
    dry_run: bool,
) -> tuple[ResolvedCollection, str]:
    try:
        return runtime.resolver.resolve(requested_name), ""
    except ValueError:
        if not allow_create_missing:
            raise

    normalized_name = requested_name.strip()
    if not normalized_name:
        raise ValueError("Collection name cannot be empty.")

    if dry_run:
        return (
            ResolvedCollection(
                requested_name=requested_name,
                resolved_name=normalized_name,
                key="DRYRUN00",
            ),
            "collection would be created",
        )

    runtime.zotero.create_collection(normalized_name)
    collections = runtime.zotero.get_all_collections()
    runtime._resolver = CollectionResolver(collections)
    runtime._persist_collections_cache(collections)
    return runtime.resolver.resolve(normalized_name), "collection created"


def _combine_messages(primary: str, secondary: str) -> str:
    if not secondary:
        return primary
    return f"{primary}; {secondary}"


def _attachments_needed(zotero: ZoteroClient, parent_key: str, attachments: list[AttachmentSpec]) -> list[AttachmentSpec]:
    if not attachments:
        return []
    existing = zotero.get_child_attachments(parent_key)
    existing_urls = {str(item.get("url", "")).strip() for item in existing if item.get("url")}
    existing_filenames = {
        str(item.get("filename", "")).strip().lower()
        for item in existing
        if item.get("filename") and _attachment_file_is_present(item)
    }
    existing_paths = {str(item.get("path", "")).strip() for item in existing if item.get("path")}
    existing_path_filenames = {Path(path).name.lower() for path in existing_paths if path}
    needed: list[AttachmentSpec] = []
    for attachment in attachments:
        if attachment.is_url and attachment.source in existing_urls:
            continue
        if not attachment.is_url and str(Path(attachment.source).expanduser()) in existing_paths:
            continue
        if not attachment.is_url and attachment.filename.lower() in existing_filenames.union(existing_path_filenames):
            continue
        needed.append(attachment)
    return needed


def _attachment_file_is_present(item: dict[str, Any]) -> bool:
    if item.get("path"):
        return True
    if item.get("url"):
        return True
    if item.get("linkMode") == "imported_file":
        return bool(item.get("md5") or item.get("mtime"))
    return bool(item.get("filename"))


def _attachment_message(
    requested: list[AttachmentSpec],
    needed: list[AttachmentSpec],
    *,
    dry_run: bool,
) -> str:
    if not requested:
        return ""
    if dry_run:
        return f"{len(needed)} attachment(s) would be added"
    if not needed:
        return "attachments already present"
    return f"{len(needed)} attachment(s) added"


def _build_create_payload(
    zotero: ZoteroClient,
    entry: ImportEntry,
    record: PubMedRecord | None,
    collection_keys: list[str],
    item_type: str,
) -> dict[str, Any]:
    template = zotero.get_item_template(item_type)
    template["collections"] = list(collection_keys)
    template["tags"] = [{"tag": tag} for tag in entry.tags]

    if item_type == "journalArticle" and record is not None:
        _apply_if_supported(template, "title", record.title or entry.title)
        _apply_if_supported(template, "creators", record.creators)
        _apply_if_supported(template, "publicationTitle", record.journal)
        _apply_if_supported(template, "volume", record.volume)
        _apply_if_supported(template, "issue", record.issue)
        _apply_if_supported(template, "pages", record.pages)
        _apply_if_supported(template, "date", record.date)
        _apply_if_supported(template, "DOI", entry.doi or record.doi)
        _apply_if_supported(template, "url", entry.url or record.url)
        _apply_if_supported(template, "abstractNote", record.abstract)
        template["extra"] = _merge_extra(template.get("extra", ""), pmid=record.pmid, pmcid=record.pmcid)
        return template

    _apply_if_supported(template, "title", entry.title or (record.title if record else ""))
    _apply_if_supported(template, "url", entry.url)
    _apply_if_supported(template, "DOI", entry.doi or (record.doi if record else ""))
    _apply_if_supported(template, "ISBN", entry.isbn)
    if item_type in {"webpage", "blogPost"}:
        _apply_if_supported(template, "accessDate", datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    extra = _merge_extra(template.get("extra", ""), pmid=entry.pmid, doi=entry.doi, isbn=entry.isbn)
    if extra:
        template["extra"] = extra
    return template


def _build_update_payload(
    existing: ExistingItem,
    entry: ImportEntry,
    record: PubMedRecord | None,
    collection_keys: list[str],
) -> dict[str, Any] | None:
    payload: dict[str, Any] = {"key": existing.key, "version": existing.version}
    changed = False

    existing_collections = list(existing.data.get("collections", []))
    missing_collection_keys = [key for key in collection_keys if key not in existing_collections]
    if missing_collection_keys:
        payload["collections"] = existing_collections + missing_collection_keys
        changed = True

    existing_tags = {tag.get("tag", "").strip().lower() for tag in existing.data.get("tags", [])}
    missing_tags = [tag for tag in entry.tags if tag.lower() not in existing_tags]
    if missing_tags:
        payload["tags"] = list(existing.data.get("tags", [])) + [{"tag": tag} for tag in missing_tags]
        changed = True

    new_extra = _merge_extra(
        existing.data.get("extra", ""),
        pmid=entry.pmid or (record.pmid if record else ""),
        pmcid=record.pmcid if record else "",
        doi=entry.doi or (record.doi if record else ""),
        isbn=entry.isbn,
    )
    if new_extra != (existing.data.get("extra", "") or ""):
        payload["extra"] = new_extra
        changed = True

    if not existing.data.get("DOI") and (entry.doi or (record.doi if record else "")):
        payload["DOI"] = entry.doi or (record.doi if record else "")
        changed = True

    if entry.title and entry.title != existing.data.get("title", ""):
        payload["title"] = entry.title
        changed = True

    if entry.url and entry.url != existing.data.get("url", ""):
        payload["url"] = entry.url
        changed = True

    return payload if changed else None


def _apply_if_supported(payload: dict[str, Any], key: str, value: Any) -> None:
    if key in payload and value not in ("", None, [], {}):
        payload[key] = value


def _merge_extra(existing_extra: str, pmid: str = "", pmcid: str = "", doi: str = "", isbn: str = "") -> str:
    lines = [line.strip() for line in (existing_extra or "").splitlines() if line.strip()]
    existing_labels = {line.split(":", 1)[0].strip().lower() for line in lines if ":" in line}
    additions = []
    if pmid and "pmid" not in existing_labels:
        additions.append(f"PMID: {pmid}")
    if pmcid and "pmcid" not in existing_labels:
        additions.append(f"PMCID: {pmcid}")
    if doi and "doi" not in existing_labels:
        additions.append(f"DOI: {doi}")
    if isbn and "isbn" not in existing_labels:
        additions.append(f"ISBN: {isbn}")
    merged = lines + additions
    return "\n".join(merged).strip()


def _note_needed(zotero: ZoteroClient, parent_key: str, note_text: str) -> bool:
    note_norm = normalize_title(note_text)
    for existing_note in zotero.get_child_notes(parent_key):
        if normalize_title(_strip_html(existing_note)) == note_norm:
            return False
    return True


def _strip_html(value: str) -> str:
    return value.replace("<p>", "\n").replace("</p>", "").replace("<br>", "\n").replace("<br/>", "\n")


def _existing_from_saved(saved: dict[str, Any]) -> ExistingItem:
    data = saved["data"]
    return ExistingItem(
        key=saved["key"],
        version=int(saved["version"]),
        item_type=data.get("itemType", ""),
        data=data,
        title=data.get("title", ""),
        title_norm=normalize_title(data.get("title", "")),
        pmid=_extract_extra(data, "PMID"),
        doi=(data.get("DOI") or _extract_extra(data, "DOI")).strip(),
        isbn=(data.get("ISBN") or _extract_extra(data, "ISBN")).strip(),
    )


def _extract_extra(data: dict[str, Any], label: str) -> str:
    for line in (data.get("extra", "") or "").splitlines():
        if ":" not in line:
            continue
        left, right = line.split(":", 1)
        if left.strip().lower() == label.lower():
            return right.strip()
    return ""


def _write_logs(report: ImportReport) -> None:
    logs_dir = Path(__file__).resolve().parents[1] / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    import_report = logs_dir / "import_report.csv"
    errors_report = logs_dir / "errors.csv"
    _write_csv(import_report, report.results)
    _write_csv(errors_report, report.errors)


def _write_csv(path: Path, rows: list[ImportResult]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "timestamp",
                "index",
                "status",
                "action",
                "collection_name",
                "item_key",
                "title",
                "message",
                "raw_block",
            ],
        )
        writer.writeheader()
        timestamp = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        for row in rows:
            payload = asdict(row)
            payload["timestamp"] = timestamp
            writer.writerow(payload)
