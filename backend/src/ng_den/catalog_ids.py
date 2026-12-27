"""Persisted OneDrive item ids for Catalog manifest and catalog files.

Catalog JSON itself does not store those file ids. The reader loads this
System index before downloading Catalog files, so the first read can use
an item id. Writes use If-Match and retry, and they do not change Catalog.
"""

from __future__ import annotations

from typing import Any

from ng_den.json_store import load_json, save_json
from ng_den.onedrive import ConflictError, DriveItem, OneDriveAdapter

CATALOG_IDS_SUFFIX = "/System/catalog-ids.json"


def catalog_ids_path(root: str) -> str:
    return f"{root.rstrip('/')}{CATALOG_IDS_SUFFIX}"


def empty_catalog_ids() -> dict[str, Any]:
    return {"schemaVersion": 1, "revision": 0, "files": {}}


def stored_catalog_item_id(index: dict[str, Any], path: str) -> str | None:
    row = _catalog_file_row(index, path)
    if row is None:
        return None
    value = row.get("itemId")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def stored_catalog_etag(index: dict[str, Any], path: str) -> str | None:
    row = _catalog_file_row(index, path)
    if row is None:
        return None
    value = row.get("eTag")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _catalog_file_row(index: dict[str, Any], path: str) -> dict[str, Any] | None:
    files = index.get("files")
    if not isinstance(files, dict):
        return None
    row = files.get(path)
    return row if isinstance(row, dict) else None


async def load_catalog_ids(
    adapter: OneDriveAdapter, root: str
) -> tuple[dict[str, Any], str | None]:
    data, etag = await load_json(adapter, catalog_ids_path(root), empty_catalog_ids())
    if not isinstance(data, dict):
        data = empty_catalog_ids()
    files = data.get("files")
    if not isinstance(files, dict):
        data = dict(data)
        data["files"] = {}
    return data, etag


async def record_catalog_file_ids(
    adapter: OneDriveAdapter,
    root: str,
    updates: dict[str, DriveItem | tuple[str, str | None]],
) -> None:
    """Merge Catalog file ids into the System index.

    ``updates`` maps a Catalog path to a DriveItem or ``(item_id, e_tag)``.
    """
    normalized: dict[str, tuple[str, str | None]] = {}
    for path, value in updates.items():
        if isinstance(value, DriveItem):
            if value.id:
                normalized[path] = (value.id, value.e_tag)
        elif isinstance(value, tuple) and value[0]:
            normalized[path] = (str(value[0]), value[1] if len(value) > 1 else None)
    if not normalized:
        return

    last: ConflictError | None = None
    for _ in range(6):
        data, etag = await load_catalog_ids(adapter, root)
        files = dict(data.get("files") or {})
        changed = False
        for path, (item_id, e_tag) in normalized.items():
            current = files.get(path) if isinstance(files.get(path), dict) else {}
            if current.get("itemId") != item_id or current.get("eTag") != e_tag:
                files[path] = {"itemId": item_id, "eTag": e_tag}
                changed = True
        if not changed:
            return
        payload = {
            "schemaVersion": 1,
            "revision": int(data.get("revision") or 0) + 1,
            "files": files,
        }
        try:
            await save_json(adapter, catalog_ids_path(root), payload, if_match=etag)
            return
        except ConflictError as exc:
            last = exc
    if last is not None:
        raise last
