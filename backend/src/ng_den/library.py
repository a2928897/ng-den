"""Catalog, article, image, and protected media reads for family members."""

from __future__ import annotations

import asyncio
import copy
import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from ng_den.catalog_ids import (
    load_catalog_ids,
    record_catalog_file_ids,
    stored_catalog_etag,
    stored_catalog_item_id,
)
from ng_den.json_store import load_json_record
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
    def __init__(self, adapter: OneDriveAdapter, root: str, *, cache_ttl: float = 60.0) -> None:
        self.adapter = adapter
        self.root = root.rstrip("/") or "/ng-den"
        self.cache_ttl = cache_ttl
        self._catalog_cache: dict[str, tuple[Any, str | None, float]] = {}
        self._catalog_item_ids: dict[str, str] = {}
        self._catalog_item_etags: dict[str, str] = {}
        self._resolved_item_ids: dict[str, str] = {}
        self._catalog_ids_index: dict[str, Any] | None = None
        self._catalog_ids_loaded_at = 0.0
        self._catalog_ids_lock = asyncio.Lock()
        self._catalog_json_inflight: dict[str, asyncio.Task[tuple[Any, str | None]]] = {}

    async def manifest(self, user_id: str, partition: Literal["family", "private"]) -> tuple[dict[str, Any], str | None]:
        return await self._read_manifest(user_id, partition, reuse=False)

    async def catalog_file(
        self,
        user_id: str,
        partition: Literal["family", "private"],
        filename: str,
        *,
        since_version: int | None = None,
    ) -> tuple[dict[str, Any] | None, str | None, bool]:
        return await self._read_catalog_file(
            user_id, partition, filename, since_version=since_version, reuse=False
        )

    async def locate(self, content_id: str, user_id: str) -> dict[str, Any] | None:
        started = time.perf_counter()
        try:
            for partition in ("family", "private"):
                manifest, _ = await self._read_manifest(user_id, partition, reuse=True)  # type: ignore[arg-type]
                for entry in manifest.get("partitions") or []:
                    filename = entry.get("file")
                    if not isinstance(filename, str):
                        continue
                    try:
                        catalog, _, _ = await self._read_catalog_file(
                            user_id, partition, filename, reuse=True  # type: ignore[arg-type]
                        )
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

    async def _read_manifest(
        self, user_id: str, partition: Literal["family", "private"], *, reuse: bool
    ) -> tuple[dict[str, Any], str | None]:
        path = f"{self._catalog_root(user_id, partition)}/manifest.json"
        cached = self._cached_catalog(path) if reuse else None
        if cached is not None:
            data, etag = cached
            if not isinstance(data, dict):
                data = _empty_manifest()
            return data, etag
        data, etag = await self._load_catalog_json(path, _empty_manifest())
        record_catalog_files(1)
        if not isinstance(data, dict):
            data = _empty_manifest()
        self._remember_catalog(path, data, etag)
        return copy.deepcopy(data), etag

    async def _read_catalog_file(
        self,
        user_id: str,
        partition: Literal["family", "private"],
        filename: str,
        *,
        since_version: int | None = None,
        reuse: bool,
    ) -> tuple[dict[str, Any] | None, str | None, bool]:
        if not _safe_catalog_filename(filename):
            raise LibraryError(400, "invalid catalog file")
        path = f"{self._catalog_root(user_id, partition)}/{filename}"
        cached = self._cached_catalog(path) if reuse else None
        if cached is not None:
            data, etag = cached
        else:
            data, etag = await self._load_catalog_json(path, None)
            record_catalog_files(1)
        if data is None:
            raise LibraryError(404, "catalog not found")
        if not isinstance(data, dict):
            raise LibraryError(500, "catalog is not readable")
        if cached is None:
            self._remember_catalog(path, data, etag)
            data = copy.deepcopy(data)
        revision = int(data.get("revision") or 0)
        unchanged = since_version is not None and since_version == revision
        return data, etag, unchanged

    def _cached_catalog(self, path: str) -> tuple[Any, str | None] | None:
        if self.cache_ttl <= 0:
            return None
        entry = self._catalog_cache.get(path)
        if entry is None:
            return None
        data, etag, loaded_at = entry
        if time.monotonic() - loaded_at > self.cache_ttl:
            return None
        return copy.deepcopy(data), etag

    def _remember_catalog(self, path: str, data: Any, etag: str | None) -> None:
        if self.cache_ttl <= 0:
            return
        self._catalog_cache[path] = (copy.deepcopy(data), etag, time.monotonic())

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
        path = f"{folder}/meta.json"
        try:
            meta_raw = await self._download_text(path, _stored_item_id(_storage_meta(item)))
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
        chosen = 1
        if image_count > 1 or item.get("groupSlug"):
            chosen = 1 if order is None else order
            if chosen < 1 or chosen > max(image_count, 1):
                raise LibraryError(400, "invalid image order")
            folder = f"{folder}/{chosen:02d}"
        elif order not in (None, 1):
            raise LibraryError(400, "invalid image order")
        stored = _variant_storage(item, variant, chosen)
        if variant == "original":
            data, content_type, etag = await self._read_original(folder, stored)
        else:
            path = f"{folder}/{variant}.webp"
            data, etag = await self._read_bytes(path, stored)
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

    async def _load_catalog_json(self, path: str, default: Any) -> tuple[Any, str | None]:
        inflight = self._catalog_json_inflight.get(path)
        if inflight is not None:
            return await asyncio.shield(inflight)
        task = asyncio.create_task(self._read_catalog_json(path, default))
        self._catalog_json_inflight[path] = task
        try:
            return await asyncio.shield(task)
        finally:
            if task.done() and self._catalog_json_inflight.get(path) is task:
                self._catalog_json_inflight.pop(path, None)

    async def _read_catalog_json(self, path: str, default: Any) -> tuple[Any, str | None]:
        stored_id, stored_etag = await self._catalog_id_for(path)
        data, etag, item_id = await load_json_record(
            self.adapter, path, default, item_id=stored_id, etag=stored_etag
        )
        if item_id:
            self._catalog_item_ids[path] = item_id
            if etag:
                self._catalog_item_etags[path] = etag
            if item_id != stored_id:
                await self._persist_catalog_id(path, item_id, etag)
        elif data is None:
            self._catalog_item_ids.pop(path, None)
            self._catalog_item_etags.pop(path, None)
        return data, etag

    async def _catalog_id_for(self, path: str) -> tuple[str | None, str | None]:
        remembered = self._catalog_item_ids.get(path)
        if remembered:
            return remembered, self._catalog_item_etags.get(path)
        try:
            index = await self._catalog_ids()
        except OneDriveError:
            return None, None
        item_id = stored_catalog_item_id(index, path)
        etag = stored_catalog_etag(index, path)
        if item_id:
            self._catalog_item_ids[path] = item_id
            if etag:
                self._catalog_item_etags[path] = etag
        return item_id, etag

    async def _catalog_ids(self) -> dict[str, Any]:
        cached = self._cached_catalog_ids()
        if cached is not None:
            return cached
        async with self._catalog_ids_lock:
            cached = self._cached_catalog_ids()
            if cached is not None:
                return cached
            index, _etag = await load_catalog_ids(self.adapter, self.root)
            self._remember_catalog_ids(index)
            return index

    def _cached_catalog_ids(self) -> dict[str, Any] | None:
        if self.cache_ttl <= 0 or self._catalog_ids_index is None:
            return None
        if time.monotonic() - self._catalog_ids_loaded_at > self.cache_ttl:
            return None
        return self._catalog_ids_index

    def _remember_catalog_ids(self, index: dict[str, Any]) -> None:
        if self.cache_ttl <= 0:
            return
        self._catalog_ids_index = index
        self._catalog_ids_loaded_at = time.monotonic()

    async def _persist_catalog_id(self, path: str, item_id: str, etag: str | None) -> None:
        # Catalog JSON writes from a reader GET are not safe: archive owns
        # those files with If-Match and /System/archive.lock. The System
        # index is a separate file and uses the same If-Match retry as
        # other Backend JSON writes.
        try:
            await record_catalog_file_ids(self.adapter, self.root, {path: (item_id, etag)})
        except OneDriveError:
            return
        self._catalog_ids_index = None
        self._catalog_ids_loaded_at = 0.0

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

    async def _read_original(
        self, folder: str, stored: dict[str, Any] | None
    ) -> tuple[bytes, str, str | None]:
        item_id = _stored_item_id(stored)
        stored_etag = _stored_etag(stored)
        if item_id:
            try:
                data, etag = await self._read_bytes_by_id(item_id, stored_etag)
                return data, _original_content_type(data), etag
            except LibraryError as exc:
                if exc.status_code != 404:
                    raise
        for ext, content_type in ORIGINAL_TYPES.items():
            path = f"{folder}/original.{ext}"
            try:
                data, etag = await self._read_bytes(path, None)
                return data, content_type, etag
            except LibraryError as exc:
                if exc.status_code != 404:
                    raise
        raise LibraryError(404, "media not found")

    async def _read_bytes(
        self, path: str, stored: dict[str, Any] | None
    ) -> tuple[bytes, str | None]:
        item_id = _stored_item_id(stored) or self._resolved_item_ids.get(path)
        stored_etag = _stored_etag(stored)
        if item_id:
            try:
                return await self._read_bytes_by_id(item_id, stored_etag)
            except LibraryError as exc:
                if exc.status_code != 404:
                    raise
                self._resolved_item_ids.pop(path, None)
        try:
            item = await self.adapter.get_item_by_path(path)
            data = await self.adapter.download_bytes(path)
        except OneDriveError as exc:
            if exc.status_code == 404:
                raise LibraryError(404, "media not found") from exc
            raise
        if item.id:
            self._resolved_item_ids[path] = item.id
        return data, item.e_tag

    async def _read_bytes_by_id(
        self, item_id: str, stored_etag: str | None
    ) -> tuple[bytes, str | None]:
        try:
            data = await self.adapter.download_bytes_by_id(item_id)
            if stored_etag:
                return data, stored_etag
            item = await self.adapter.get_item_by_id(item_id)
        except OneDriveError as exc:
            if exc.status_code == 404:
                raise LibraryError(404, "media not found") from exc
            raise
        return data, item.e_tag

    async def _download_text(self, path: str, item_id: str | None) -> str:
        resolved = item_id or self._resolved_item_ids.get(path)
        if resolved:
            try:
                return await self.adapter.download_text_by_id(resolved)
            except OneDriveError as exc:
                if exc.status_code != 404:
                    raise
                self._resolved_item_ids.pop(path, None)
        try:
            item = await self.adapter.get_item_by_path(path)
            raw = await self.adapter.download_text(path)
        except OneDriveError:
            raise
        if item.id:
            self._resolved_item_ids[path] = item.id
        return raw


