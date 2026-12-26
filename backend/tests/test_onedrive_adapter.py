"""Adapter-level tests against the mocked Graph transport."""

from __future__ import annotations

import httpx
import pytest

from ng_den.onedrive import (
    ConflictError,
    MicrosoftAuthService,
    OneDriveAdapter,
)
from conftest import FakeGraph, make_http_client


def _adapter(settings, fake_graph: FakeGraph, token_store) -> OneDriveAdapter:
    token_store.save_refresh_token("seed-refresh-token")
    client = make_http_client(fake_graph)
    auth = MicrosoftAuthService(settings, token_store, client)
    return OneDriveAdapter(auth, client)


async def test_upload_sends_if_match_header(settings, fake_graph, token_store):
    adapter = _adapter(settings, fake_graph, token_store)
    item = await adapter.upload_text("/ng-den/_poc/hello.txt", "hello poc", if_match='"etag-1"')
    assert item.e_tag == '"etag-2"'
    put_requests = [r for r in fake_graph.seen if r.method == "PUT"]
    assert put_requests and put_requests[0].headers.get("if-match") == '"etag-1"'


async def test_upload_with_stale_etag_raises_conflict(settings, fake_graph, token_store):
    adapter = _adapter(settings, fake_graph, token_store)
    with pytest.raises(ConflictError):
        await adapter.upload_text("/ng-den/_poc/hello.txt", "x", if_match='"stale"')


async def test_ensure_folder_returns_existing_without_create(settings, fake_graph, token_store):
    adapter = _adapter(settings, fake_graph, token_store)
    item = await adapter.ensure_folder("/ng-den/Inbox")
    assert item.is_folder is True
    assert not [r for r in fake_graph.seen if r.method == "POST" and "graph.microsoft.com" in str(r.url)]


async def test_delta_parses_items_and_link(settings, fake_graph, token_store):
    adapter = _adapter(settings, fake_graph, token_store)
    result = await adapter.delta("/ng-den")
    assert result["items"][0]["name"] == "hello.txt"
    assert result["deltaLink"].endswith("$deltatoken=abc")


async def test_access_token_is_cached_across_calls(settings, fake_graph, token_store):
    adapter = _adapter(settings, fake_graph, token_store)
    await adapter.get_me()
    await adapter.get_me()
    token_requests = [r for r in fake_graph.seen if "login.microsoftonline.com" in str(r.url)]
    assert len(token_requests) == 1


async def test_download_follows_graph_redirect(settings, fake_graph, token_store):
    """Graph serves file content via a 302 to a pre-authenticated URL.

    Regression test: a real-OneDrive smoke test caught download_text
    returning the empty redirect body instead of the file content.
    """
    from urllib.parse import unquote

    def handler(request: httpx.Request) -> httpx.Response:
        url = unquote(str(request.url))
        if request.url.host == "login.microsoftonline.com":
            return httpx.Response(
                200,
                json={"access_token": "fake-access-token", "refresh_token": "fake-refresh-token", "expires_in": 3600},
            )
        if "/download/" in url:
            return httpx.Response(200, text="hello poc")
        if url.endswith(":/content"):
            return httpx.Response(
                302,
                headers={"Location": "https://graph.microsoft.com/v1.0/download/poc-smoke-test.txt"},
            )
        return httpx.Response(404, json={"error": {"code": "itemNotFound"}})

    token_store.save_refresh_token("seed-refresh-token")
    client = httpx.AsyncClient(
        base_url="https://graph.microsoft.com/v1.0",
        transport=httpx.MockTransport(handler),
        timeout=10.0,
    )
    auth = MicrosoftAuthService(settings, token_store, client)
    adapter = OneDriveAdapter(auth, client)
    content = await adapter.download_text("/ng-den/_poc/poc-smoke-test.txt")
    assert content == "hello poc"


async def test_download_by_id_follows_graph_redirect(settings, token_store):
    from urllib.parse import unquote

    def handler(request: httpx.Request) -> httpx.Response:
        url = unquote(str(request.url))
        if request.url.host == "login.microsoftonline.com":
            return httpx.Response(
                200,
                json={"access_token": "fake-access-token", "refresh_token": "fake-refresh-token", "expires_in": 3600},
            )
        if "/download/" in url:
            return httpx.Response(200, text="hello by id")
        if url.endswith("/me/drive/items/item-42/content"):
            return httpx.Response(
                302,
                headers={"Location": "https://graph.microsoft.com/v1.0/download/poc-id.txt"},
            )
        if url.endswith("/me/drive/items/item-42"):
            return httpx.Response(200, json={"id": "item-42", "name": "poc-id.txt", "eTag": '"etag-id"'})
        return httpx.Response(404, json={"error": {"code": "itemNotFound"}})

    token_store.save_refresh_token("seed-refresh-token")
    client = httpx.AsyncClient(
        base_url="https://graph.microsoft.com/v1.0",
        transport=httpx.MockTransport(handler),
        timeout=10.0,
    )
    auth = MicrosoftAuthService(settings, token_store, client)
    adapter = OneDriveAdapter(auth, client)
    item = await adapter.get_item_by_id("item-42")
    content = await adapter.download_text_by_id("item-42")
    assert item.id == "item-42"
    assert content == "hello by id"


async def test_authorize_url_roundtrip_state(settings, fake_graph, token_store):
    client = make_http_client(fake_graph)
    auth = MicrosoftAuthService(settings, token_store, client)
    url = auth.create_authorize_url()
    from urllib.parse import parse_qs, urlparse

    state = parse_qs(urlparse(url).query)["state"][0]
    assert auth.verify_state(state)
    assert not auth.verify_state("tampered")
    assert isinstance(client, httpx.AsyncClient)
