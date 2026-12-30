"""Microsoft Graph / OneDrive adapter (Phase 0 PoC).

Scope of this PoC — prove these work against a real personal OneDrive:
- OAuth authorization-code flow + refresh-token exchange (owner only)
- Read / write / list files and folders under the data root
- ``eTag`` conditional writes (``If-Match``) and 412 conflict surfacing
- Delta query feed

This module is deliberately dependency-injectable: tests pass an
``httpx.AsyncClient`` backed by ``httpx.MockTransport``, so the whole
adapter can be verified without touching the real OneDrive.
"""

from __future__ import annotations

import asyncio
import json
import math
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, TypeVar
from urllib.parse import quote

import httpx

from ng_den.request_timing import (
    elapsed_ms,
    record_graph_download,
    record_graph_metadata,
    record_onedrive_token_stage,
    record_onedrive_token_wait,
)
from ng_den.secret_versions import add_secret_version

GRAPH_BASE_URL = "https://graph.microsoft.com/v1.0"
SIMPLE_UPLOAD_LIMIT = 4 * 1024 * 1024
UPLOAD_CHUNK_SIZE = 10 * 320 * 1024  # must be a multiple of 320 KiB
NOT_CONNECTED = "OneDrive is not connected yet. Visit /api/v1/auth/onedrive/login first."

T = TypeVar("T")


class OneDriveError(RuntimeError):
    """A Graph API call failed."""

    def __init__(self, status_code: int, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class ConflictError(OneDriveError):
    """HTTP 412 — the ``If-Match`` eTag no longer matches the stored file."""


class NotAuthorizedError(OneDriveError):
    """No refresh token has been stored yet (owner has not logged in)."""


# Repeating the same request cannot fix these.
_PERMANENT_STATUSES = frozenset({400, 403, 405, 406, 411, 413, 414, 415, 416, 422, 507})


def is_retryable_error(exc: Exception) -> bool:
    """True when the same Graph call may succeed later without any change."""
    if isinstance(exc, NotAuthorizedError):
        return False
    if isinstance(exc, OneDriveError):
        return exc.status_code not in _PERMANENT_STATUSES
    return isinstance(exc, httpx.RequestError)


@dataclass(frozen=True)
class DriveItem:
    id: str
    name: str
    e_tag: str | None
    size: int | None
    is_folder: bool
    modified_at: str | None = None

    @classmethod
    def from_graph(cls, data: dict) -> "DriveItem":
        return cls(
            id=data.get("id", ""),
            name=data.get("name", ""),
            e_tag=data.get("eTag"),
            size=data.get("size"),
            is_folder="folder" in data,
            modified_at=(data.get("lastModifiedDateTime") or {}).get("dateTime")
            if isinstance(data.get("lastModifiedDateTime"), dict)
            else data.get("lastModifiedDateTime"),
        )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "eTag": self.e_tag,
            "size": self.size,
            "isFolder": self.is_folder,
            "modifiedAt": self.modified_at,
        }


@dataclass(frozen=True)
class StoredRefreshToken:
    token: str
    # Unix time the token was stored; None when unknown.
    saved_at: float | None = None

    def __repr__(self) -> str:
        return f"StoredRefreshToken(saved_at={self.saved_at!r})"


def _stored_token(data: Any) -> StoredRefreshToken | None:
    if not isinstance(data, dict):
        return None
    token = data.get("refresh_token")
    if not isinstance(token, str) or not token:
        return None
    saved_at = data.get("saved_at")
    if isinstance(saved_at, bool) or not isinstance(saved_at, (int, float)) or not math.isfinite(saved_at):
        saved_at = None
    return StoredRefreshToken(token, None if saved_at is None else float(saved_at))


def _token_payload(refresh_token: str | None) -> dict[str, Any]:
    # Older backends read only "refresh_token" and ignore "saved_at".
    if refresh_token is None:
        return {"refresh_token": None}
    return {"refresh_token": refresh_token, "saved_at": int(time.time())}


class TokenStore(Protocol):
    """Persistence interface for the owner's OneDrive refresh token.

    A store may also offer ``load_stored_token()`` to report when the token
    was saved. Without it every rotation is saved.
    """

    def load_refresh_token(self) -> str | None: ...
    def save_refresh_token(self, refresh_token: str) -> None: ...
    def clear(self) -> None: ...

    @property
    def has_token(self) -> bool: ...


