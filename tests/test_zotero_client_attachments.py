from pathlib import Path

from src.zotero_client import ZoteroClient


class FakeResponse:
    def __init__(self, payload=None, status_code=200, url="https://api.zotero.org/upload"):
        self.payload = payload
        self.status_code = status_code
        self.url = url

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self.payload

    def geturl(self):
        return self.url


class FakeSession:
    def __init__(self):
        self.get_calls = []
        self.post_calls = []
        self.created_items = []

    def get(self, url, headers=None, params=None, timeout=None):
        self.get_calls.append({"url": url, "headers": headers, "params": params, "timeout": timeout})
        assert params == {"itemType": "attachment", "linkMode": "imported_file"}
        return FakeResponse(
            {
                "itemType": "attachment",
                "linkMode": "imported_file",
                "title": "",
                "url": "",
                "note": "",
                "tags": [],
                "relations": {},
                "contentType": "",
                "charset": "",
                "filename": "",
                "md5": None,
                "mtime": None,
            }
        )

    def post(self, url, headers=None, json=None, data=None, timeout=None):
        self.post_calls.append(
            {"url": url, "headers": headers, "json": json, "data": data, "timeout": timeout}
        )
        if url.endswith("/items") and json:
            self.created_items.append(json[0])
            return FakeResponse(
                {
                    "successful": {
                        "0": {
                            "key": "ATT12345",
                            "version": 1,
                            "data": dict(json[0], key="ATT12345", version=1),
                        }
                    },
                    "failed": {},
                }
            )
        if url.endswith("/items/ATT12345/file") and isinstance(data, dict) and "md5" in data:
            return FakeResponse(
                {
                    "url": "https://upload.zotero.test/",
                    "contentType": "multipart/form-data; boundary=test",
                    "prefix": "--test\r\n",
                    "suffix": "\r\n--test--",
                    "uploadKey": "UPLOAD123",
                }
            )
        if url == "https://upload.zotero.test/":
            return FakeResponse({}, status_code=201)
        if url.endswith("/items/ATT12345/file") and data == {"upload": "UPLOAD123"}:
            return FakeResponse({}, status_code=204)
        raise AssertionError(f"unexpected POST: {url} {data}")


class LinkedFileSession:
    def __init__(self):
        self.get_calls = []
        self.created_items = []

    def get(self, url, headers=None, params=None, timeout=None):
        self.get_calls.append({"url": url, "headers": headers, "params": params, "timeout": timeout})
        assert params == {"itemType": "attachment", "linkMode": "linked_file"}
        return FakeResponse(
            {
                "itemType": "attachment",
                "linkMode": "linked_file",
                "title": "",
                "accessDate": "",
                "note": "",
                "tags": [],
                "collections": [],
                "relations": {},
                "contentType": "",
                "charset": "",
                "path": "",
            }
        )

    def post(self, url, headers=None, json=None, data=None, timeout=None):
        if url.endswith("/items") and json:
            self.created_items.append(json[0])
            return FakeResponse(
                {
                    "successful": {
                        "0": {
                            "key": "LINK1234",
                            "version": 1,
                            "data": dict(json[0], key="LINK1234", version=1),
                        }
                    },
                    "failed": {},
                }
            )
        raise AssertionError(f"unexpected POST: {url} {data}")


def test_create_child_file_attachment_creates_item_uploads_and_registers_file(tmp_path):
    pdf_path = tmp_path / "clinical-ai.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\n% test\n")
    session = FakeSession()
    client = ZoteroClient(library_id="123", api_key="key", session=session)

    saved = client.create_child_file_attachment("PARENT1", file_path=pdf_path)

    assert saved["key"] == "ATT12345"
    assert session.created_items[0]["parentItem"] == "PARENT1"
    assert session.created_items[0]["filename"] == "clinical-ai.pdf"
    assert session.created_items[0]["contentType"] == "application/pdf"
    assert session.post_calls[1]["data"]["filename"] == "clinical-ai.pdf"
    assert session.post_calls[1]["headers"]["If-None-Match"] == "*"
    assert session.post_calls[2]["url"] == "https://upload.zotero.test/"
    assert b"%PDF-1.4" in session.post_calls[2]["data"]
    assert session.post_calls[3]["data"] == {"upload": "UPLOAD123"}


def test_create_child_linked_file_attachment_creates_path_attachment(tmp_path):
    pdf_path = tmp_path / "clinical-ai.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\n% test\n")
    session = LinkedFileSession()
    client = ZoteroClient(library_id="123", api_key="key", session=session)

    saved = client.create_child_linked_file_attachment("PARENT1", file_path=pdf_path)

    assert saved["key"] == "LINK1234"
    assert session.created_items[0]["parentItem"] == "PARENT1"
    assert session.created_items[0]["linkMode"] == "linked_file"
    assert session.created_items[0]["title"] == "clinical-ai.pdf"
    assert session.created_items[0]["contentType"] == "application/pdf"
    assert session.created_items[0]["path"] == str(pdf_path.resolve())
