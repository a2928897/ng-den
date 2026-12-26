"""Image detail and media reuse catalog JSON already read on this instance."""

from __future__ import annotations

import json
import time
from urllib.parse import unquote

from family_fakes import ROOT, FakeFamilyGraph
from test_family_reader import OWNER_ID, _archive, _auth, _client, _login, _put_image, _seed_users
from test_request_timing import REQUIRED_FIELDS, _assert_safe, _timing_lines

from ng_den.config import Settings


def _catalog_graph_calls(graph: FakeFamilyGraph) -> int:
    catalog_ids = {
        graph.item_id_for(path)
        for path in graph.files
        if "/Catalog/" in path or path.endswith("/System/catalog-ids.json")
    }
    count = 0
    for request in graph.seen:
        url = unquote(str(request.url))
        if "/Catalog/" in url or "catalog-ids.json" in url:
            count += 1
            continue
        if any(f"/me/drive/items/{item_id}" in url for item_id in catalog_ids):
            count += 1
    return count


def _images_path() -> str:
    return f"{ROOT}/Catalog/family/images-2026.json"


async def _seed_family_image(settings, token_store) -> tuple[FakeFamilyGraph, str, Settings]:
    graph = FakeFamilyGraph()
    _seed_users(graph)
    _put_image(graph, visibility="family", owner=OWNER_ID, slug="family-gate", handle="owner")
    await _archive(settings, token_store, graph)
    image_id = json.loads(graph.files[_images_path()])["items"][0]["id"]
    return graph, image_id, settings


def _cached_settings(settings: Settings, ttl: float) -> Settings:
    return settings.model_copy(update={"catalog_cache_ttl_sec": ttl})


async def test_image_and_media_reuse_catalog_already_read(settings, token_store, capsys):
    graph, image_id, _ = await _seed_family_image(settings, token_store)
    cached = _cached_settings(settings, 60)

    with _client(cached, token_store, graph) as client:
        tokens = _login(client, "owner", "Owner-Read-9")
        headers = _auth(tokens)
        manifest = client.get("/api/v1/catalog/family/manifest", headers=headers)
        catalog = client.get("/api/v1/catalog/family/images-2026.json", headers=headers)
        after_catalog = _catalog_graph_calls(graph)
        capsys.readouterr()
        image = client.get(f"/api/v1/images/{image_id}", headers=headers)
        media = client.get(f"/api/v1/media/{image_id}/display", headers=headers)
        captured = capsys.readouterr()

    assert manifest.status_code == 200
    assert catalog.status_code == 200
    assert image.status_code == 200
    assert media.status_code == 200
    assert _catalog_graph_calls(graph) == after_catalog

    rows = {row["path"]: row for row in _timing_lines(captured.out)}
    image_row = rows[f"/api/v1/images/{image_id}"]
    media_row = rows[f"/api/v1/media/{image_id}/display"]
    for row in (image_row, media_row):
        assert REQUIRED_FIELDS <= set(row)
        assert row["event"] == "request_timing"
        assert row["catalog_files_read"] == 0
        assert row["graph_download_bytes"] > 0
        _assert_safe(json.dumps(row, ensure_ascii=False), tokens)
    assert "Owner-Read-9" not in captured.out


async def test_later_catalog_change_becomes_visible_after_ttl(settings, token_store):
    graph, image_id, _ = await _seed_family_image(settings, token_store)
    cached = _cached_settings(settings, 0.2)
    original_title = json.loads(graph.files[_images_path()])["items"][0]["title"]

    with _client(cached, token_store, graph) as client:
        tokens = _login(client, "owner", "Owner-Read-9")
        headers = _auth(tokens)
        first = client.get(f"/api/v1/images/{image_id}", headers=headers)
        catalog = json.loads(graph.files[_images_path()])
        catalog["items"][0]["title"] = "Catalog changed"
        catalog["revision"] = int(catalog.get("revision") or 0) + 1
        graph.put(_images_path(), json.dumps(catalog))
        during_ttl = client.get(f"/api/v1/images/{image_id}", headers=headers)
        time.sleep(0.25)
        after_ttl = client.get(f"/api/v1/images/{image_id}", headers=headers)
        fresh_catalog = client.get("/api/v1/catalog/family/images-2026.json", headers=headers)

    assert first.status_code == 200
    assert first.json()["catalog"]["title"] == original_title
    assert during_ttl.status_code == 200
    assert during_ttl.json()["catalog"]["title"] == original_title
    assert after_ttl.status_code == 200
    assert after_ttl.json()["catalog"]["title"] == "Catalog changed"
    assert fresh_catalog.status_code == 200
    assert fresh_catalog.json()["items"][0]["title"] == "Catalog changed"


async def test_new_catalog_item_is_found_after_ttl(settings, token_store):
    graph, image_id, _ = await _seed_family_image(settings, token_store)
    cached = _cached_settings(settings, 0.2)
    new_id = "img_01NEWCATALOGITEM0000000001"

    with _client(cached, token_store, graph) as client:
        tokens = _login(client, "owner", "Owner-Read-9")
        headers = _auth(tokens)
        warm = client.get(f"/api/v1/images/{image_id}", headers=headers)
        catalog = json.loads(graph.files[_images_path()])
        added = dict(catalog["items"][0])
        added["id"] = new_id
        added["title"] = "Newly archived"
        catalog["items"].append(added)
        catalog["revision"] = int(catalog.get("revision") or 0) + 1
        graph.put(_images_path(), json.dumps(catalog))
        src = f"{ROOT}/Content/Family/Images/2026/12/{image_id}"
        dst = f"{ROOT}/Content/Family/Images/2026/12/{new_id}"
        for path, data in list(graph.files.items()):
            if path.startswith(src + "/"):
                graph.put(dst + path[len(src) :], data)
        missing = client.get(f"/api/v1/images/{new_id}", headers=headers)
        time.sleep(0.25)
        found = client.get(f"/api/v1/images/{new_id}", headers=headers)

    assert warm.status_code == 200
    assert missing.status_code == 404
    assert found.status_code == 200
    assert found.json()["catalog"]["id"] == new_id
