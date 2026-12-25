"""Owner-only OneDrive / OAuth / inbox-sync denials, and related auth boundaries."""

from __future__ import annotations

import json

import httpx
from fastapi.testclient import TestClient

from conftest import OWNER_HEADERS, FakeGraph, make_http_client
from family_fakes import FakeFamilyGraph
from ng_den.config import Settings
from ng_den.main import create_app
from ng_den.onedrive import FileTokenStore
from test_family_reader import MEMBER_PASSWORD, OWNER_PASSWORD, _auth, _login, _seed_users

OWNER_ROUTES = [
    ("GET", "/api/v1/auth/onedrive/login-url", None),
    ("GET", "/api/v1/auth/onedrive/login", None),
    ("POST", "/api/v1/auth/onedrive/disconnect", None),
    ("GET", "/api/v1/onedrive/status", None),
    ("POST", "/api/v1/system/inbox-sync", None),
]

POC_ROUTES = [
    ("POST", "/api/v1/onedrive/ensure-structure", None),
    ("GET", "/api/v1/onedrive/list", None),
    ("PUT", "/api/v1/onedrive/poc-file", {"name": "probe.txt", "content": "x"}),
    ("GET", "/api/v1/onedrive/poc-file?name=probe.txt", None),
    ("GET", "/api/v1/onedrive/delta", None),
]

FAMILY_READER_ROUTES = [
    ("GET", "/api/v1/me"),
    ("GET", "/api/v1/members"),
    ("GET", "/api/v1/catalog/family/manifest"),
]


def _client(
    settings: Settings,
    token_store: FileTokenStore,
    graph: FakeFamilyGraph | FakeGraph | None = None,
) -> TestClient:
    token_store.save_refresh_token("seed-refresh-token")
    if isinstance(graph, FakeGraph):
        http = make_http_client(graph)
    elif graph is not None:
        http = httpx.AsyncClient(
            base_url="https://graph.microsoft.com/v1.0",
            transport=httpx.MockTransport(graph.handler),
            timeout=10.0,
        )
    else:
        http = httpx.AsyncClient(
            base_url="https://graph.microsoft.com/v1.0",
            transport=httpx.MockTransport(lambda request: httpx.Response(500, json={"error": "unused"})),
            timeout=10.0,
        )
    return TestClient(create_app(settings, http_client=http, token_store=token_store))


def _call(client: TestClient, method: str, path: str, *, headers: dict | None = None, json_body: dict | None = None):
    return client.request(method, path, headers=headers, json=json_body)


def test_owner_routes_reject_anonymous_callers(settings, token_store):
    with _client(settings, token_store) as client:
        for method, path, body in OWNER_ROUTES:
            response = _call(client, method, path, json_body=body)
            assert response.status_code == 401, path
            assert response.json()["detail"] == "需要擁有者授權"


def test_poc_routes_are_disabled_by_default(settings, token_store):
    with _client(settings, token_store) as client:
        for method, path, body in POC_ROUTES:
            anonymous = _call(client, method, path, json_body=body)
            with_owner = _call(client, method, path, headers=OWNER_HEADERS, json_body=body)
            assert anonymous.status_code == 404, path
            assert with_owner.status_code == 404, path


def test_enabled_poc_routes_still_require_owner_key(settings, token_store):
    cfg = settings.model_copy(update={"enable_poc_routes": True})
    with _client(cfg, token_store) as client:
        for method, path, body in POC_ROUTES:
            response = _call(client, method, path, json_body=body)
            assert response.status_code == 401, path
            assert response.json()["detail"] == "需要擁有者授權"


