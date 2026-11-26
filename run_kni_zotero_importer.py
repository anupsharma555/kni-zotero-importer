#!/usr/bin/env python3

"""GUI and CLI launcher for KNI Zotero Importer."""

from __future__ import annotations

import argparse
import importlib.util
import os
from pathlib import Path
import subprocess
import sys

GUI_MODE_ARGS = {
    "--cli",
    "--stdin-file",
    "--article-url",
    "--cleanup-collection-report",
    "--cleanup-collection",
    "--cleanup-duplicate-children",
    "--merge-duplicate-plan",
    "--list-collections",
    "-h",
    "--help",
}


def _needs_gui(argv: list[str]) -> bool:
    return not any(arg in GUI_MODE_ARGS for arg in argv)


def _module_available(module_name: str) -> bool:
    return importlib.util.find_spec(module_name) is not None


def _current_interpreter_satisfies(wants_gui: bool) -> bool:
    required = ["requests", "dotenv"]
    if wants_gui:
        required.extend(["tkinter", "_tkinter"])
    return all(_module_available(module_name) for module_name in required)


def _interpreter_satisfies(python_path: Path, wants_gui: bool) -> bool:
    probe = (
        "import importlib.util, sys\n"
        f"mods = {['requests', 'dotenv', 'tkinter', '_tkinter'] if wants_gui else ['requests', 'dotenv']}\n"
        "ok = all(importlib.util.find_spec(m) is not None for m in mods)\n"
        "raise SystemExit(0 if ok else 1)\n"
    )
    result = subprocess.run([str(python_path), "-c", probe], capture_output=True)
    return result.returncode == 0


def _prefer_project_venv() -> None:
    wants_gui = _needs_gui(sys.argv[1:])
    if _current_interpreter_satisfies(wants_gui):
        return
    project_root = Path(__file__).resolve().parent
    candidates = [
        Path("/Library/Frameworks/Python.framework/Versions/3.10/bin/python3"),
        project_root / ".venv" / "bin" / "python3",
    ]
    current = Path(sys.executable).resolve()
    for candidate in candidates:
        if not candidate.exists():
            continue
        target = candidate.resolve()
        if target == current:
            continue
        if _interpreter_satisfies(target, wants_gui):
            os.execv(str(target), [str(target), str(project_root / "run_kni_zotero_importer.py"), *sys.argv[1:]])


_prefer_project_venv()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="KNI Zotero Importer")
    parser.add_argument("--stdin-file", default="", help="Read entries from a text file instead of the GUI")
    parser.add_argument("--cleanup-collection-report", default="", help="Remove listed item keys from a Zotero collection using a JSON cleanup report")
    parser.add_argument("--cleanup-collection", default="", help="Remove all collection members except --keep-item-key values")
    parser.add_argument("--cleanup-duplicate-children", action="store_true", help="Delete duplicate child notes/attachments under explicit parent item keys")
    parser.add_argument("--merge-duplicate-plan", default="", help="Validate a version-pinned duplicate merge plan without writing to Zotero")
    parser.add_argument("--merge-journal", default="", help="Write the live duplicate consolidation journal to this new JSON file")
    parser.add_argument("--confirm-merge-trash", action="store_true", help="Execute an approved duplicate plan using reversible Zotero Trash operations")
    parser.add_argument("--keep-item-key", action="append", default=[], help="Item key to retain when using --cleanup-collection; repeat for multiple keys")
    parser.add_argument("--parent-item-key", action="append", default=[], help="Parent item key for --cleanup-duplicate-children; repeat for multiple keys")
    parser.add_argument("--list-collections", action="store_true", help="Print Zotero collection names and exit")
    parser.add_argument("--cli", action="store_true", help="Read entries interactively from the terminal")
    parser.add_argument("--article-url", default="", help="Fetch citation metadata from an article URL and import it")
    parser.add_argument("--collection", default="", help="Destination Zotero collection for --article-url")
    parser.add_argument("--tags", default="", help="Semicolon- or comma-separated tags for --article-url")
    parser.add_argument("--note", default="", help="Child note text for --article-url")
    parser.add_argument("--note-file", default="", help="Read child note text for --article-url from a UTF-8 text file")
    parser.add_argument("--write", action="store_true", help="Write --article-url imports to Zotero; URL mode is dry-run by default")
    parser.add_argument("--dry-run", action="store_true", help="Parse and resolve without writing to Zotero")
    parser.add_argument("--create-missing-collections", action="store_true", help="Create missing top-level Zotero collections when needed")
    parser.add_argument(
        "--link-local-attachments",
        action="store_true",
        help="Create local file attachments as Zotero linked-file child items instead of uploading bytes to Zotero File Storage",
    )
    parser.add_argument(
        "--refresh-cache",
        action="store_true",
        help="Refresh Zotero collections and item indexes from the live API before resolving imports",
    )
    return parser