def _empty_manifest() -> dict[str, Any]:
    return {"schemaVersion": 1, "catalogVersion": 0, "latestYear": None, "partitions": []}


def _safe_catalog_filename(filename: str) -> bool:
    if "/" in filename or "\\" in filename or filename in {"", ".", ".."}:
        return False
    if filename == "manifest.json":
        return False
    if filename == "tag-stats.json":
        return True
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


def _storage(item: dict[str, Any]) -> dict[str, Any]:
    storage = item.get("storage")
    return storage if isinstance(storage, dict) else {}


def _storage_meta(item: dict[str, Any]) -> dict[str, Any] | None:
    meta = _storage(item).get("meta")
    return meta if isinstance(meta, dict) else None


def _variant_storage(item: dict[str, Any], variant: str, order: int) -> dict[str, Any] | None:
    storage = _storage(item)
    images = storage.get("images")
    if isinstance(images, list) and images:
        for entry in images:
            if isinstance(entry, dict) and int(entry.get("order") or 0) == order:
                variants = entry.get("variants")
                if isinstance(variants, dict):
                    stored = variants.get(variant)
                    if isinstance(stored, dict):
                        return stored
        return None
    variants = storage.get("variants")
    if isinstance(variants, dict):
        stored = variants.get(variant)
        if isinstance(stored, dict):
            return stored
    return None


def _stored_item_id(stored: dict[str, Any] | None) -> str | None:
    if not stored:
        return None
    value = stored.get("itemId")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _stored_etag(stored: dict[str, Any] | None) -> str | None:
    if not stored:
        return None
    value = stored.get("eTag")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _original_content_type(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    return "application/octet-stream"
