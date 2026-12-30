"""Successful login avoids repeated OneDrive path lookups and credential rewrites."""

from __future__ import annotations

import asyncio
import json
from urllib.parse import unquote

import httpx

from family_fakes import ROOT, FakeFamilyGraph
from ng_den.main import create_app
from ng_den.members import MemberStore
from test_family_reader import MEMBER_ID, MEMBER_PASSWORD, _adapter, _auth, _client, _login, _seed_users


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


def test_login_reads_members_without_lookup_and_reuses_session_item_id(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    with _client(settings, token_store, graph) as client:
        _login(client, "member", MEMBER_PASSWORD)
        assert all(url.endswith(":/content") for url in _path_hits(_graph_urls(graph), "members.json"))
        sessions_id = graph.item_id_for(f"{ROOT}/System/refresh-sessions.json")
        client.app.state.members.invalidate()
        graph.seen.clear()
        _login(client, "member", MEMBER_PASSWORD)
        urls = _graph_urls(graph)

    assert sessions_id
    for name in ("members.json", "credentials.json"):
        hits = _path_hits(urls, name)
        assert hits and all(url.endswith(":/content") for url in hits)
    assert any(f"/me/drive/items/{sessions_id}/content" in url for url in urls)
    assert _puts(graph, "credentials.json") == []
    session_puts = _puts(graph, "refresh-sessions.json")
    assert session_puts
    assert _path_hits(urls, "refresh-sessions.json") == session_puts


def _refresh(client, tokens):
    return client.post("/api/v1/auth/refresh", json={"refreshToken": tokens["refreshToken"]})


def test_refresh_on_a_new_instance_downloads_each_file_once(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    with _client(settings, token_store, graph) as client:
        tokens = _login(client, "member", MEMBER_PASSWORD)
    graph.seen.clear()
    with _client(settings, token_store, graph) as client:
        assert _refresh(client, tokens).status_code == 200
    assert sorted(url.split("root:", 1)[1] for url in _graph_urls(graph)) == [
        f"{ROOT}/System/credentials.json:/content",
        f"{ROOT}/System/refresh-sessions.json:/content",
        f"{ROOT}/UserData/members.json:/content",
    ]


async def test_refresh_reads_all_three_files_together(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    with _client(settings, token_store, graph) as client:
        tokens = _login(client, "member", MEMBER_PASSWORD)
    together = asyncio.Barrier(3)

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "graph.microsoft.com":
            await together.wait()  # Times out if any read waits for another.
        return graph.handler(request)

    http = httpx.AsyncClient(base_url="https://graph.microsoft.com/v1.0", transport=httpx.MockTransport(handler))
    app = create_app(settings, http_client=http, token_store=token_store)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await asyncio.wait_for(
            client.post("/api/v1/auth/refresh", json={"refreshToken": tokens["refreshToken"]}), timeout=5
        )
    assert response.status_code == 200


def test_ended_session_is_rejected_even_when_members_are_unreadable(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    with _client(settings, token_store, graph) as client:
        tokens = _login(client, "member", MEMBER_PASSWORD)
        client.post("/api/v1/auth/logout", json={"refreshToken": tokens["refreshToken"]}, headers=_auth(tokens))
    graph.put(f"{ROOT}/UserData/members.json", "not json")
    with _client(settings, token_store, graph) as client:
        assert _refresh(client, tokens).status_code == 401


def test_writes_after_a_plain_read_stay_conditional(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    graph.conflict_once.add(f"{ROOT}/System/credentials.json")
    with _client(settings, token_store, graph) as client:
        tokens = _login(client, "member", MEMBER_PASSWORD)
        graph.conflict_once.add(f"{ROOT}/System/refresh-sessions.json")
        changed = client.put(
            "/api/v1/me/password",
            json={"oldPassword": MEMBER_PASSWORD, "newPassword": "Member-Newpass-9"},
            headers=_auth(tokens),
        )
    assert changed.status_code == 200
    assert not graph.conflict_once
    puts = [r for r in graph.seen if r.method == "PUT"]
    # Only the very first write creates the sessions file.
    assert all(r.headers.get("if-match") for r in puts[1:])


async def test_concurrent_member_lookups_share_one_load(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    store = MemberStore(_adapter(settings, token_store, graph), ROOT, cache_ttl=60)
    found = await asyncio.gather(*(store.find_by_id(MEMBER_ID) for _ in range(5)))
    assert all(member["userId"] == MEMBER_ID for member in found)
    assert len(_graph_urls(graph)) == 2


async def test_load_started_before_invalidation_is_not_cached(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    store = MemberStore(_adapter(settings, token_store, graph), ROOT, cache_ttl=60)
    started, release = asyncio.Event(), asyncio.Event()
    download = store.adapter.download_bytes

    async def slow(path: str) -> bytes:
        data = await download(path)
        started.set()
        await release.wait()
        return data

    store.adapter.download_bytes = slow
    early = asyncio.create_task(store.list_members())
    await started.wait()
    store.invalidate()
    release.set()
    assert await early
    assert not store.cache_is_fresh()
