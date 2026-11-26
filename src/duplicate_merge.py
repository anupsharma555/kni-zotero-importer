from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from collections import Counter
from pathlib import Path
from typing import Any

from .importer import ImportRuntime


ALLOWED_CHILD_ACTIONS = {
    "transfer_to_survivor_before_trash",
    "discard_exact_duplicate_with_trashed_parent",
}


def _canonical_checksum(payload: dict[str, Any]) -> str:
    unsigned = dict(payload)
    unsigned.pop("plan_checksum_sha256", None)
    return hashlib.sha256(
        json.dumps(unsigned, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _attachment_identity(item: dict[str, Any]) -> str:
    data = item.get("data", {})
    md5 = str(data.get("md5") or "").casefold()
    if md5:
        return f"md5:{md5}"
    enclosure = item.get("links", {}).get("enclosure", {})
    parts = (
        str(data.get("linkMode") or ""),
        str(data.get("url") or "").rstrip("/").casefold(),
        str(data.get("filename") or "").casefold(),
        str(enclosure.get("length") or ""),
    )
    return "fallback:" + hashlib.sha256("\0".join(parts).encode()).hexdigest()[:24]


def _note_identity(item: dict[str, Any]) -> str:
    body = str(item.get("data", {}).get("note") or "")
    return "sha256:" + hashlib.sha256(body.encode()).hexdigest()


def validate_duplicate_merge_plan(
    plan_path: Path,
    *,
    runtime: ImportRuntime | None = None,
) -> dict[str, Any]:
    """Validate a duplicate merge plan against live Zotero without writing."""
    payload = json.loads(plan_path.read_text(encoding="utf-8"))
    expected_checksum = str(payload.get("plan_checksum_sha256") or "")
    actual_checksum = _canonical_checksum(payload)
    if not expected_checksum or expected_checksum != actual_checksum:
        raise ValueError("Merge plan checksum is missing or invalid")
    if payload.get("read_only_plan") is not True:
        raise ValueError("Merge plan must be marked read_only_plan=true")
    if payload.get("live_zotero_changes_performed") is not False:
        raise ValueError("Merge plan must state live_zotero_changes_performed=false")
    if payload.get("execution_requires_safe_delete_approvals") is not True:
        raise ValueError("Merge plan is missing the safe-delete approval gate")
    if payload.get("problems"):
        raise ValueError("Merge plan contains unresolved problems")

    runtime = runtime or ImportRuntime.from_env()
    runtime.zotero._items_cache = None
    parents = {item.key: item for item in runtime.zotero.get_all_top_level_items()}
    live_library_version = runtime.zotero.get_library_version()
    errors: list[str] = []
    seen_survivors: set[str] = set()
    seen_merge_parents: set[str] = set()
    seen_children: set[str] = set()
    action_counts: Counter[str] = Counter()
    metadata_counts: Counter[str] = Counter()
    verified_children = 0

    for operation in payload.get("operations", []):
        group_id = str(operation.get("duplicate_group_id") or "unknown")
        survivor = operation.get("survivor", {})
        survivor_key = str(survivor.get("item_key") or "")
        if survivor_key in seen_survivors:
            errors.append(f"{group_id}: repeated survivor {survivor_key}")
        seen_survivors.add(survivor_key)
        live_survivor = parents.get(survivor_key)
        if live_survivor is None:
            errors.append(f"{group_id}: survivor {survivor_key} is missing")
        elif live_survivor.version != int(survivor.get("expected_version", -1)):
            errors.append(
                f"{group_id}: survivor {survivor_key} version mismatch "
                f"expected={survivor.get('expected_version')} actual={live_survivor.version}"
            )

        metadata = operation.get("metadata_updates", {})
        metadata_counts["collection_memberships"] += len(metadata.get("add_collection_keys", []))
        metadata_counts["tags"] += len(metadata.get("add_tags", []))
        if metadata.get("canonical_title"):
            metadata_counts["canonical_titles"] += 1

        merge_parents = operation.get("merge_parents", [])
        merge_keys = [str(parent.get("item_key") or "") for parent in merge_parents]
        if operation.get("trash_parent_keys_after_preservation") != merge_keys:
            errors.append(f"{group_id}: trash-parent list does not match merge-parent order")
        if survivor_key in merge_keys:
            errors.append(f"{group_id}: survivor is also listed as a merge parent")

        planned_children_by_parent: dict[str, dict[str, dict[str, Any]]] = {
            key: {} for key in merge_keys
        }
        for kind, field in (("attachment", "attachment_actions"), ("note", "note_actions")):
            for action in operation.get(field, []):
                child_key = str(action.get("child_key") or "")
                source_parent = str(action.get("source_parent_key") or "")
                if action.get("action") not in ALLOWED_CHILD_ACTIONS:
                    errors.append(f"{group_id}: invalid child action for {child_key}")
                if source_parent not in planned_children_by_parent:
                    errors.append(f"{group_id}: child {child_key} has unknown source parent")
                    continue
                if child_key in seen_children:
                    errors.append(f"{group_id}: repeated child key {child_key}")
                seen_children.add(child_key)
                planned_children_by_parent[source_parent][child_key] = {"kind": kind, **action}
                action_counts[str(action.get("action")) + ":" + kind] += 1

        for parent in merge_parents:
            parent_key = str(parent.get("item_key") or "")
            if parent_key in seen_merge_parents:
                errors.append(f"{group_id}: repeated merge parent {parent_key}")
            seen_merge_parents.add(parent_key)
            live_parent = parents.get(parent_key)
            if live_parent is None:
                errors.append(f"{group_id}: merge parent {parent_key} is missing")
            elif live_parent.version != int(parent.get("expected_version", -1)):
                errors.append(
                    f"{group_id}: merge parent {parent_key} version mismatch "
                    f"expected={parent.get('expected_version')} actual={live_parent.version}"
                )

            children = runtime.zotero.get_child_items(parent_key)
            relevant = {
                str(child.get("key") or ""): child
                for child in children
                if child.get("data", {}).get("itemType") in {"attachment", "note"}
            }
            planned = planned_children_by_parent[parent_key]
            if set(relevant) != set(planned):
                errors.append(
                    f"{group_id}: child set mismatch for {parent_key}; "
                    f"missing={sorted(set(planned) - set(relevant))} "
                    f"unexpected={sorted(set(relevant) - set(planned))}"
                )
            for child_key in sorted(set(relevant).intersection(planned)):
                child = relevant[child_key]
                spec = planned[child_key]
                actual_version = int(child.get("version", -1))
                if actual_version != int(spec.get("expected_version", -1)):
                    errors.append(
                        f"{group_id}: child {child_key} version mismatch "
                        f"expected={spec.get('expected_version')} actual={actual_version}"
                    )
                data = child.get("data", {})
                if str(data.get("parentItem") or "") != parent_key:
                    errors.append(f"{group_id}: child {child_key} parent mismatch")
                identity = _attachment_identity(child) if spec["kind"] == "attachment" else _note_identity(child)
                if identity != spec.get("identity"):
                    errors.append(f"{group_id}: child {child_key} identity mismatch")
                verified_children += 1

    expected_summary = payload.get("summary", {})
    observed = {
        "merge_operation_count": len(payload.get("operations", [])),
        "survivor_count": len(seen_survivors),
        "parent_records_to_trash_count": len(seen_merge_parents),
        "collection_memberships_to_add_count": metadata_counts["collection_memberships"],
        "tags_to_add_count": metadata_counts["tags"],
        "attachments_to_transfer_count": action_counts["transfer_to_survivor_before_trash:attachment"],
        "duplicate_attachments_to_discard_count": action_counts["discard_exact_duplicate_with_trashed_parent:attachment"],
        "notes_to_transfer_count": action_counts["transfer_to_survivor_before_trash:note"],
        "duplicate_notes_to_discard_count": action_counts["discard_exact_duplicate_with_trashed_parent:note"],
    }
    for key, value in observed.items():
        if int(expected_summary.get(key, -1)) != value:
            errors.append(f"summary mismatch for {key}: expected={expected_summary.get(key)} actual={value}")

    receipt = {
        "receipt_version": "zotero-duplicate-merge-dry-run-v1",
        "dry_run": True,
        "live_zotero_write_performed": False,
        "plan_path": str(plan_path.resolve()),
        "plan_checksum_sha256": actual_checksum,
        "planned_library_version": int(payload.get("library_version") or 0),
        "live_library_version": live_library_version,
        "validated": not errors,
        "error_count": len(errors),
        "errors": errors,
        "observed_actions": observed,
        "verified_child_count": verified_children,
        "canonical_titles_to_update_count": metadata_counts["canonical_titles"],
        "excluded_manual_group_count": len(payload.get("excluded_manual_groups", [])),
        "next_gate": "explicit_safe_delete_gate_two_approval_required",
    }
    receipt["receipt_checksum_sha256"] = hashlib.sha256(
        json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return receipt


def _write_journal(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def execute_duplicate_merge_plan(
    plan_path: Path,
    *,
    journal_path: Path,
    runtime: ImportRuntime | None = None,
    confirm_reversible_trash: bool = False,
) -> dict[str, Any]:
    """Preserve duplicate content, then move redundant parents to Zotero Trash."""
    if not confirm_reversible_trash:
        raise ValueError("Live execution requires confirm_reversible_trash=true")
    if journal_path.exists():
        raise ValueError(f"Refusing to overwrite execution journal: {journal_path}")

    runtime = runtime or ImportRuntime.from_env()
    dry_run_receipt = validate_duplicate_merge_plan(plan_path, runtime=runtime)
    if not dry_run_receipt["validated"]:
        raise ValueError("Live execution refused because the current-state dry run failed")
    payload = json.loads(plan_path.read_text(encoding="utf-8"))
    parents = {item.key: item for item in runtime.zotero.get_all_top_level_items()}
    started_at = datetime.now(timezone.utc).isoformat()
    journal: dict[str, Any] = {
        "journal_version": "zotero-duplicate-merge-live-v1",
        "status": "in_progress",
        "started_at": started_at,
        "completed_at": None,
        "plan_path": str(plan_path.resolve()),
        "plan_checksum_sha256": payload["plan_checksum_sha256"],
        "preflight_receipt_checksum_sha256": dry_run_receipt["receipt_checksum_sha256"],
        "safe_delete_gate_two_approved": True,
        "permanent_deletion_performed": False,
        "completed_actions": [],
        "verification": {},
        "error": None,
    }
    _write_journal(journal_path, journal)

    try:
        # Phase 1: preserve collection membership, tags, and canonical titles.
        for operation in payload["operations"]:
            metadata = operation["metadata_updates"]
            if not (
                metadata.get("canonical_title")
                or metadata.get("add_collection_keys")
                or metadata.get("add_tags")
            ):
                continue
            survivor_key = operation["survivor"]["item_key"]
            existing = parents[survivor_key]
            update: dict[str, Any] = {"key": survivor_key, "version": existing.version}
            if metadata.get("canonical_title"):
                update["title"] = metadata["canonical_title"]
            if metadata.get("add_collection_keys"):
                update["collections"] = sorted(set(existing.data.get("collections", [])).union(metadata["add_collection_keys"]))
            if metadata.get("add_tags"):
                existing_tags = list(existing.data.get("tags", []))
                existing_names = {str(tag.get("tag") or "") for tag in existing_tags}
                update["tags"] = existing_tags + [
                    {"tag": tag} for tag in metadata["add_tags"] if tag not in existing_names
                ]
            saved = runtime.zotero.update_item(update)
            journal["completed_actions"].append({
                "phase": "preserve_metadata",
                "item_key": survivor_key,
                "saved_version": int(saved["version"]),
            })
            _write_journal(journal_path, journal)

        # Phase 2: re-parent every unique note and attachment before trashing.
        for operation in payload["operations"]:
            survivor_key = operation["survivor"]["item_key"]
            for field in ("attachment_actions", "note_actions"):
                for action in operation[field]:
                    if action["action"] != "transfer_to_survivor_before_trash":
                        continue
                    saved = runtime.zotero.update_item({
                        "key": action["child_key"],
                        "version": int(action["expected_version"]),
                        "parentItem": survivor_key,
                    })
                    journal["completed_actions"].append({
                        "phase": "transfer_child",
                        "item_key": action["child_key"],
                        "destination_parent_key": survivor_key,
                        "saved_version": int(saved["version"]),
                    })
                    _write_journal(journal_path, journal)

        # Phase 3: reversible Trash only. No DELETE requests are used.
        for operation in payload["operations"]:
            for parent in operation["merge_parents"]:
                saved = runtime.zotero.update_item({
                    "key": parent["item_key"],
                    "version": int(parent["expected_version"]),
                    "deleted": 1,
                })
                journal["completed_actions"].append({
                    "phase": "move_parent_to_trash",
                    "item_key": parent["item_key"],
                    "saved_version": int(saved["version"]),
                })
                _write_journal(journal_path, journal)

        runtime.zotero._items_cache = None
        active_keys = {item.key for item in runtime.zotero.get_all_top_level_items()}
        trashed = {str(item.get("key") or ""): item for item in runtime.zotero.get_trashed_items()}
        planned_survivors = {
            operation["survivor"]["item_key"] for operation in payload["operations"]
        }
        planned_trashed = {
            parent["item_key"]
            for operation in payload["operations"]
            for parent in operation["merge_parents"]
        }
        transferred = {
            action["child_key"]: operation["survivor"]["item_key"]
            for operation in payload["operations"]
            for field in ("attachment_actions", "note_actions")
            for action in operation[field]
            if action["action"] == "transfer_to_survivor_before_trash"
        }
        transfer_errors: list[str] = []
        transferred_by_parent: dict[str, set[str]] = {}
        for child_key, survivor_key in transferred.items():
            if survivor_key not in transferred_by_parent:
                transferred_by_parent[survivor_key] = {
                    str(child.get("key") or "")
                    for child in runtime.zotero.get_child_items(survivor_key)
                }
            if child_key not in transferred_by_parent[survivor_key]:
                transfer_errors.append(f"{child_key} not found under {survivor_key}")
        missing_survivors = sorted(planned_survivors - active_keys)
        still_active_parents = sorted(planned_trashed.intersection(active_keys))
        missing_from_trash = sorted(planned_trashed - set(trashed))
        deleted_flags_wrong = sorted(
            key for key in planned_trashed.intersection(trashed)
            if not bool(trashed[key].get("data", {}).get("deleted"))
        )
        verification_errors = [
            *(f"missing survivor {key}" for key in missing_survivors),
            *(f"parent still active {key}" for key in still_active_parents),
            *(f"parent missing from Trash {key}" for key in missing_from_trash),
            *(f"Trash flag missing for {key}" for key in deleted_flags_wrong),
            *transfer_errors,
        ]
        journal["verification"] = {
            "survivors_active_count": len(planned_survivors - set(missing_survivors)),
            "parents_in_trash_count": len(planned_trashed - set(missing_from_trash)),
            "transferred_children_verified_count": len(transferred) - len(transfer_errors),
            "verification_error_count": len(verification_errors),
            "errors": verification_errors,
            "post_execution_library_version": runtime.zotero.get_library_version(),
        }
        journal["status"] = "complete" if not verification_errors else "verification_failed"
        journal["completed_at"] = datetime.now(timezone.utc).isoformat()
    except Exception as exc:
        journal["status"] = "execution_failed"
        journal["error"] = f"{type(exc).__name__}: {exc}"
        journal["completed_at"] = datetime.now(timezone.utc).isoformat()
        _write_journal(journal_path, journal)
        raise

    unsigned = dict(journal)
    journal["journal_checksum_sha256"] = hashlib.sha256(
        json.dumps(unsigned, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    _write_journal(journal_path, journal)
    return journal
