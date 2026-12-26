"""Catalog, article, image, and protected media reads for family members."""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from ng_den.json_store import load_json
from ng_den.onedrive import OneDriveAdapter, OneDriveError
from ng_den.request_timing import elapsed_ms, record_catalog_files, record_locate

TAIPEI_TZ = timezone(timedelta(hours=8))
VARIANT_TYPES = {
    "thumb": "image/webp",
    "display": "image/webp",
    "original": None,
}
ORIGINAL_TYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}


class LibraryError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class LibraryService:
    def __init__(self, adapter: OneDriveAdapter, root: str) -> None:
        self.adapter = adapter
        self.root = root.rstrip("/") or "/ng-den"

    async def manifest(self, user_id: str, partition: Literal["family", "private"]) -> tuple[dict[str, Any], str | None]:
        path = f"{self._catalog_root(user_id, partition)}/manifest.json"
        data, etag = await load_json(self.adapter, path, _empty_manifest())
        record_catalog_files(1)
        if not isinstance(data, dict):
            data = _empty_manifest()
        return data, etag

    async def catalog_file(
        self,
        user_id: str,
        partition: Literal["family", "private"],
        filename: str,
        *,
        since_version: int | None = None,
    ) -> tuple[dict[str, Any] | None, str | None, bool]:
        if not _safe_catalog_filename(filename):
            raise LibraryError(400, "invalid catalog file")
        path = f"{self._catalog_root(user_id, partition)}/{filename}"
        data, etag = await load_json(self.adapter, path, None)
        record_catalog_files(1)
        if data is None:
            raise LibraryError(404, "catalog not found")
        if not isinstance(data, dict):
            raise LibraryError(500, "catalog is not readable")
        revision = int(data.get("revision") or 0)
        unchanged = since_version is not None and since_version == revision
        return data, etag, unchanged

    async def locate(self, content_id: str, user_id: str) -> dict[str, Any] | None:
        started = time.perf_counter()
        try:
            for partition in ("family", "private"):
                manifest, _ = await self.manifest(user_id, partition)  # type: ignore[arg-type]
                for entry in manifest.get("partitions") or []:
                    filename = entry.get("file")
                    if not isinstance(filename, str):
                        continue
                    try:
                        catalog, _, _ = await self.catalog_file(user_id, partition, filename)  # type: ignore[arg-type]
                    except LibraryError as exc:
                        if exc.status_code == 404:
                            continue
                        raise
                    for item in catalog.get("items") or []:
                        if isinstance(item, dict) and item.get("id") == content_id:
                            if self._visible(item, user_id):
                                return item
            return None
        finally:
            record_locate(elapsed_ms(started))

    async def article(self, content_id: str, user_id: str) -> dict[str, Any]:
        item = await self._require_item(content_id, user_id, "article")
        folder = self._article_folder(item)
        try:
            markdown = await self.adapter.download_text(f"{folder}/{content_id}.md")
            meta_raw = await self.adapter.download_text(f"{folder}/{content_id}.meta.json")
        except OneDriveError as exc:
            if exc.status_code == 404:
                raise LibraryError(404, "article not found") from exc
            raise
        return {"catalog": item, "meta": _parse_json(meta_raw), "markdown": markdown}

    async def image(self, content_id: str, user_id: str) -> dict[str, Any]:
        item = await self._require_item(content_id, user_id, "image")
        folder = self._image_folder(item)
        try:
            meta_raw = await self.adapter.download_text(f"{folder}/meta.json")
        except OneDriveError as exc:
            if exc.status_code == 404:
                raise LibraryError(404, "image not found") from exc
            raise
        return {"catalog": item, "meta": _parse_json(meta_raw)}

    async def media(
        self,
        content_id: str,
        variant: str,
        user_id: str,
        *,
        order: int | None = None,
    ) -> tuple[bytes, str, str | None]:
        if variant not in VARIANT_TYPES:
            raise LibraryError(400, "variant must be thumb, display, or original")
        item = await self._require_item(content_id, user_id, "image")
        folder = self._image_folder(item)
        image_count = int(item.get("imageCount") or 1)
        if image_count > 1 or item.get("groupSlug"):
            chosen = 1 if order is None else order
            if chosen < 1 or chosen > max(image_count, 1):
                raise LibraryError(400, "invalid image order")
            folder = f"{folder}/{chosen:02d}"
        elif order not in (None, 1):
            raise LibraryError(400, "invalid image order")
        if variant == "original":
            data, content_type, etag = await self._read_original(folder)
        else:
            path = f"{folder}/{variant}.webp"
            data, etag = await self._read_bytes(path)
            content_type = "image/webp"
        return data, content_type, etag

    def _visible(self, item: dict[str, Any], user_id: str) -> bool:
        visibility = item.get("visibility") or "private"
        if visibility == "family":
            return True
        return item.get("ownerMemberId") == user_id

    async def _require_item(self, content_id: str, user_id: str, kind: str) -> dict[str, Any]:
        item = await self.locate(content_id, user_id)
        if item is None or item.get("type") != kind:
            raise LibraryError(404, f"{kind} not found")
        return item

    def _catalog_root(self, user_id: str, partition: Literal["family", "private"]) -> str:
        if partition == "family":
            return f"{self.root}/Catalog/family"
        return f"{self.root}/Catalog/private/{user_id}"

    def _article_folder(self, item: dict[str, Any]) -> str:
        created = _created_at(item)
        year = f"{created.year:04d}"
        month = f"{created.month:02d}"
        if item.get("visibility") == "family":
            return f"{self.root}/Content/Family/Articles/{year}/{month}"
        owner = item.get("ownerMemberId")
        return f"{self.root}/Content/Private/{owner}/Articles/{year}/{month}"

    def _image_folder(self, item: dict[str, Any]) -> str:
        created = _created_at(item)
        year = f"{created.year:04d}"
        month = f"{created.month:02d}"
        content_id = item["id"]
        if item.get("visibility") == "family":
            return f"{self.root}/Content/Family/Images/{year}/{month}/{content_id}"
        owner = item.get("ownerMemberId")
        return f"{self.root}/Content/Private/{owner}/Images/{year}/{month}/{content_id}"

    async def _read_original(self, folder: str) -> tuple[bytes, str, str | None]:
        for ext, content_type in ORIGINAL_TYPES.items():
            path = f"{folder}/original.{ext}"
            try:
                data, etag = await self._read_bytes(path)
                return data, content_type, etag
            except LibraryError as exc:
                if exc.status_code != 404:
                    raise
        raise LibraryError(404, "media not found")

    async def _read_bytes(self, path: str) -> tuple[bytes, str | None]:
        try:
            item = await self.adapter.get_item_by_path(path)
            data = await self.adapter.download_bytes(path)
        except OneDriveError as exc:
            if exc.status_code == 404:
                raise LibraryError(404, "media not found") from exc
            raise
        return data, item.e_tag


def _empty_manifest() -> dict[str, Any]:
    return {"schemaVersion": 1, "catalogVersion": 0, "latestYear": None, "partitions": []}


def _safe_catalog_filename(filename: str) -> bool:
    if "/" in filename or "\\" in filename or filename in {"", ".", ".."}:
        return False
    if filename == "manifest.json":
        return False
    return filename.startswith(("articles-", "images-")) and filename.endswith(".json")


def _created_at(item: dict[str, Any]) -> datetime:
    value = item.get("createdAt")
    if not isinstance(value, str):
        raise LibraryError(500, "catalog item is missing createdAt")
    created = datetime.fromisoformat(value)
    if created.tzinfo is None:
        created = created.replace(tzinfo=TAIPEI_TZ)
    return created.astimezone(TAIPEI_TZ)


def _parse_json(raw: str) -> dict[str, Any]:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LibraryError(500, "metadata is not readable") from exc
    if not isinstance(data, dict):
        raise LibraryError(500, "metadata is not readable")
    return data
