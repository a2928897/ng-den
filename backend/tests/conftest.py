"""Shared fakes: a MockTransport stand-in for Microsoft Graph + Entra ID."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import unquote

import httpx
import pytest

from ng_den.config import Settings
from ng_den.onedrive import GRAPH_BASE_URL, FileTokenStore


class FakeGraph:
    """Records every request and answers like Microsoft Graph would."""

    def __init__(self) -> None:
        self.seen: list[httpx.Request] = []
        self.files: dict[str, dict] = {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        url = unquote(str(request.url))
        method = request.method

        # Entra ID token endpoint
        if request.url.host == "login.microsoftonline.com":
            return httpx.Response(
                200,
                json={
                    "access_token": "fake-access-token",
                    "refresh_token": "fake-refresh-token",
                    "expires_in": 3600,
                    "token_type": "Bearer",
                },
            )

        if url.endswith("/v1.0/me"):
            return httpx.Response(
                200,
                json={"displayName": "Test Owner", "userPrincipalName": "owner@example.com", "id": "user-1"},
            )

        if url.endswith("/v1.0/me/drive"):
            return httpx.Response(
                200,
                json={
                    "id": "drive-1",
                    "name": "OneDrive",
                    "quota": {"total": 1000, "used": 90, "remaining": 910},
                },
            )

        if "/delta" in url:
            return httpx.Response(
                200,
                json={
                    "value": [
                        {"id": "item-1", "name": "hello.txt", "eTag": '"etag-1"', "size": 5}
                    ],
                    "@odata.deltaLink": "https://graph.microsoft.com/v1.0/me/drive/root/delta?$deltatoken=abc",
                },
            )

        if url.endswith(":/children"):
            if method == "POST":
                return httpx.Response(
                    201,
                    json={"id": "folder-1", "name": "Inbox", "eTag": '"folder-etag"', "folder": {}},
                )
            return httpx.Response(
                200,
                json={
                    "value": [
                        {"id": "item-1", "name": "hello.txt", "eTag": '"etag-1"', "size": 5},
                        {"id": "folder-1", "name": "Inbox", "eTag": '"folder-etag"', "folder": {}},
                    ]
                },
            )

        if ":/content" in url:
            path_part = url.split("/me/drive/root:", 1)[1].split(":/content", 1)[0]
            if method == "PUT":
                if request.headers.get("if-match") == '"stale"':
                    return httpx.Response(412, json={"error": {"code": "preconditionFailed"}})
                if "conflictBehavior=fail" in url and path_part in self.files:
                    return httpx.Response(409, json={"error": {"code": "nameAlreadyExists"}})
                self.files[path_part] = {"content": request.content}
                return httpx.Response(
                    201 if "conflictBehavior=fail" in url else 200,
                    json={"id": "item-1", "name": path_part.rsplit("/", 1)[-1], "eTag": '"etag-2"', "size": len(request.content)},
                )
            if path_part in self.files:
                return httpx.Response(200, content=self.files[path_part]["content"])
            return httpx.Response(200, text="hello poc")

        # Single item by path: /me/drive/root:{path}:
        name = url.rstrip(":").rstrip("/").split("/")[-1].split(":")[-1] or "root"
        return httpx.Response(
            200,
            json={"id": "item-root", "name": name, "eTag": '"root-etag"', "folder": {}},
        )


@pytest.fixture
def fake_graph() -> FakeGraph:
    return FakeGraph()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        ms_client_id="test-client-id",
        ms_client_secret="test-secret",
        ms_redirect_uri="http://localhost:8000/api/v1/auth/onedrive/callback",
        onedrive_root="/ng-den",
        onedrive_token_file=tmp_path / ".onedrive-token.json",
        archive_watch_enabled=False,
        archive_after_ingest=False,
        archive_min_age_sec=0,
        jwt_secret="test-jwt-secret-not-for-production",
        owner_api_key="test-owner-api-key-not-for-production",
        enable_poc_routes=False,
        member_cache_ttl_sec=0,
        catalog_cache_ttl_sec=0,
        interaction_summary_cache_ttl_sec=0,
    )


OWNER_HEADERS = {"X-Owner-Key": "test-owner-api-key-not-for-production"}


@pytest.fixture
def token_store(settings: Settings) -> FileTokenStore:
    return FileTokenStore(settings.onedrive_token_file)


def make_http_client(fake_graph: FakeGraph) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=GRAPH_BASE_URL,
        transport=httpx.MockTransport(fake_graph.handler),
        timeout=10.0,
    )
