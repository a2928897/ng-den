"""Reader downloads use stored OneDrive item ids, with path fallback."""

from __future__ import annotations

import json
from urllib.parse import unquote

from family_fakes import ROOT, FakeFamilyGraph
from test_family_reader import (
    MEMBER_PASSWORD,
    OWNER_ID,
    _archive,
    _auth,
    _client,
    _login,
    _put_grouped_image,
    _put_image,
    _seed_users,
)


def _graph_urls(graph: FakeFamilyGraph) -> list[str]:
    return [unquote(str(request.url)) for request in graph.seen if request.url.host == "graph.microsoft.com"]


def _path_lookups(urls: list[str], suffix: str) -> list[str]:
    return [url for url in urls if "/me/drive/root:" in url and suffix in url]


def _id_downloads(urls: list[str], item_id: str) -> list[str]:
    needle = f"/me/drive/items/{item_id}/content"
    return [url for url in urls if needle in url]


def _id_metadata(urls: list[str], item_id: str) -> list[str]:
    needle = f"/me/drive/items/{item_id}"
    return [url for url in urls if needle in url and "/content" not in url]


async def test_reader_uses_stored_ids_for_meta_and_media(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    _put_image(graph, visibility="family", owner=OWNER_ID, slug="family-gate", handle="owner")
    await _archive(settings, token_store, graph)
    catalog = json.loads(graph.files[f"{ROOT}/Catalog/family/images-2026.json"])
    item = catalog["items"][0]
    image_id = item["id"]
    meta_id = item["storage"]["meta"]["itemId"]
    display_id = item["storage"]["variants"]["display"]["itemId"]
    thumb_id = item["storage"]["variants"]["thumb"]["itemId"]
    original_id = item["storage"]["variants"]["original"]["itemId"]

    with _client(settings, token_store, graph) as client:
        tokens = _login(client, "member", MEMBER_PASSWORD)
        graph.seen.clear()
        image = client.get(f"/api/v1/images/{image_id}", headers=_auth(tokens))
        display = client.get(f"/api/v1/media/{image_id}/display", headers=_auth(tokens))
        thumb = client.get(f"/api/v1/media/{image_id}/thumb", headers=_auth(tokens))
        original = client.get(f"/api/v1/media/{image_id}/original", headers=_auth(tokens))
        urls = _graph_urls(graph)

    assert image.status_code == 200
    assert image.json()["meta"]["description"] == "Full description"
    assert display.status_code == 200
    assert thumb.status_code == 200
    assert original.status_code == 200
    assert original.headers["content-type"] == "image/png"
    assert _id_downloads(urls, meta_id)
    assert _id_downloads(urls, display_id)
    assert _id_downloads(urls, thumb_id)
    assert _id_downloads(urls, original_id)
    assert _path_lookups(urls, "meta.json") == []
    assert _path_lookups(urls, "display.webp") == []
    assert _path_lookups(urls, "thumb.webp") == []
    assert _path_lookups(urls, "original.") == []


async def test_grouped_media_uses_frame_variant_ids(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    _put_grouped_image(
        graph,
        visibility="family",
        owner=OWNER_ID,
        slug="family-group-01",
        handle="owner",
        order=1,
        group_slug="family-shared-group",
    )
    _put_grouped_image(
        graph,
        visibility="family",
        owner=OWNER_ID,
        slug="family-group-02",
        handle="owner",
        order=2,
        group_slug="family-shared-group",
    )
    await _archive(settings, token_store, graph)
    catalog = json.loads(graph.files[f"{ROOT}/Catalog/family/images-2026.json"])
    item = catalog["items"][0]
    image_id = item["id"]
    frame_two = next(entry for entry in item["storage"]["images"] if entry["order"] == 2)
    display_id = frame_two["variants"]["display"]["itemId"]

    with _client(settings, token_store, graph) as client:
        tokens = _login(client, "member", MEMBER_PASSWORD)
        graph.seen.clear()
        media = client.get(
            f"/api/v1/media/{image_id}/display",
            headers=_auth(tokens),
            params={"order": 2},
        )
        urls = _graph_urls(graph)

    assert media.status_code == 200
    assert _id_downloads(urls, display_id)
    assert _path_lookups(urls, "/02/display.webp") == []


async def test_first_catalog_read_uses_stored_item_id(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    _put_image(graph, visibility="family", owner=OWNER_ID, slug="family-gate", handle="owner")
    await _archive(settings, token_store, graph)
    index = json.loads(graph.files[f"{ROOT}/System/catalog-ids.json"])
    manifest_id = graph.item_id_for(f"{ROOT}/Catalog/family/manifest.json")
    catalog_id = graph.item_id_for(f"{ROOT}/Catalog/family/images-2026.json")

    with _client(settings, token_store, graph) as client:
        tokens = _login(client, "member", MEMBER_PASSWORD)
        graph.seen.clear()
        manifest = client.get("/api/v1/catalog/family/manifest", headers=_auth(tokens))
        catalog = client.get("/api/v1/catalog/family/images-2026.json", headers=_auth(tokens))
        urls = _graph_urls(graph)

    assert manifest.status_code == 200
    assert catalog.status_code == 200
    assert index["files"][f"{ROOT}/Catalog/family/manifest.json"]["itemId"] == manifest_id
    assert index["files"][f"{ROOT}/Catalog/family/images-2026.json"]["itemId"] == catalog_id
    assert _id_downloads(urls, manifest_id)
    assert _id_downloads(urls, catalog_id)
    assert _id_metadata(urls, manifest_id) == []
    assert _id_metadata(urls, catalog_id) == []
    assert _path_lookups(urls, "Catalog/family/manifest.json") == []
    assert _path_lookups(urls, "Catalog/family/images-2026.json") == []


async def test_missing_catalog_id_looks_up_path_once_and_persists_index(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    _put_image(graph, visibility="family", owner=OWNER_ID, slug="family-gate", handle="owner")
    await _archive(settings, token_store, graph)
    catalog_path = f"{ROOT}/Catalog/family/images-2026.json"
    catalog_before = graph.files[catalog_path]
    del graph.files[f"{ROOT}/System/catalog-ids.json"]

    with _client(settings, token_store, graph) as client:
        tokens = _login(client, "member", MEMBER_PASSWORD)
        graph.seen.clear()
        first = client.get("/api/v1/catalog/family/images-2026.json", headers=_auth(tokens))
        first_urls = _graph_urls(graph)
        catalog_id = graph.item_id_for(catalog_path)
        graph.seen.clear()
        second = client.get("/api/v1/catalog/family/images-2026.json", headers=_auth(tokens))
        second_urls = _graph_urls(graph)

    assert first.status_code == 200
    assert second.status_code == 200
    assert _path_lookups(first_urls, "Catalog/family/images-2026.json")
    index = json.loads(graph.files[f"{ROOT}/System/catalog-ids.json"])
    assert index["files"][catalog_path]["itemId"] == catalog_id
    assert graph.files[catalog_path] == catalog_before
    assert _id_downloads(second_urls, catalog_id)
    assert _path_lookups(second_urls, "Catalog/family/images-2026.json") == []


async def test_gone_catalog_id_falls_back_to_path_and_updates_index(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    _put_image(graph, visibility="family", owner=OWNER_ID, slug="family-gate", handle="owner")
    await _archive(settings, token_store, graph)
    catalog_path = f"{ROOT}/Catalog/family/images-2026.json"
    catalog_before = graph.files[catalog_path]
    index_path = f"{ROOT}/System/catalog-ids.json"
    index = json.loads(graph.files[index_path])
    index["files"][catalog_path]["itemId"] = "gone-catalog-id"
    graph.put(index_path, json.dumps(index, ensure_ascii=False))

    with _client(settings, token_store, graph) as client:
        tokens = _login(client, "member", MEMBER_PASSWORD)
        graph.seen.clear()
        catalog = client.get("/api/v1/catalog/family/images-2026.json", headers=_auth(tokens))
        urls = _graph_urls(graph)

    assert catalog.status_code == 200
    assert any("/me/drive/items/gone-catalog-id" in url for url in urls)
    assert _path_lookups(urls, "Catalog/family/images-2026.json")
    updated = json.loads(graph.files[index_path])
    assert updated["files"][catalog_path]["itemId"] == graph.item_id_for(catalog_path)
    assert graph.files[catalog_path] == catalog_before


async def test_missing_or_gone_id_falls_back_to_path_without_writing_catalog(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    _put_image(graph, visibility="family", owner=OWNER_ID, slug="family-gate", handle="owner")
    await _archive(settings, token_store, graph)
    catalog_path = f"{ROOT}/Catalog/family/images-2026.json"
    catalog = json.loads(graph.files[catalog_path])
    item = catalog["items"][0]
    image_id = item["id"]
    item["storage"]["meta"]["itemId"] = "gone-meta-id"
    item["storage"]["variants"]["display"].pop("itemId", None)
    graph.put(catalog_path, json.dumps(catalog, ensure_ascii=False))
    before = graph.files[catalog_path]

    with _client(settings, token_store, graph) as client:
        tokens = _login(client, "member", MEMBER_PASSWORD)
        graph.seen.clear()
        image = client.get(f"/api/v1/images/{image_id}", headers=_auth(tokens))
        display = client.get(f"/api/v1/media/{image_id}/display", headers=_auth(tokens))
        urls = _graph_urls(graph)

    assert image.status_code == 200
    assert display.status_code == 200
    assert any("/me/drive/items/gone-meta-id" in url for url in urls)
    assert _path_lookups(urls, "meta.json")
    assert _path_lookups(urls, "display.webp")
    assert graph.files[catalog_path] == before
