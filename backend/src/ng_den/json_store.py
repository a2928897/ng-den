"""Small OneDrive JSON helpers with eTag-conditional writes."""

from __future__ import annotations

import json
import time
from typing import Any

from ng_den.onedrive import DriveItem, OneDriveAdapter, OneDriveError
from ng_den.request_timing import elapsed_ms, record_load_json


async def load_json(adapter: OneDriveAdapter, path: str, default: Any) -> tuple[Any, str | None]:
    started = time.perf_counter()
    try:
        try:
            item = await adapter.get_item_by_path(path)
        except OneDriveError as exc:
            if exc.status_code == 404:
                return default, None
            raise
        raw = await adapter.download_bytes(path)
        try:
            return json.loads(raw.decode("utf-8")), item.e_tag
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise OneDriveError(500, f"JSON file is not readable: {path}") from exc
    finally:
        record_load_json(elapsed_ms(started))


async def save_json(
    adapter: OneDriveAdapter,
    path: str,
    payload: Any,
    if_match: str | None = None,
) -> DriveItem:
    parent = path.rsplit("/", 1)[0]
    if parent:
        await adapter.ensure_folder_path(parent)
    body = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    return await adapter.upload_text(path, body, if_match=if_match)
