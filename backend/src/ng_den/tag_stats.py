"""Persisted tag usage counts for each Catalog visibility partition.

Counts stay inside family or one member's private Catalog, so a reader never
learns tags from someone else's private content. Archive rebuilds the file
from the yearly Catalog after each write. A recount command can rebuild every
partition from the current Catalog.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ng_den.catalog_ids import record_catalog_file_ids
from ng_den.json_store import load_json, save_json
from ng_den.onedrive import OneDriveAdapter, OneDriveError

TAG_STATS_FILENAME = "tag-stats.json"


def empty_tag_stats() -> dict[str, Any]:
    return {"schemaVersion": 1, "revision": 0, "updatedAt": None, "tags": {}}


def tag_stats_path(catalog_root: str) -> str:
    return f"{catalog_root.rstrip('/')}/{TAG_STATS_FILENAME}"


def count_catalog_tags(
    article_items: list[dict[str, Any]],
    image_items: list[dict[str, Any]],
) -> dict[str, dict[str, int]]:
    tags: dict[str, dict[str, int]] = {}
    _add_items(tags, article_items, "articles")
    _add_items(tags, image_items, "images")
    return tags


def build_tag_stats(
    article_items: list[dict[str, Any]],
    image_items: list[dict[str, Any]],
    *,
    revision: int,
) -> dict[str, Any]:
    return {
        "schemaVersion": 1,
        "revision": revision,
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "tags": count_catalog_tags(article_items, image_items),
    }


async def rebuild_partition_tag_stats(
    adapter: OneDriveAdapter,
    root: str,
    catalog_root: str,
) -> dict[str, Any]:
    article_items, image_items = await _load_partition_items(adapter, catalog_root)
    path = tag_stats_path(catalog_root)
    existing, etag = await load_json(adapter, path, empty_tag_stats())
    revision = 1
    if isinstance(existing, dict):
        revision = int(existing.get("revision") or 0) + 1
    payload = build_tag_stats(article_items, image_items, revision=revision)
    item = await save_json(adapter, path, payload, if_match=etag)
    await record_catalog_file_ids(adapter, root, {path: item})
    return payload


async def rebuild_all_tag_stats(adapter: OneDriveAdapter, root: str) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for catalog_root in await catalog_roots(adapter, root):
        payload = await rebuild_partition_tag_stats(adapter, root, catalog_root)
        results.append(
            {
                "catalogRoot": catalog_root,
                "revision": payload["revision"],
                "tagCount": len(payload["tags"]),
            }
        )
    return results


async def catalog_roots(adapter: OneDriveAdapter, root: str) -> list[str]:
    roots = [f"{root.rstrip('/')}/Catalog/family"]
    private = f"{root.rstrip('/')}/Catalog/private"
    try:
        children = await adapter.list_children(private)
    except OneDriveError as exc:
        if exc.status_code == 404:
            return roots
        raise
    for child in children:
        if child.is_folder:
            roots.append(f"{private}/{child.name}")
    return roots


async def _load_partition_items(
    adapter: OneDriveAdapter, catalog_root: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    try:
        children = await adapter.list_children(catalog_root)
    except OneDriveError as exc:
        if exc.status_code == 404:
            return [], []
        raise
    articles: list[dict[str, Any]] = []
    images: list[dict[str, Any]] = []
    for child in children:
        if child.is_folder or not child.name.endswith(".json"):
            continue
        if child.name.startswith("articles-"):
            articles.extend(await _catalog_items(adapter, f"{catalog_root}/{child.name}"))
        elif child.name.startswith("images-"):
            images.extend(await _catalog_items(adapter, f"{catalog_root}/{child.name}"))
    return articles, images


async def _catalog_items(adapter: OneDriveAdapter, path: str) -> list[dict[str, Any]]:
    data, _ = await load_json(adapter, path, {"items": []})
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return [item for item in data["items"] if isinstance(item, dict)]
    return []


def _add_items(tags: dict[str, dict[str, int]], items: list[dict[str, Any]], key: str) -> None:
    for item in items:
        seen: set[str] = set()
        raw_tags = item.get("tags")
        if not isinstance(raw_tags, list):
            continue
        for raw in raw_tags:
            if not isinstance(raw, str):
                continue
            tag = raw.strip()
            if not tag or tag in seen:
                continue
            seen.add(tag)
            row = tags.setdefault(tag, {"articles": 0, "images": 0, "total": 0})
            row[key] += 1
            row["total"] += 1