class FileTokenStore:
    """Persists the refresh token to a local JSON file (local dev only)."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def load_refresh_token(self) -> str | None:
        stored = self.load_stored_token()
        return stored.token if stored else None

    def load_stored_token(self) -> StoredRefreshToken | None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return None
        return _stored_token(data)

    def save_refresh_token(self, refresh_token: str) -> None:
        self.path.write_text(
            json.dumps(_token_payload(refresh_token), indent=2),
            encoding="utf-8",
        )

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)

    @property
    def has_token(self) -> bool:
        return self.load_refresh_token() is not None


class SecretManagerTokenStore:
    """Persists the refresh token in Google Cloud Secret Manager.

    Each ``save_refresh_token`` call adds a new secret version so rotated
    Microsoft refresh tokens survive Cloud Run restarts and redeploys.
    After a successful write, older versions are destroyed and only the
    newest remains (see ``ng_den.secret_versions``). Microsoft keeps an older
    refresh token valid, so another instance that already read one can finish.
    The Cloud Run service account needs, on this one secret only:
    - ``roles/secretmanager.secretAccessor`` (read ``versions/latest``)
    - ``roles/secretmanager.secretVersionAdder`` (write new version on rotation)
    - ``roles/secretmanager.secretVersionManager`` (list and destroy old versions)
    """

    # Calls go over the network, so async callers run them in a thread.
    blocking_io = True

    def __init__(
        self,
        project_id: str,
        secret_id: str,
        *,
        client: Any | None = None,
    ) -> None:
        if not project_id:
            raise ValueError("GCP_PROJECT_ID must be set when ONEDRIVE_TOKEN_STORE=secret_manager")
        if not secret_id:
            raise ValueError("GCP_REFRESH_TOKEN_SECRET_ID must be set")
        self.project_id = project_id
        self.secret_id = secret_id
        self._client = client

    @property
    def _sm_client(self) -> Any:
        if self._client is None:
            from google.cloud import secretmanager

            self._client = secretmanager.SecretManagerServiceClient()
        return self._client

    @property
    def secret_parent(self) -> str:
        return f"projects/{self.project_id}/secrets/{self.secret_id}"

    @property
    def latest_version_name(self) -> str:
        return f"{self.secret_parent}/versions/latest"

    def load_refresh_token(self) -> str | None:
        stored = self.load_stored_token()
        return stored.token if stored else None

    def load_stored_token(self) -> StoredRefreshToken | None:
        from google.api_core.exceptions import NotFound

        try:
            response = self._sm_client.access_secret_version(
                request={"name": self.latest_version_name}
            )
        except NotFound:
            return None
        raw = response.payload.data.decode("utf-8").strip()
        if not raw:
            return None
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            # Also accept a raw refresh-token string seeded manually in Secret Manager.
            return StoredRefreshToken(raw)
        return _stored_token(data)

    def save_refresh_token(self, refresh_token: str) -> None:
        self._add_version(refresh_token)

    def clear(self) -> None:
        # Secret Manager rejects empty payloads; write an explicit null marker.
        self._add_version(None)

    def _add_version(self, refresh_token: str | None) -> None:
        payload = json.dumps(_token_payload(refresh_token)).encode("utf-8")
        add_secret_version(self._sm_client, self.secret_parent, payload)

    @property
    def has_token(self) -> bool:
        return self.load_refresh_token() is not None


class MicrosoftAuthService:
    """Owner-only OAuth 2.0 authorization-code flow against Entra ID."""

    def __init__(self, settings, token_store: TokenStore, http_client: httpx.AsyncClient) -> None:
        self.settings = settings
        self.token_store = token_store
        self.http = http_client
        self._state: str | None = None
        self._access_token: str | None = None
        self._access_token_expires_at: float = 0.0
        self._refreshing: asyncio.Task[str] | None = None
        self._store_lock = asyncio.Lock()
        # Bumped by sign-in and disconnect, so an older refresh cannot undo them.
        self._generation = 0

    @property
    def token_endpoint(self) -> str:
        return f"{self.settings.authority}/oauth2/v2.0/token"

    def create_authorize_url(self) -> str:
        self._state = secrets.token_urlsafe(16)
        params = {
            "client_id": self.settings.ms_client_id,
            "response_type": "code",
            "redirect_uri": self.settings.ms_redirect_uri,
            "response_mode": "query",
            "scope": " ".join(self.settings.scope_list),
            "state": self._state,
        }
        query = "&".join(f"{k}={quote(v, safe='')}" for k, v in params.items())
        return f"{self.settings.authority}/oauth2/v2.0/authorize?{query}"

    def verify_state(self, state: str | None) -> bool:
        return self._state is not None and state is not None and secrets.compare_digest(state, self._state)

    async def _token_request(self, form: dict[str, str]) -> dict:
        response = await self.http.post(self.token_endpoint, data=form)
        if response.status_code >= 400:
            raise OneDriveError(
                response.status_code,
                f"Token request failed: {response.text[:300]}",
            )
        return response.json()

    def _cache_access_token(self, data: dict) -> str:
        access_token = data["access_token"]
        self._access_token = access_token
        # Refresh a little early to avoid racing the expiry.
        self._access_token_expires_at = time.time() + int(data.get("expires_in", 3600)) - 60
        return access_token

    async def exchange_code(self, code: str) -> dict:
        data = await self._token_request(
            {
                "client_id": self.settings.ms_client_id,
                "client_secret": self.settings.ms_client_secret,
                "code": code,
                "redirect_uri": self.settings.ms_redirect_uri,
                "grant_type": "authorization_code",
                "scope": " ".join(self.settings.scope_list),
            }
        )
        refresh_token = data.get("refresh_token")
        async with self._store_lock:
            if refresh_token:
                await self._store_call(self.token_store.save_refresh_token, refresh_token)
            self._supersede_refresh()
            self._cache_access_token(data)
        return {"connected": True, "hasRefreshToken": bool(refresh_token)}

    async def disconnect(self) -> None:
        async with self._store_lock:
            await self._store_call(self.token_store.clear)
            self._supersede_refresh()
            self._access_token = None

    def _supersede_refresh(self) -> None:
        self._generation += 1
        self._refreshing = None

    async def get_access_token(self) -> str:
        if self._access_token and time.time() < self._access_token_expires_at:
            return self._access_token
        started = time.perf_counter()
        loop = asyncio.get_running_loop()
        task = self._refreshing
        # Concurrent callers share one refresh, including its failure.
        if task is None or task.done() or task.get_loop() is not loop:
            task = loop.create_task(self._refresh_access_token())
            task.add_done_callback(self._refresh_done)
            self._refreshing = task
        try:
            # Shielded: one cancelled caller must not cancel the others.
            return await asyncio.shield(task)
        finally:
            record_onedrive_token_wait(elapsed_ms(started))

    def _refresh_done(self, task: asyncio.Task[str]) -> None:
        if self._refreshing is task:
            self._refreshing = None
        if not task.cancelled():
            task.exception()  # Mark retrieved even if every caller left.

    async def _refresh_access_token(self) -> str:
        generation = self._generation
        started = time.perf_counter()
        try:
            stored = await self._store_call(self._load_stored_token)
        finally:
            record_onedrive_token_stage("load", elapsed_ms(started))
        if stored is None:
            raise NotAuthorizedError(401, NOT_CONNECTED)

        started = time.perf_counter()
        try:
            data = await self._token_request(
                {
                    "client_id": self.settings.ms_client_id,
                    "client_secret": self.settings.ms_client_secret,
                    "refresh_token": stored.token,
                    "grant_type": "refresh_token",
                    "scope": " ".join(self.settings.scope_list),
                }
            )
        finally:
            record_onedrive_token_stage("exchange", elapsed_ms(started))

        async with self._store_lock:
            if generation != self._generation:
                if self._access_token and time.time() < self._access_token_expires_at:
                    return self._access_token
                raise NotAuthorizedError(401, NOT_CONNECTED)
            rotated = data.get("refresh_token")
            if rotated and self._rotation_due(stored):
                started = time.perf_counter()
                try:
                    await self._store_call(self.token_store.save_refresh_token, rotated)
                finally:
                    record_onedrive_token_stage("save", elapsed_ms(started))
            return self._cache_access_token(data)

    def _rotation_due(self, stored: StoredRefreshToken) -> bool:
        """Microsoft issues a new refresh token on every use but keeps the old one valid."""
        interval = float(getattr(self.settings, "onedrive_token_rotate_sec", 0) or 0)
        if interval <= 0 or stored.saved_at is None:
            return True
        age = time.time() - stored.saved_at
        return age < 0 or age >= interval

    def _load_stored_token(self) -> StoredRefreshToken | None:
        load = getattr(self.token_store, "load_stored_token", None)
        if load is not None:
            return load()
        token = self.token_store.load_refresh_token()
        return StoredRefreshToken(token) if token else None

    async def _store_call(self, call: Callable[..., T], *args: Any) -> T:
        if getattr(self.token_store, "blocking_io", False):
            return await asyncio.to_thread(call, *args)
        return call(*args)


def _graph_path(path: str) -> str:
    """Encode a rooted OneDrive path for ``/me/drive/root:{path}:`` addressing."""
    if not path.startswith("/"):
        path = "/" + path
    return quote(path, safe="/")


def _graph_item_id(item_id: str) -> str:
    """Encode a Drive item id for ``/me/drive/items/{id}`` addressing."""
    return quote(item_id, safe="")


class OneDriveAdapter:
    """Thin async wrapper over the subset of Graph used by the PoC."""

    def __init__(self, auth: MicrosoftAuthService, http_client: httpx.AsyncClient) -> None:
        self.auth = auth
        self.http = http_client

    async def _request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        content: bytes | str | None = None,
        json_body: dict | None = None,
        follow_redirects: bool = False,
    ) -> httpx.Response:
        token = await self.auth.get_access_token()
        merged = {"Authorization": f"Bearer {token}", **(headers or {})}
        response = await self.http.request(
            method,
            url,
            headers=merged,
            content=content,
            json=json_body,
            follow_redirects=follow_redirects,
        )
        if response.status_code == 412:
            raise ConflictError(412, "eTag conflict (If-Match precondition failed). Re-read and retry.")
        if response.status_code >= 400:
            code = None
            try:
                code = response.json().get("error", {}).get("code")
            except ValueError:
                pass
            raise OneDriveError(
                response.status_code,
                f"Graph {method} {url} failed ({response.status_code}): {response.text[:300]}",
                code=code,
            )
        return response

    # -- identity / drive -------------------------------------------------
    async def get_me(self) -> dict:
        response = await self._request("GET", "/me")
        data = response.json()
        return {
            "displayName": data.get("displayName"),
            "userPrincipalName": data.get("userPrincipalName"),
            "id": data.get("id"),
        }

    async def get_drive(self) -> dict:
        response = await self._request("GET", "/me/drive")
        data = response.json()
        quota = data.get("quota") or {}
        return {
            "id": data.get("id"),
            "name": data.get("name"),
            "quota": {
                "total": quota.get("total"),
                "used": quota.get("used"),
                "remaining": quota.get("remaining"),
            },
        }

    # -- items ------------------------------------------------------------
    async def get_item_by_path(self, path: str) -> DriveItem:
        started = time.perf_counter()
        try:
            response = await self._request("GET", f"/me/drive/root:{_graph_path(path)}:")
            return DriveItem.from_graph(response.json())
        finally:
            record_graph_metadata(elapsed_ms(started))

    async def get_item_by_id(self, item_id: str) -> DriveItem:
        started = time.perf_counter()
        try:
            response = await self._request("GET", f"/me/drive/items/{_graph_item_id(item_id)}")
            return DriveItem.from_graph(response.json())
        finally:
            record_graph_metadata(elapsed_ms(started))

    async def list_children(self, path: str = "/") -> list[DriveItem]:
        items: list[DriveItem] = []
        url: str | None = f"/me/drive/root:{_graph_path(path)}:/children"
        while url:
            response = await self._request("GET", url)
            data = response.json()
            items.extend(DriveItem.from_graph(item) for item in data.get("value", []))
            url = data.get("@odata.nextLink")
        return items

    async def ensure_folder_path(self, path: str) -> DriveItem:
        """Create every missing folder along ``path`` and return the leaf folder."""
        parts = [part for part in path.strip("/").split("/") if part]
        current = ""
        item: DriveItem | None = None
        for part in parts:
            current = f"{current}/{part}"
            item = await self.ensure_folder(current)
        if item is None:
            raise OneDriveError(400, "folder path is empty")
        return item

    async def ensure_folder(self, path: str) -> DriveItem:
        """Create ``path`` (single level) if missing; return the folder item."""
        try:
            return await self.get_item_by_path(path)
        except OneDriveError as exc:
            if exc.status_code != 404:
                raise
        parent, _, name = path.rstrip("/").rpartition("/")
        parent = parent or "/"
        try:
            response = await self._request(
                "POST",
                f"/me/drive/root:{_graph_path(parent)}:/children",
                json_body={
                    "name": name,
                    "folder": {},
                    "@microsoft.graph.conflictBehavior": "fail",
                },
            )
        except OneDriveError as exc:
            # Lost a race with another creator — the folder now exists.
            if exc.code == "nameAlreadyExists":
                return await self.get_item_by_path(path)
            raise
        return DriveItem.from_graph(response.json())

    async def upload_text(
        self, path: str, content: str | bytes, *, if_match: str | None = None
    ) -> DriveItem:
        headers = {"Content-Type": "text/plain; charset=utf-8"}
        if if_match:
            headers["If-Match"] = if_match
        body = content.encode("utf-8") if isinstance(content, str) else content
        response = await self._request(
            "PUT", f"/me/drive/root:{_graph_path(path)}:/content", headers=headers, content=body
        )
        data = response.json() if response.content else {}
        return DriveItem.from_graph(data)

    async def upload_new_file(self, path: str, data: bytes, content_type: str) -> DriveItem:
        """Create a file that must not exist yet (409 ``nameAlreadyExists`` otherwise).

        Graph's simple upload is limited to 4 MB; larger files use an upload session.
        """
        if len(data) <= SIMPLE_UPLOAD_LIMIT:
            response = await self._request(
                "PUT",
                f"/me/drive/root:{_graph_path(path)}:/content?@microsoft.graph.conflictBehavior=fail",
                headers={"Content-Type": content_type},
                content=data,
            )
            return DriveItem.from_graph(response.json())

        session = await self._request(
            "POST",
            f"/me/drive/root:{_graph_path(path)}:/createUploadSession",
            json_body={"item": {"@microsoft.graph.conflictBehavior": "fail"}},
        )
        upload_url = session.json()["uploadUrl"]
        total = len(data)
        result: dict = {}
        for start in range(0, total, UPLOAD_CHUNK_SIZE):
            chunk = data[start : start + UPLOAD_CHUNK_SIZE]
            end = start + len(chunk) - 1
            # The upload URL is pre-authenticated; it must not carry the bearer token.
            response = await self.http.put(
                upload_url,
                content=chunk,
                headers={"Content-Range": f"bytes {start}-{end}/{total}"},
            )
            if response.status_code >= 400:
                raise OneDriveError(response.status_code, f"Upload session chunk failed ({response.status_code})")
            if response.status_code in (200, 201):
                result = response.json()
        return DriveItem.from_graph(result)

    async def delete_item(self, path: str) -> None:
        await self._request("DELETE", f"/me/drive/root:{_graph_path(path)}:")

    async def download_bytes(self, path: str) -> bytes:
        # Graph answers content downloads with a 302 redirect to a
        # pre-authenticated download URL, so redirects must be followed
        # (httpx strips the Authorization header on cross-host redirects).
        started = time.perf_counter()
        byte_count = 0
        try:
            response = await self._request(
                "GET", f"/me/drive/root:{_graph_path(path)}:/content", follow_redirects=True
            )
            byte_count = len(response.content)
            return response.content
        finally:
            record_graph_download(elapsed_ms(started), byte_count)

    async def download_bytes_by_id(self, item_id: str) -> bytes:
        # Same redirect behavior as path downloads: Graph content is a 302
        # to a pre-authenticated URL.
        started = time.perf_counter()
        byte_count = 0
        try:
            response = await self._request(
                "GET",
                f"/me/drive/items/{_graph_item_id(item_id)}/content",
                follow_redirects=True,
            )
            byte_count = len(response.content)
            return response.content
        finally:
            record_graph_download(elapsed_ms(started), byte_count)

    async def download_text(self, path: str) -> str:
        return (await self.download_bytes(path)).decode("utf-8")

    async def download_text_by_id(self, item_id: str) -> str:
        return (await self.download_bytes_by_id(item_id)).decode("utf-8")

    async def delta(self, path: str = "/", *, link: str | None = None) -> dict:
        """Return one page of the delta feed plus continuation links.

        Pass ``link`` to follow a stored ``@odata.nextLink`` or ``@odata.deltaLink``.
        """
        if link:
            url = link
        elif path == "/":
            url = "/me/drive/root/delta"
        else:
            url = f"/me/drive/root:{_graph_path(path)}:/delta"
        response = await self._request("GET", url)
        data = response.json()
        items = []
        for raw in data.get("value", []):
            item = DriveItem.from_graph(raw).to_dict()
            item["deleted"] = "deleted" in raw
            items.append(item)
        return {
            "items": items,
            "nextLink": data.get("@odata.nextLink"),
            "deltaLink": data.get("@odata.deltaLink"),
        }
