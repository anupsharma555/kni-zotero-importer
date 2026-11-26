from __future__ import annotations

import copy
import hashlib
import html
import mimetypes
from pathlib import Path
import secrets
from typing import Any

import requests

from .dedupe import extract_extra_identifier, normalize_title
from .http_utils import build_retry_session
from .models import ExistingItem


class ZoteroClient:
    def __init__(self, library_id: str, api_key: str, library_type: str = "user", session: requests.Session | None = None) -> None:
        if not library_id or not api_key:
            raise ValueError("ZOTERO_LIBRARY_ID and ZOTERO_API_KEY are required")
        if library_type not in {"user", "group"}:
            raise ValueError("ZOTERO_LIBRARY_TYPE must be 'user' or 'group'")
        self.library_id = library_id
        self.api_key = api_key
        self.library_type = library_type
        self.session = session or build_retry_session()
        self.api_root = "https://api.zotero.org"
        self.base_url = f"https://api.zotero.org/{library_type}s/{library_id}"
        self._collections_cache: dict[str, str] | None = None
        self._items_cache: list[ExistingItem] | None = None
        self._template_cache: dict[str, dict[str, Any]] = {}
        self._child_notes_cache: dict[str, list[str]] = {}

    def seed_collections_cache(self, collections: dict[str, str]) -> None:
        self._collections_cache = dict(collections)

    def seed_items_cache(self, items: list[ExistingItem]) -> None:
        self._items_cache = list(items)

    def get_all_collections(self) -> dict[str, str]:
        if self._collections_cache is not None:
            return dict(self._collections_cache)
        collections: dict[str, str] = {}
        start = 0
        while True:
            response = self.session.get(
                f"{self.base_url}/collections",
                headers=self._headers(),
                params={"format": "json", "limit": 100, "start": start},
                timeout=30,
            )
            response.raise_for_status()
            payload = response.json()
            if not payload:
                break
            for item in payload:
                collections[item["data"]["name"]] = item["key"]
            if len(payload) < 100:
                break
            start += 100
        self._collections_cache = dict(collections)
        return collections

    def get_all_top_level_items(self) -> list[ExistingItem]:
        if self._items_cache is not None:
            return list(self._items_cache)
        existing: list[ExistingItem] = []
        start = 0
        while True:
            response = self.session.get(
                f"{self.base_url}/items/top",
                headers=self._headers(),
                params={"format": "json", "include": "data", "limit": 100, "start": start},
                timeout=30,
            )
            response.raise_for_status()
            payload = response.json()
            if not payload:
                break
            for item in payload:
                data = item["data"]
                item_type = data.get("itemType", "")
                if item_type in {"attachment", "note"}:
                    continue
                existing.append(
                    ExistingItem(
                        key=item["key"],
                        version=int(item["version"]),
                        item_type=item_type,
                        data=data,
                        title=data.get("title", ""),
                        title_norm=normalize_title(data.get("title", "")),
                        pmid=extract_extra_identifier(data.get("extra", ""), "PMID"),
                        doi=(data.get("DOI") or extract_extra_identifier(data.get("extra", ""), "DOI")).strip(),
                        isbn=(data.get("ISBN") or extract_extra_identifier(data.get("extra", ""), "ISBN")).strip(),
                    )
                )
            if len(payload) < 100:
                break
            start += 100
        self._items_cache = list(existing)
        return existing

    def get_item_template(self, item_type: str) -> dict[str, Any]:
        return self._get_item_template(item_type=item_type)

    def get_attachment_template(self, link_mode: str) -> dict[str, Any]:
        if link_mode not in {"imported_file", "imported_url", "linked_file", "linked_url"}:
            raise ValueError(f"Unsupported attachment linkMode: {link_mode}")
        return self._get_item_template(item_type="attachment", link_mode=link_mode)

    def _get_item_template(self, item_type: str, link_mode: str = "") -> dict[str, Any]:
        cache_key = f"{item_type}:{link_mode}" if link_mode else item_type
        if cache_key in self._template_cache:
            return copy.deepcopy(self._template_cache[cache_key])
        params = {"itemType": item_type}
        if link_mode:
            params["linkMode"] = link_mode
        response = self.session.get(
            f"{self.api_root}/items/new",
            headers=self._headers(),
            params=params,
            timeout=30,
        )
        response.raise_for_status()
        template = response.json()
        self._template_cache[cache_key] = copy.deepcopy(template)
        return template

    def get_child_notes(self, parent_key: str) -> list[str]:
        if parent_key in self._child_notes_cache:
            return list(self._child_notes_cache[parent_key])
        payload = [
            item
            for item in self.get_child_items(parent_key)
            if item.get("data", {}).get("itemType") == "note"
        ]
        notes = [item["data"].get("note", "") for item in payload]
        self._child_notes_cache[parent_key] = list(notes)
        return notes

    def get_child_attachments(self, parent_key: str) -> list[dict[str, Any]]:
        return [
            item["data"]
            for item in self.get_child_items(parent_key)
            if item.get("data", {}).get("itemType") == "attachment"
        ]

    def get_child_items(self, parent_key: str) -> list[dict[str, Any]]:
        response = self.session.get(
            f"{self.base_url}/items/{parent_key}/children",
            headers=self._headers(),
            params={"format": "json", "include": "data", "limit": 100},
            timeout=30,
        )
        response.raise_for_status()
        return response.json()

    def get_library_version(self) -> int:
        response = self.session.get(
            f"{self.base_url}/items/top",
            headers=self._headers(),
            params={"format": "json", "include": "data", "limit": 1},
            timeout=30,
        )
        response.raise_for_status()
        value = response.headers.get("Last-Modified-Version")
        if value is None:
            raise RuntimeError("Zotero response did not include Last-Modified-Version")
        return int(value)

    def get_trashed_items(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        start = 0
        while True:
            response = self.session.get(
                f"{self.base_url}/items/trash",
                headers=self._headers(),
                params={"format": "json", "include": "data", "limit": 100, "start": start},
                timeout=30,
            )
            response.raise_for_status()
            payload = response.json()
            items.extend(payload)
            if len(payload) < 100:
                break
            start += 100
        return items

    def create_item(self, payload: dict[str, Any]) -> dict[str, Any]:
        saved = self._write_items([payload], versioned=False)[0]
        self._items_cache = None
        return saved

    def update_item(self, payload: dict[str, Any]) -> dict[str, Any]:
        saved = self._write_items([payload], versioned=True)[0]
        self._items_cache = None
        return saved

    def delete_item(self, item_key: str, version: int) -> None:
        headers = self._headers()
        headers["If-Unmodified-Since-Version"] = str(version)
        response = self.session.delete(f"{self.base_url}/items/{item_key}", headers=headers, timeout=30)
        response.raise_for_status()
        self._items_cache = None
        self._child_notes_cache.clear()

    def create_child_note(self, parent_key: str, note_text: str) -> dict[str, Any]:
        template = self.get_item_template("note")
        template["parentItem"] = parent_key
        template["note"] = note_to_html(note_text)
        saved = self.create_item(template)
        self._child_notes_cache.pop(parent_key, None)
        return saved

    def create_child_attachment(
        self,
        parent_key: str,
        *,
        source: str,
        title: str = "",
        content_type: str = "",
        link_local_file: bool = False,
    ) -> dict[str, Any]:
        if _is_http_url(source):
            return self.create_child_url_attachment(
                parent_key,
                url=source,
                title=title,
                content_type=content_type,
            )
        if link_local_file:
            return self.create_child_linked_file_attachment(
                parent_key,
                file_path=Path(source).expanduser(),
                title=title,
                content_type=content_type,
            )
        return self.create_child_file_attachment(
            parent_key,
            file_path=Path(source).expanduser(),
            title=title,
            content_type=content_type,
        )

    def create_child_url_attachment(
        self,
        parent_key: str,
        *,
        url: str,
        title: str = "",
        content_type: str = "",
    ) -> dict[str, Any]:
        template = self.get_attachment_template("imported_url")
        filename = Path(url.split("?", 1)[0]).name or "attachment.pdf"
        template["parentItem"] = parent_key
        template["title"] = title or filename
        template["url"] = url
        template["contentType"] = content_type or mimetypes.guess_type(filename)[0] or "application/pdf"
        template["filename"] = filename
        return self.create_item(template)

    def create_child_linked_file_attachment(
        self,
        parent_key: str,
        *,
        file_path: Path,
        title: str = "",
        content_type: str = "",
    ) -> dict[str, Any]:
        if not file_path.exists() or not file_path.is_file():
            raise FileNotFoundError(f"Attachment file not found: {file_path}")
        absolute_path = file_path.resolve()
        guessed_content_type = content_type or mimetypes.guess_type(absolute_path.name)[0] or "application/octet-stream"
        template = self.get_attachment_template("linked_file")
        template["parentItem"] = parent_key
        template["title"] = title or absolute_path.name
        template["contentType"] = guessed_content_type
        template["path"] = str(absolute_path)
        return self.create_item(template)

    def create_child_file_attachment(
        self,
        parent_key: str,
        *,
        file_path: Path,
        title: str = "",
        content_type: str = "",
    ) -> dict[str, Any]:
        if not file_path.exists() or not file_path.is_file():
            raise FileNotFoundError(f"Attachment file not found: {file_path}")
        guessed_content_type = content_type or mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
        template = self.get_attachment_template("imported_file")
        template["parentItem"] = parent_key
        template["title"] = title or file_path.name
        template["contentType"] = guessed_content_type
        template["filename"] = file_path.name
        saved = self.create_item(template)
        self.upload_attachment_file(saved["key"], file_path=file_path, content_type=guessed_content_type)
        return saved

    def upload_attachment_file(self, attachment_key: str, *, file_path: Path, content_type: str) -> dict[str, Any]:
        body = file_path.read_bytes()
        stat = file_path.stat()
        endpoint = f"{self.base_url}/items/{attachment_key}/file"
        request_payload = {
            "md5": hashlib.md5(body).hexdigest(),
            "filename": file_path.name,
            "filesize": str(len(body)),
            "mtime": str(int(stat.st_mtime * 1000)),
        }
        auth_headers = self._headers()
        auth_headers["Content-Type"] = "application/x-www-form-urlencoded"
        auth_headers["If-None-Match"] = "*"
        response = self.session.post(endpoint, headers=auth_headers, data=request_payload, timeout=30)
        response.raise_for_status()
        upload = response.json()
        if upload.get("exists"):
            return upload

        upload_body = (
            str(upload["prefix"]).encode("utf-8")
            + body
            + str(upload["suffix"]).encode("utf-8")
        )
        upload_headers = {"Content-Type": upload.get("contentType", content_type)}
        upload_response = self.session.post(upload["url"], headers=upload_headers, data=upload_body, timeout=60)
        upload_response.raise_for_status()

        register_headers = self._headers()
        register_headers["Content-Type"] = "application/x-www-form-urlencoded"
        register_headers["If-None-Match"] = "*"
        register_response = self.session.post(
            endpoint,
            headers=register_headers,
            data={"upload": upload["uploadKey"]},
            timeout=30,
        )
        register_response.raise_for_status()
        return upload

    def create_collection(self, name: str, parent_collection: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"name": name}
        if parent_collection:
            payload["parentCollection"] = parent_collection
        saved = self._write_collections([payload])[0]
        self._collections_cache = None
        return saved

    def _write_items(self, payload: list[dict[str, Any]], versioned: bool) -> list[dict[str, Any]]:
        headers = self._headers(write=True)
        if not versioned:
            headers["Zotero-Write-Token"] = secrets.token_hex(16)
        response = self.session.post(f"{self.base_url}/items", headers=headers, json=payload, timeout=30)
        response.raise_for_status()
        body = response.json()
        saved: list[dict[str, Any]] = []
        failed = body.get("failed", {})
        if failed:
            first_error = next(iter(failed.values()))
            raise RuntimeError(first_error.get("message", "Zotero write failed"))
        successful = body.get("successful", {})
        for index in sorted(successful, key=int):
            saved.append(successful[index])
        return saved

    def _headers(self, write: bool = False) -> dict[str, str]:
        headers = {"Zotero-API-Key": self.api_key}
        if write:
            headers["Content-Type"] = "application/json"
        return headers

    def _write_collections(self, payload: list[dict[str, Any]]) -> list[dict[str, Any]]:
        headers = self._headers(write=True)
        headers["Zotero-Write-Token"] = secrets.token_hex(16)
        response = self.session.post(f"{self.base_url}/collections", headers=headers, json=payload, timeout=30)
        response.raise_for_status()
        body = response.json()
        saved: list[dict[str, Any]] = []
        failed = body.get("failed", {})
        if failed:
            first_error = next(iter(failed.values()))
            raise RuntimeError(first_error.get("message", "Zotero collection write failed"))
        successful = body.get("successful", {})
        for index in sorted(successful, key=int):
            saved.append(successful[index])
        return saved


def note_to_html(note_text: str) -> str:
    escaped = html.escape(note_text.strip())
    return "".join(f"<p>{line}</p>" for line in escaped.splitlines() if line.strip()) or "<p></p>"


def _is_http_url(value: str) -> bool:
    return value.startswith("http://") or value.startswith("https://")
