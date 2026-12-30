"""Small OneDrive JSON helpers with eTag-conditional writes."""

from __future__ import annotations

import json
import time
from typing import Any

from ng_den.onedrive import DriveItem, OneDriveAdapter, OneDriveError
from ng_den.request_timing import elapsed_ms, record_load_json


async def load_json(adapter: OneDriveAdapter, path: str, default: Any) -> tuple[Any, str | None]:
    data, etag, _item_id = await load_json_record(adapter, path, default)
    return data, etag


async def read_json(adapter: OneDriveAdapter, path: str, default: Any) -> Any:
    """Load JSON in one download, for callers that will not write it back.

    Skips the metadata lookup, so there is no eTag. Use ``load_json`` or
    ``load_json_record`` before a conditional write.
    """
    started = time.perf_counter()
    try:
        try:
            raw = await adapter.download_bytes(path)
        except OneDriveError as exc:
            if exc.status_code == 404:
                return default
            raise
        return _parse_loaded_json(raw, path)
    finally:
        record_load_json(elapsed_ms(started))


async def load_json_record(
    adapter: OneDriveAdapter,
    path: str,
    default: Any,
    *,
    item_id: str | None = None,
    etag: str | None = None,
) -> tuple[Any, str | None, str | None]:
    """Load JSON, preferring a stored Drive item id when one is available.

    A stored id downloads content by ``/items/{id}/content`` with no path
    lookup and no extra metadata request. A missing id, or Graph 404 for
    that id, falls back to the path.
    """
    started = time.perf_counter()
    try:
        stored_id = item_id.strip() if isinstance(item_id, str) else ""
        stored_etag = etag.strip() if isinstance(etag, str) and etag.strip() else None
        if stored_id:
            try:
                raw = await adapter.download_bytes_by_id(stored_id)
                return _parse_loaded_json(raw, path), stored_etag, stored_id
            except OneDriveError as exc:
                if exc.status_code != 404:
                    raise
        try:
            item = await adapter.get_item_by_path(path)
        except OneDriveError as exc:
            if exc.status_code == 404:
                return default, None, None
            raise
        raw = await adapter.download_bytes(path)
        return _parse_loaded_json(raw, path), item.e_tag, item.id
    finally:
        record_load_json(elapsed_ms(started))


def _parse_loaded_json(raw: bytes, path: str) -> Any:
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise OneDriveError(500, f"JSON file is not readable: {path}") from exc


async def save_json(
    adapter: OneDriveAdapter,
    path: str,
    payload: Any,
    if_match: str | None = None,
    *,
    ensure_parent: bool = True,
) -> DriveItem:
    parent = path.rsplit("/", 1)[0]
    if parent and ensure_parent:
        await adapter.ensure_folder_path(parent)
    body = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    try:
        return await adapter.upload_text(path, body, if_match=if_match)
    except OneDriveError as exc:
        if ensure_parent or not parent or exc.status_code != 404:
            raise
        await adapter.ensure_folder_path(parent)
        return await adapter.upload_text(path, body, if_match=if_match)