def test_family_member_jwt_cannot_use_owner_or_poc_routes(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    cfg = settings.model_copy(update={"enable_poc_routes": True})
    with _client(cfg, token_store, graph) as client:
        member = _login(client, "member", MEMBER_PASSWORD)
        owner_login = _login(client, "owner", OWNER_PASSWORD)
        member_headers = _auth(member)
        owner_role_headers = _auth(owner_login)
        for headers in (member_headers, owner_role_headers):
            for method, path, body in OWNER_ROUTES + POC_ROUTES:
                response = _call(client, method, path, headers=headers, json_body=body)
                assert response.status_code == 401, path
                assert "需要擁有者授權" == response.json()["detail"]


def test_owner_key_allows_status_but_not_family_reader(settings, token_store):
    family = FakeFamilyGraph()
    _seed_users(family)
    graph = FakeGraph()
    with _client(settings, token_store, graph) as client:
        status = client.get("/api/v1/onedrive/status", headers=OWNER_HEADERS)
        via_bearer = client.get(
            "/api/v1/onedrive/status",
            headers={"Authorization": f"Bearer {settings.owner_api_key}"},
        )
    with _client(settings, token_store, family) as client:
        for method, path in FAMILY_READER_ROUTES:
            unauth = client.request(method, path)
            with_owner = client.request(method, path, headers=OWNER_HEADERS)
            assert unauth.status_code == 401, path
            assert with_owner.status_code == 401, path
    assert status.status_code == 200
    assert via_bearer.status_code == 200


def test_owner_key_can_list_write_and_disconnect_when_authorized(settings, token_store):
    graph = FakeGraph()
    cfg = settings.model_copy(update={"enable_poc_routes": True})
    with _client(cfg, token_store, graph) as client:
        listed = client.get("/api/v1/onedrive/list", params={"path": "/ng-den"}, headers=OWNER_HEADERS)
        written = client.put(
            "/api/v1/onedrive/poc-file",
            json={"name": "probe.txt", "content": "ok"},
            headers=OWNER_HEADERS,
        )
        disconnected = client.post("/api/v1/auth/onedrive/disconnect", headers=OWNER_HEADERS)
        member_list = client.get(
            "/api/v1/onedrive/list",
            params={"path": "/ng-den"},
            headers={"Authorization": "Bearer not-the-owner-key"},
        )
    assert listed.status_code == 200
    assert written.status_code == 200
    assert disconnected.status_code == 200
    assert disconnected.json() == {"connected": False}
    assert member_list.status_code == 401


def test_owner_routes_fail_closed_without_configured_key(settings, token_store):
    cfg = settings.model_copy(update={"owner_api_key": "", "enable_poc_routes": True})
    with _client(cfg, token_store) as client:
        status = client.get("/api/v1/onedrive/status", headers=OWNER_HEADERS)
        listed = client.get("/api/v1/onedrive/list", headers={"X-Owner-Key": "anything"})
    assert status.status_code == 503
    assert listed.status_code == 503


def test_callback_without_owner_started_state_is_rejected(settings, token_store):
    with _client(settings, token_store) as client:
        response = client.get(
            "/api/v1/auth/onedrive/callback",
            params={"code": "stolen-code", "state": "forged-state"},
        )
    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid OAuth state"


def test_ingest_key_does_not_unlock_family_reader(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    with _client(settings, token_store, graph) as client:
        response = client.get(
            "/api/v1/catalog/family/manifest",
            headers={"Authorization": "Bearer ngden_agt_01JFX000000000000000000001_not-a-real-key"},
        )
    assert response.status_code == 401


def test_unknown_login_still_returns_generic_error(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    with _client(settings, token_store, graph) as client:
        missing = client.post("/api/v1/auth/login", json={"username": "nobody", "password": "whatever1"})
        wrong = client.post("/api/v1/auth/login", json={"username": "member", "password": "wrong-password"})
    assert missing.status_code == 401
    assert wrong.status_code == 401
    assert missing.json()["detail"] == wrong.json()["detail"] == "帳號或密碼錯誤"
    assert "passwordHash" not in json.dumps(missing.json())


def test_ingest_mode_hides_owner_routes_and_docs(settings, token_store):
    cfg = settings.model_copy(update={"app_mode": "ingest"})
    with _client(cfg, token_store) as client:
        assert client.get("/health").status_code == 200
        for method, path, body in OWNER_ROUTES + POC_ROUTES:
            response = _call(client, method, path, headers=OWNER_HEADERS, json_body=body)
            assert response.status_code == 404, path
        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        assert client.get("/openapi.json").status_code == 404
        assert client.post("/api/v1/auth/login", json={"username": "member", "password": MEMBER_PASSWORD}).status_code == 404


def test_family_login_still_works_for_reader(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    with _client(settings, token_store, graph) as client:
        tokens = _login(client, "member", MEMBER_PASSWORD)
        me = client.get("/api/v1/me", headers=_auth(tokens))
        unauth = client.get("/api/v1/me")
    assert me.status_code == 200
    assert unauth.status_code == 401
    assert "passwordHash" not in json.dumps(me.json())
