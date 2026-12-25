"""HTTP-level PoC tests (the Postman-style surface, automated)."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from ng_den.config import Settings
from ng_den.main import create_app
from ng_den.onedrive import FileTokenStore
from conftest import OWNER_HEADERS, FakeGraph, make_http_client


def _client(settings: Settings, fake_graph: FakeGraph, token_store: FileTokenStore) -> TestClient:
    app = create_app(settings, http_client=make_http_client(fake_graph), token_store=token_store)
    return TestClient(app)


def _poc_settings(settings: Settings) -> Settings:
    return settings.model_copy(update={"enable_poc_routes": True})


def test_health(settings, fake_graph, token_store):
    with _client(settings, fake_graph, token_store) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "ng-den-backend", "mode": "full"}


def test_login_url_points_at_microsoft_with_offline_access(settings, fake_graph, token_store):
    with _client(settings, fake_graph, token_store) as client:
        response = client.get("/api/v1/auth/onedrive/login-url", headers=OWNER_HEADERS)
    assert response.status_code == 200
    authorize_url = response.json()["authorizeUrl"]
    assert authorize_url.startswith("https://login.microsoftonline.com/consumers/oauth2/v2.0/authorize?")
    params = parse_qs(urlparse(authorize_url).query)
    assert params["client_id"] == ["test-client-id"]
    assert params["response_type"] == ["code"]
    assert "offline_access" in params["scope"][0]
    assert "Files.ReadWrite" in params["scope"][0]
    assert params["redirect_uri"] == ["http://localhost:8000/api/v1/auth/onedrive/callback"]


def test_status_reports_not_authorized_without_token(settings, fake_graph, token_store):
    with _client(settings, fake_graph, token_store) as client:
        response = client.get("/api/v1/onedrive/status", headers=OWNER_HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body["configured"] is True
    assert body["connected"] is False
    assert body["reason"] == "not_authorized"
    assert body["root"] == "/ng-den"


def test_status_connected_after_token_seeded(settings, fake_graph, token_store):
    token_store.save_refresh_token("seed-refresh-token")
    with _client(settings, fake_graph, token_store) as client:
        response = client.get("/api/v1/onedrive/status", headers=OWNER_HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body["connected"] is True
    assert body["me"]["displayName"] == "Test Owner"
    assert body["drive"]["quota"]["remaining"] == 910


def test_callback_exchanges_code_and_saves_refresh_token(settings, fake_graph, token_store):
    with _client(settings, fake_graph, token_store) as client:
        authorize_url = client.get("/api/v1/auth/onedrive/login-url", headers=OWNER_HEADERS).json()["authorizeUrl"]
        state = parse_qs(urlparse(authorize_url).query)["state"][0]
        response = client.get("/api/v1/auth/onedrive/callback", params={"code": "auth-code", "state": state})
    assert response.status_code == 200
    assert response.json()["connected"] is True
    assert token_store.load_refresh_token() == "fake-refresh-token"
    token_requests = [r for r in fake_graph.seen if "login.microsoftonline.com" in str(r.url)]
    assert token_requests and b"authorization_code" in token_requests[0].content


def test_poc_file_write_read_and_etag_conflict(settings, fake_graph, token_store):
    token_store.save_refresh_token("seed-refresh-token")
    with _client(_poc_settings(settings), fake_graph, token_store) as client:
        write = client.put(
            "/api/v1/onedrive/poc-file",
            json={"name": "hello.txt", "content": "hello poc"},
            headers=OWNER_HEADERS,
        )
        assert write.status_code == 200
        assert write.json()["eTag"] == '"etag-2"'

        conflict = client.put(
            "/api/v1/onedrive/poc-file",
            json={"name": "hello.txt", "content": "overwrite", "ifMatch": '"stale"'},
            headers=OWNER_HEADERS,
        )
        assert conflict.status_code == 412

        read = client.get("/api/v1/onedrive/poc-file", params={"name": "hello.txt"}, headers=OWNER_HEADERS)
        assert read.status_code == 200
        assert read.json()["path"] == "/ng-den/_poc/hello.txt"
        assert read.json()["content"] == "hello poc"


def test_ensure_structure_creates_root_and_subfolders(settings, fake_graph, token_store):
    token_store.save_refresh_token("seed-refresh-token")
    with _client(_poc_settings(settings), fake_graph, token_store) as client:
        response = client.post("/api/v1/onedrive/ensure-structure", headers=OWNER_HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body["root"]["isFolder"] is True
    assert [folder["name"] for folder in body["folders"]] == [
        "Inbox",
        "Content",
        "Catalog",
        "UserData",
        "System",
        "_poc",
    ]
