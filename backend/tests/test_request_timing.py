"""Reader request timing logs: one line per timed call, no secrets."""

from __future__ import annotations

import json

from family_fakes import ROOT, FakeFamilyGraph
from test_family_reader import (
    MEMBER_PASSWORD,
    OWNER_ID,
    _archive,
    _auth,
    _client,
    _login,
    _put_image,
    _seed_users,
)

SECRET_MARKERS = (
    MEMBER_PASSWORD,
    "seed-refresh-token",
    "test-jwt-secret-not-for-production",
    "test-owner-api-key-not-for-production",
    "fake-access-token",
    "passwordHash",
    "accessToken",
    "refreshToken",
)

REQUIRED_FIELDS = {
    "event",
    "method",
    "path",
    "status",
    "total_ms",
    "auth_ms",
    "member_cache_hit",
    "catalog_locate_ms",
    "catalog_files_read",
    "graph_metadata_ms",
    "graph_download_ms",
    "graph_download_bytes",
    "transcode_ms",
    "content_id",
    "variant",
    "order",
    "process_started_at",
}


def _timing_lines(captured: str) -> list[dict]:
    rows = []
    for line in captured.splitlines():
        text = line.strip()
        if not text.startswith("{") or '"request_timing"' not in text:
            continue
        rows.append(json.loads(text))
    return rows


def _assert_safe(line: str, tokens: dict | None = None) -> None:
    lowered = line.lower()
    for marker in SECRET_MARKERS:
        assert marker not in line
        assert marker.lower() not in lowered
    if tokens:
        assert tokens["accessToken"] not in line
        assert tokens["refreshToken"] not in line
    assert "Bearer " not in line


async def test_request_timing_lines_cover_reader_opens_and_hide_secrets(
    settings, token_store, capsys
):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    _put_image(graph, visibility="family", owner=OWNER_ID, slug="family-gate", handle="owner")
    await _archive(settings, token_store, graph)
    image_id = json.loads(graph.files[f"{ROOT}/Catalog/family/images-2026.json"])["items"][0]["id"]

    with _client(settings, token_store, graph) as client:
        capsys.readouterr()
        tokens = _login(client, "member", MEMBER_PASSWORD)
        health = client.get("/health")
        manifest = client.get("/api/v1/catalog/family/manifest", headers=_auth(tokens))
        catalog = client.get("/api/v1/catalog/family/images-2026.json", headers=_auth(tokens))
        image = client.get(f"/api/v1/images/{image_id}", headers=_auth(tokens))
        media = client.get(
            f"/api/v1/media/{image_id}/display",
            headers=_auth(tokens),
            params={"order": 1},
        )
        captured = capsys.readouterr()

    assert health.status_code == 200
    assert manifest.status_code == 200
    assert catalog.status_code == 200
    assert image.status_code == 200
    assert media.status_code == 200

    rows = _timing_lines(captured.out)
    paths = [row["path"] for row in rows]
    assert "/api/v1/auth/login" in paths
    assert "/api/v1/catalog/family/manifest" in paths
    assert "/api/v1/catalog/family/images-2026.json" in paths
    assert f"/api/v1/images/{image_id}" in paths
    assert f"/api/v1/media/{image_id}/display" in paths
    assert "/health" not in paths
    assert len(rows) == 5

    by_path = {row["path"]: row for row in rows}
    for row in rows:
        assert REQUIRED_FIELDS <= set(row)
        assert row["event"] == "request_timing"
        assert row["status"] == 200
        assert row["total_ms"] >= 0
        assert row["auth_ms"] >= 0
        assert row["transcode_ms"] == 0
        assert row["process_started_at"]
        _assert_safe(json.dumps(row, ensure_ascii=False), tokens)

    login = by_path["/api/v1/auth/login"]
    assert login["method"] == "POST"
    assert login["member_cache_hit"] is False
    assert login["graph_download_bytes"] > 0

    catalog_row = by_path["/api/v1/catalog/family/images-2026.json"]
    assert catalog_row["catalog_files_read"] == 1
    assert catalog_row["member_cache_hit"] in {True, False}

    image_row = by_path[f"/api/v1/images/{image_id}"]
    assert image_row["content_id"] == image_id
    assert image_row["catalog_locate_ms"] >= 0
    assert image_row["catalog_files_read"] >= 2
    assert image_row["graph_metadata_ms"] >= 0
    assert image_row["graph_download_ms"] >= 0
    assert image_row["graph_download_bytes"] > 0

    media_row = by_path[f"/api/v1/media/{image_id}/display"]
    assert media_row["content_id"] == image_id
    assert media_row["variant"] == "display"
    assert media_row["order"] == 1
    assert media_row["graph_download_bytes"] > 0
    assert media_row["transcode_ms"] == 0

    combined = captured.out + captured.err
    _assert_safe(combined, tokens)
    assert MEMBER_PASSWORD not in combined


def test_refresh_timing_shows_token_stages(settings, token_store, capsys):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    with _client(settings, token_store, graph) as client:
        tokens = _login(client, "member", MEMBER_PASSWORD)
    body = {"refreshToken": tokens["refreshToken"]}

    with _client(settings.model_copy(update={"onedrive_token_rotate_sec": 0}), token_store, graph) as client:
        capsys.readouterr()
        assert client.post("/api/v1/auth/refresh", json=body).status_code == 200
        assert client.post("/api/v1/auth/refresh", json=body).status_code == 200
        assert client.post("/api/v1/auth/refresh", json={"refreshToken": "bad"}).status_code == 401
        captured = capsys.readouterr()

    first, second, rejected = _timing_lines(captured.out)
    assert first["path"] == "/api/v1/auth/refresh"
    assert first["member_cache_hit"] is False
    assert first["onedrive_token_saved"] is True
    assert first["graph_metadata_ms"] == 0
    assert first["graph_download_bytes"] > 0
    assert second["member_cache_hit"] is True
    assert second["onedrive_token_ms"] == 0
    assert second["onedrive_token_saved"] is False
    assert rejected["status"] == 401
    _assert_safe(captured.out + captured.err, tokens)
