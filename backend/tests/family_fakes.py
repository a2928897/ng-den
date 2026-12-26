"""Path-addressed Graph fake for family reader tests, including If-Match."""

from __future__ import annotations

import json
from urllib.parse import unquote

import httpx

ROOT = "/ng-den"


class FakeFamilyGraph:
    def __init__(self) -> None:
        self.seen: list[httpx.Request] = []
        self.files: dict[str, bytes] = {}
        self.folders: set[str] = set()
        self._ids: dict[str, str] = {}
        self._etags: dict[str, int] = {}
        self._seq = 0
        self.conflict_once: set[str] = set()
        for folder in (
            ROOT,
            f"{ROOT}/Inbox",
            f"{ROOT}/Content",
            f"{ROOT}/Catalog",
            f"{ROOT}/System",
            f"{ROOT}/UserData",
            f"{ROOT}/UserData/Interactions",
        ):
            self.folders.add(folder)

    def put(self, path: str, data: bytes | str) -> None:
        path = _norm(path)
        self._ensure_parents(path)
        self.files[path] = data.encode("utf-8") if isinstance(data, str) else data
        self._bump(path)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        url = unquote(str(request.url))
        method = request.method

        if request.url.host == "login.microsoftonline.com":
            return httpx.Response(
                200,
                json={
                    "access_token": "fake-access-token",
                    "refresh_token": "fake-refresh-token",
                    "expires_in": 3600,
                },
            )
        if url.endswith("/v1.0/me/drive"):
            return httpx.Response(200, json={"id": "drive-1", "name": "OneDrive", "quota": {}})

        item_ref = _item_from_url(url)
        if item_ref is not None:
            item_id, wants_content = item_ref
            path = self.path_for_id(item_id)
            if path is None:
                return httpx.Response(404, json={"error": {"code": "itemNotFound"}})
            if wants_content:
                if path not in self.files:
                    return httpx.Response(404, json={"error": {"code": "itemNotFound"}})
                return httpx.Response(200, content=self.files[path], headers={"ETag": self._etag(path)})
            if path in self.files:
                return httpx.Response(200, json=self._item(path, folder=False))
            if path in self.folders:
                return httpx.Response(200, json=self._item(path, folder=True))
            return httpx.Response(404, json={"error": {"code": "itemNotFound"}})

        path = _path_from_url(url)
        if path is None:
            return httpx.Response(404, json={"error": {"code": "itemNotFound"}})

        if url.rstrip("/").endswith(":/children") or ":/children" in url:
            if method == "POST":
                name = json.loads(request.content.decode("utf-8"))["name"]
                child = _norm(f"{path}/{name}")
                if child in self.folders or child in self.files:
                    return httpx.Response(409, json={"error": {"code": "nameAlreadyExists"}})
                if path not in self.folders and path != "/":
                    return httpx.Response(404, json={"error": {"code": "itemNotFound"}})
                self.folders.add(child)
                return httpx.Response(201, json=self._item(child, folder=True))
            if path not in self.folders:
                return httpx.Response(404, json={"error": {"code": "itemNotFound"}})
            return httpx.Response(200, json={"value": self._children(path)})

        if ":/content" in url:
            if method == "PUT":
                if "conflictBehavior=fail" in url and path in self.files:
                    return httpx.Response(409, json={"error": {"code": "nameAlreadyExists"}})
                parent = path.rsplit("/", 1)[0] or "/"
                if parent not in self.folders:
                    return httpx.Response(404, json={"error": {"code": "itemNotFound"}})
                if path in self.conflict_once:
                    self.conflict_once.remove(path)
                    return httpx.Response(412, json={"error": {"code": "preconditionFailed"}})
                if_match = request.headers.get("if-match")
                if if_match and path in self.files and if_match != self._etag(path):
                    return httpx.Response(412, json={"error": {"code": "preconditionFailed"}})
                self.files[path] = request.content
                self._bump(path)
                return httpx.Response(200, json=self._item(path, folder=False))
            if path not in self.files:
                return httpx.Response(404, json={"error": {"code": "itemNotFound"}})
            return httpx.Response(200, content=self.files[path], headers={"ETag": self._etag(path)})

        if method == "DELETE":
            if path in self.files:
                del self.files[path]
                return httpx.Response(204)
            if path in self.folders:
                self.folders.remove(path)
                return httpx.Response(204)
            return httpx.Response(404, json={"error": {"code": "itemNotFound"}})

        if path in self.files:
            return httpx.Response(200, json=self._item(path, folder=False))
        if path in self.folders:
            return httpx.Response(200, json=self._item(path, folder=True))
        return httpx.Response(404, json={"error": {"code": "itemNotFound"}})

    def _children(self, folder: str) -> list[dict]:
        prefix = folder.rstrip("/") + "/"
        names: dict[str, bool] = {}
        for path in self.folders:
            if path.startswith(prefix) and "/" not in path[len(prefix) :]:
                names[path[len(prefix) :]] = True
        for path in self.files:
            if path.startswith(prefix) and "/" not in path[len(prefix) :]:
                names[path[len(prefix) :]] = False
        return [self._item(f"{folder}/{name}", folder=is_folder) for name, is_folder in sorted(names.items())]

    def _item(self, path: str, *, folder: bool) -> dict:
        item_id = self._ids.setdefault(path, self._next_id())
        payload = {
            "id": item_id,
            "name": path.rsplit("/", 1)[-1],
            "eTag": self._etag(path),
            "size": 0 if folder else len(self.files.get(path, b"")),
            "lastModifiedDateTime": "2026-12-01T00:00:00Z",
        }
        if folder:
            payload["folder"] = {}
        return payload

    def _etag(self, path: str) -> str:
        return f'"etag-{self._ids.get(path, "x")}-{self._etags.get(path, 1)}"'

    def _bump(self, path: str) -> None:
        self._ids.setdefault(path, self._next_id())
        self._etags[path] = self._etags.get(path, 0) + 1

    def path_for_id(self, item_id: str) -> str | None:
        for path, stored in self._ids.items():
            if stored == item_id:
                return path
        return None

    def item_id_for(self, path: str) -> str | None:
        return self._ids.get(_norm(path))

    def _next_id(self) -> str:
        self._seq += 1
        return f"item-{self._seq}"

    def _ensure_parents(self, path: str) -> None:
        parts = [part for part in path.strip("/").split("/") if part]
        current = ""
        for part in parts[:-1]:
            current = f"{current}/{part}"
            self.folders.add(current)


def _norm(path: str) -> str:
    if not path.startswith("/"):
        path = "/" + path
    return path.rstrip("/") or "/"


def _path_from_url(url: str) -> str | None:
    marker = "/me/drive/root:"
    if marker not in url:
        return None
    rest = url.split(marker, 1)[1]
    rest = rest.split(":/", 1)[0].rstrip(":")
    return _norm(rest)


def _item_from_url(url: str) -> tuple[str, bool] | None:
    marker = "/me/drive/items/"
    if marker not in url:
        return None
    rest = url.split(marker, 1)[1]
    rest = rest.split("?", 1)[0]
    if rest.endswith("/content"):
        item_id = rest[: -len("/content")].rstrip("/")
        return (item_id, True) if item_id else None
    item_id = rest.rstrip("/")
    if not item_id or "/" in item_id:
        return None
    return item_id, False