def _runtime_if_refresh_requested(refresh_cache: bool):
    if not refresh_cache:
        return None
    from src.importer import ImportRuntime

    runtime = ImportRuntime.from_env()
    runtime.refresh()
    return runtime


def read_cli_input() -> str:
    print("Paste entries below. End input with a line containing only END.")
    lines: list[str] = []
    while True:
        line = input()
        if line.strip() == "END":
            break
        lines.append(line)
    return "\n".join(lines)


def main() -> int:
    args = build_parser().parse_args()
    if args.list_collections:
        from src.importer import ImportRuntime

        runtime = ImportRuntime.from_env()
        collections = runtime.refresh_collections() if args.refresh_cache else runtime.zotero.get_all_collections()
        for name in sorted(collections):
            print(name)
        return 0
    if args.merge_duplicate_plan:
        if args.dry_run and args.confirm_merge_trash:
            build_parser().error("--dry-run and --confirm-merge-trash cannot be used together")
        if not args.dry_run and not args.confirm_merge_trash:
            build_parser().error("--merge-duplicate-plan requires --dry-run or --confirm-merge-trash")
        from src.duplicate_merge import execute_duplicate_merge_plan, validate_duplicate_merge_plan

        runtime = _runtime_if_refresh_requested(args.refresh_cache)
        if args.confirm_merge_trash:
            if not args.merge_journal:
                build_parser().error("--merge-journal is required with --confirm-merge-trash")
            receipt = execute_duplicate_merge_plan(
                Path(args.merge_duplicate_plan),
                journal_path=Path(args.merge_journal),
                runtime=runtime,
                confirm_reversible_trash=True,
            )
        else:
            receipt = validate_duplicate_merge_plan(
                Path(args.merge_duplicate_plan),
                runtime=runtime,
            )
        import json

        print(json.dumps(receipt, indent=2, sort_keys=True))
        if args.confirm_merge_trash:
            return 0 if receipt["status"] == "complete" else 1
        return 0 if receipt["validated"] else 1
    if args.article_url:
        if not args.collection.strip():
            build_parser().error("--collection is required with --article-url")
        if args.write and args.dry_run:
            build_parser().error("--write and --dry-run cannot be used together")
        from src.article_import import build_article_import_text
        from src.importer import run_import_from_text_with_options

        note = args.note
        if args.note_file:
            note = Path(args.note_file).read_text(encoding="utf-8")
        text = build_article_import_text(
            url=args.article_url,
            collection=args.collection,
            tags=args.tags if args.tags else None,
            note=note,
        )
        print("Generated import block:")
        print(text)
        report = run_import_from_text_with_options(
            text=text,
            dry_run=not args.write,
            runtime=_runtime_if_refresh_requested(args.refresh_cache),
            create_missing_collections=args.create_missing_collections,
            link_local_attachments=args.link_local_attachments,
        )
        print(report.render_text())
        return 0 if not report.has_errors else 1
    if args.cleanup_collection_report:
        from src.importer import cleanup_collection_from_report

        report = cleanup_collection_from_report(
            Path(args.cleanup_collection_report),
            dry_run=args.dry_run,
            runtime=_runtime_if_refresh_requested(args.refresh_cache),
            collection_name=args.collection,
        )
        print(report.render_text())
        return 0 if not report.has_errors else 1
    if args.cleanup_collection:
        from src.importer import cleanup_collection_to_keep_keys

        report = cleanup_collection_to_keep_keys(
            args.cleanup_collection,
            args.keep_item_key,
            dry_run=args.dry_run,
            runtime=_runtime_if_refresh_requested(args.refresh_cache),
        )
        print(report.render_text())
        return 0 if not report.has_errors else 1
    if args.cleanup_duplicate_children:
        from src.importer import cleanup_duplicate_child_items

        report = cleanup_duplicate_child_items(
            args.parent_item_key,
            dry_run=args.dry_run,
            runtime=_runtime_if_refresh_requested(args.refresh_cache),
        )
        print(report.render_text())
        return 0 if not report.has_errors else 1
    if args.stdin_file:
        from src.importer import run_import_from_text_with_options

        text = Path(args.stdin_file).read_text(encoding="utf-8")
        report = run_import_from_text_with_options(
            text=text,
            dry_run=args.dry_run,
            runtime=_runtime_if_refresh_requested(args.refresh_cache),
            create_missing_collections=args.create_missing_collections,
            link_local_attachments=args.link_local_attachments,
        )
        print(report.render_text())
        return 0 if not report.has_errors else 1
    if args.cli:
        from src.importer import run_import_from_text_with_options

        text = read_cli_input()
        report = run_import_from_text_with_options(
            text=text,
            dry_run=args.dry_run,
            runtime=_runtime_if_refresh_requested(args.refresh_cache),
            create_missing_collections=args.create_missing_collections,
            link_local_attachments=args.link_local_attachments,
        )
        print(report.render_text())
        return 0 if not report.has_errors else 1
    from src.gui import launch_gui

    launch_gui()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
