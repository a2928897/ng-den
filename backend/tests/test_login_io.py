"""Successful login avoids repeated OneDrive path lookups and credential rewrites."""

from __future__ import annotations

import json
from urllib.parse import unquote

from family_fakes import ROOT, FakeFamilyGraph
from test_family_reader import MEMBER_ID, MEMBER_PASSWORD, _client, _login, _seed_users


def _graph_urls(graph: FakeFamilyGraph) -> list[str]:
    return [unquote(str(request.url)) for request in graph.seen if request.url.host == "graph.microsoft.com"]


def _path_hits(urls: list[str], suffix: str) -> list[str]:
    return [url for url in urls if "/me/drive/root:" in url and suffix in url]


def _puts(graph: FakeFamilyGraph, suffix: str) -> list[str]:
    hits = []
    for request in graph.seen:
        url = unquote(str(request.url))
        if request.method == "PUT" and suffix in url:
            hits.append(url)
    return hits


def test_successful_login_skips_clean_credential_rewrite(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    before = json.loads(graph.files[f"{ROOT}/System/credentials.json"])
    with _client(settings, token_store, graph) as client:
        graph.seen.clear()
        _login(client, "member", MEMBER_PASSWORD)
        urls = _graph_urls(graph)
    after = json.loads(graph.files[f"{ROOT}/System/credentials.json"])
    assert after["revision"] == before["revision"]
    assert after["credentials"][MEMBER_ID]["failedLoginCount"] == 0
    assert _puts(graph, "credentials.json") == []
    assert _path_hits(urls, "/ng-den/System:") == []
    assert _path_hits(urls, "/ng-den:") == []


def test_failed_login_still_records_failure(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    with _client(settings, token_store, graph) as client:
        response = client.post(
            "/api/v1/auth/login", json={"username": "member", "password": "wrong-password"}
        )
    after = json.loads(graph.files[f"{ROOT}/System/credentials.json"])
    assert response.status_code == 401
    assert after["credentials"][MEMBER_ID]["failedLoginCount"] == 1
    assert _puts(graph, "credentials.json")


def test_second_login_reuses_member_and_session_item_ids(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    with _client(settings, token_store, graph) as client:
        _login(client, "member", MEMBER_PASSWORD)
        members_id = graph.item_id_for(f"{ROOT}/UserData/members.json")
        credentials_id = graph.item_id_for(f"{ROOT}/System/credentials.json")
        sessions_id = graph.item_id_for(f"{ROOT}/System/refresh-sessions.json")
        graph.seen.clear()
        _login(client, "member", MEMBER_PASSWORD)
        urls = _graph_urls(graph)

    assert members_id and credentials_id and sessions_id
    assert _path_hits(urls, "members.json") == []
    assert _path_hits(urls, "credentials.json") == []
    assert any(f"/me/drive/items/{sessions_id}/content" in url for url in urls)
    assert _puts(graph, "credentials.json") == []
    session_puts = _puts(graph, "refresh-sessions.json")
    assert session_puts
    assert _path_hits(urls, "refresh-sessions.json") == session_puts
