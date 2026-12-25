"""Full-mode reader CORS allowlist, preflight, and auth that CORS must not loosen."""

from __future__ import annotations

import httpx
from fastapi.testclient import TestClient

from conftest import OWNER_HEADERS, FakeGraph, make_http_client
from family_fakes import FakeFamilyGraph
from ng_den.config import Settings
from ng_den.main import create_app
from ng_den.onedrive import FileTokenStore
from test_family_reader import MEMBER_PASSWORD, _auth, _seed_users

PAGES_ORIGIN = "https://a2928897.github.io"
REJECTED_ORIGIN = "https://evil.example"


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


def _cors_settings(settings: Settings, **updates: object) -> Settings:
    return settings.model_copy(update={"cors_allowed_origins": PAGES_ORIGIN, **updates})


def _preflight_headers(
    origin: str,
    *,
    method: str = "POST",
    request_headers: str = "authorization,content-type",
) -> dict[str, str]:
    return {
        "Origin": origin,
        "Access-Control-Request-Method": method,
        "Access-Control-Request-Headers": request_headers,
    }


def test_cors_origin_list_parses_allowlist_and_ignores_wildcard():
    parsed = Settings(_env_file=None, cors_allowed_origins=f" {PAGES_ORIGIN}/ , * , https://other.example ")
    assert parsed.cors_origin_list == [PAGES_ORIGIN, "https://other.example"]
    assert Settings(_env_file=None, cors_allowed_origins="*").cors_origin_list == []


def test_allowed_origin_receives_cors_headers_on_reader_response(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    with _client(_cors_settings(settings), token_store, graph) as client:
        health = client.get("/health", headers={"Origin": PAGES_ORIGIN})
        login = client.post(
            "/api/v1/auth/login",
            json={"username": "member", "password": MEMBER_PASSWORD},
            headers={"Origin": PAGES_ORIGIN},
        )
        me = client.get("/api/v1/me", headers={**_auth(login.json()), "Origin": PAGES_ORIGIN})
    assert health.status_code == 200
    assert health.headers["access-control-allow-origin"] == PAGES_ORIGIN
    assert health.headers.get("access-control-allow-credentials") == "true"
    assert login.status_code == 200
    assert login.headers["access-control-allow-origin"] == PAGES_ORIGIN
    assert me.status_code == 200
    assert me.headers["access-control-allow-origin"] == PAGES_ORIGIN
    assert "passwordHash" not in me.text


def test_rejected_origin_does_not_receive_cors_allow_header(settings, token_store):
    graph = FakeFamilyGraph()
    _seed_users(graph)
    with _client(_cors_settings(settings), token_store, graph) as client:
        health = client.get("/health", headers={"Origin": REJECTED_ORIGIN})
        login = client.post(
            "/api/v1/auth/login",
            json={"username": "member", "password": MEMBER_PASSWORD},
            headers={"Origin": REJECTED_ORIGIN},
        )
        me = client.get("/api/v1/me", headers={"Origin": REJECTED_ORIGIN})
    assert health.status_code == 200
    assert "access-control-allow-origin" not in health.headers
    assert login.status_code == 200
    assert "access-control-allow-origin" not in login.headers
    assert me.status_code == 401
    assert "access-control-allow-origin" not in me.headers


def test_preflight_from_allowed_origin_allows_reader_methods_and_headers(settings, token_store):
    with _client(_cors_settings(settings), token_store) as client:
        login_preflight = client.options(
            "/api/v1/auth/login",
            headers=_preflight_headers(PAGES_ORIGIN, method="POST", request_headers="content-type"),
        )
        like_preflight = client.options(
            "/api/v1/interactions/image/img_probe/like",
            headers=_preflight_headers(
                PAGES_ORIGIN,
                method="PUT",
                request_headers="authorization,content-type,idempotency-key",
            ),
        )
        delete_preflight = client.options(
            "/api/v1/interactions/image/img_probe/like",
            headers=_preflight_headers(
                PAGES_ORIGIN,
                method="DELETE",
                request_headers="authorization,idempotency-key",
            ),
        )
    for response in (login_preflight, like_preflight, delete_preflight):
        assert response.status_code == 200, response.text
        assert response.headers["access-control-allow-origin"] == PAGES_ORIGIN
        assert response.headers.get("access-control-allow-credentials") == "true"
        allowed_methods = {
            item.strip().upper() for item in response.headers["access-control-allow-methods"].split(",")
        }
        assert {"GET", "POST", "PUT", "PATCH", "DELETE"}.issubset(allowed_methods)
        allowed_headers = response.headers["access-control-allow-headers"].lower()
        assert "authorization" in allowed_headers
        assert "content-type" in allowed_headers
        assert "idempotency-key" in allowed_headers


def test_preflight_from_rejected_origin_is_denied(settings, token_store):
    with _client(_cors_settings(settings), token_store) as client:
        response = client.options("/api/v1/auth/login", headers=_preflight_headers(REJECTED_ORIGIN))
    assert response.status_code == 400
    assert response.headers.get("access-control-allow-origin") != REJECTED_ORIGIN
    assert "access-control-allow-origin" not in response.headers


def test_cors_does_not_unlock_owner_routes(settings, token_store):
    graph = FakeGraph()
    with _client(_cors_settings(settings), token_store, graph) as client:
        anonymous = client.get("/api/v1/onedrive/status", headers={"Origin": PAGES_ORIGIN})
        owner = client.get(
            "/api/v1/onedrive/status",
            headers={**OWNER_HEADERS, "Origin": PAGES_ORIGIN},
        )
        preflight = client.options(
            "/api/v1/system/inbox-sync",
            headers=_preflight_headers(
                PAGES_ORIGIN,
                method="POST",
                request_headers="x-owner-key,authorization",
            ),
        )
    assert anonymous.status_code == 401
    assert anonymous.json()["detail"] == "需要擁有者授權"
    assert owner.status_code == 200
    assert preflight.status_code == 400


def test_empty_allowlist_emits_no_cors_headers(settings, token_store):
    with _client(settings, token_store) as client:
        health = client.get("/health", headers={"Origin": PAGES_ORIGIN})
        preflight = client.options("/api/v1/auth/login", headers=_preflight_headers(PAGES_ORIGIN))
    assert health.status_code == 200
    assert "access-control-allow-origin" not in health.headers
    assert preflight.status_code in {401, 405}


def test_ingest_mode_does_not_add_cors_or_reader_or_docs(settings, token_store):
    cfg = _cors_settings(settings, app_mode="ingest")
    with _client(cfg, token_store) as client:
        health = client.get("/health", headers={"Origin": PAGES_ORIGIN})
        login = client.post(
            "/api/v1/auth/login",
            json={"username": "member", "password": MEMBER_PASSWORD},
            headers={"Origin": PAGES_ORIGIN},
        )
        preflight = client.options(
            "/api/v1/ingest/whoami",
            headers=_preflight_headers(PAGES_ORIGIN, method="GET"),
        )
        docs = client.get("/docs", headers={"Origin": PAGES_ORIGIN})
        openapi = client.get("/openapi.json", headers={"Origin": PAGES_ORIGIN})
        redoc = client.get("/redoc", headers={"Origin": PAGES_ORIGIN})
    assert health.status_code == 200
    assert health.json()["mode"] == "ingest"
    assert "access-control-allow-origin" not in health.headers
    assert login.status_code == 404
    assert preflight.status_code == 405
    assert docs.status_code == 404
    assert openapi.status_code == 404
    assert redoc.status_code == 404
