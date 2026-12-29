"""ng-den backend — Phase 0 PoC entry point.

Run locally (from ``backend/``)::

    uv run uvicorn ng_den.main:app --port 8000

Owner OneDrive / OAuth / inbox-sync routes require ``OWNER_API_KEY``
(``X-Owner-Key`` or ``Authorization: Bearer``). A family member JWT is
not accepted. inbox-sync also accepts the OIDC token of the configured
Cloud Tasks service account. PoC smoke-test routes stay off unless ``ENABLE_POC_ROUTES``
is true, and still require the owner key.

Full-mode reader CORS is an explicit allowlist from ``CORS_ALLOWED_ORIGINS``.
Wildcard origins are ignored. Ingest mode does not add CORS.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import time
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import parse_qsl

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel

from ng_den.agents import AgentRegistrySource, CachedAgentRegistry, OneDriveAgentRegistryStore
from ng_den.archive_lock import ArchiveLockLostError
from ng_den.archive_tasks import (
    AcceptedUpload,
    ArchiveTaskQueue,
    ArchiveTaskVerifier,
    ArchiveTrigger,
    run_archive_task,
)
from ng_den.config import Settings
from ng_den.family_api import IpRateLimiter, WriteRateLimiter, build_family_router
from ng_den.family_auth import RefreshSessionStore
from ng_den.inbox_sync import ArchiveAfterIngest, InboxSync, watch_inbox
from ng_den.ingest_gateway import SlidingWindowRateLimiter, build_ingest_router
from ng_den.interactions import InteractionService
from ng_den.library import LibraryService
from ng_den.members import MemberStore
from ng_den.onedrive import (
    GRAPH_BASE_URL,
    ConflictError,
    FileTokenStore,
    MicrosoftAuthService,
    NotAuthorizedError,
    OneDriveAdapter,
    OneDriveError,
    SecretManagerTokenStore,
    TokenStore,
)
from ng_den.request_timing import (
    RequestTiming,
    bind_timing,
    elapsed_ms,
    emit_timing_line,
    extract_request_fields,
    reset_timing,
    should_time_request,
)

# Folders created under ONEDRIVE_ROOT by the ensure-structure PoC endpoint.
# Mirrors the layout in App開發構想.md §4.1 (plus a _poc scratch folder).
ROOT_SUBFOLDERS = ["Inbox", "Content", "Catalog", "UserData", "System", "_poc"]


class PocFileWrite(BaseModel):
    name: str
    content: str
    ifMatch: str | None = None


OWNER_KEY_HEADER = "x-owner-key"
OWNER_AUTH_REQUIRED = "需要擁有者授權"
OWNER_AUTH_UNCONFIGURED = "Owner authorization is not configured"

# Reader frontend uses Bearer tokens plus JSON and Idempotency-Key.
# Allow credentials with an explicit origin list; never "*".
READER_CORS_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
READER_CORS_HEADERS = [
    "Accept",
    "Authorization",
    "Content-Type",
    "Idempotency-Key",
    "If-None-Match",
    "If-Match",
]


def _keys_match(provided: str, expected: str) -> bool:
    return hmac.compare_digest(
        hashlib.sha256(provided.encode("utf-8")).digest(),
        hashlib.sha256(expected.encode("utf-8")).digest(),
    )


def _owner_credential(request: Request) -> str | None:
    header_key = request.headers.get(OWNER_KEY_HEADER)
    if header_key and header_key.strip():
        return header_key.strip()
    authorization = request.headers.get("authorization")
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def _require_owner(settings: Settings, request: Request) -> None:
    expected = settings.owner_api_key
    if not expected:
        raise HTTPException(status_code=503, detail=OWNER_AUTH_UNCONFIGURED)
    provided = _owner_credential(request)
    if provided is None or not _keys_match(provided, expected):
        raise HTTPException(status_code=401, detail=OWNER_AUTH_REQUIRED)


def _require_configured(settings: Settings) -> None:
    if not settings.is_configured:
        raise HTTPException(
            status_code=503,
            detail="MS_CLIENT_ID / MS_CLIENT_SECRET are not set in backend/.env",
        )


class RequestTimingMiddleware:
    """ASGI middleware so stage timers share the request contextvar."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or not should_time_request(scope.get("method", ""), scope.get("path", "")):
            await self.app(scope, receive, send)
            return
        query = dict(_query_pairs(scope.get("query_string") or b""))
        fields = extract_request_fields(scope.get("method", ""), scope.get("path", ""), query.get("order"))
        timing = RequestTiming(
            method=scope.get("method", ""),
            path=scope.get("path", ""),
            content_id=fields["content_id"],
            variant=fields["variant"],
            order=fields["order"],
        )
        token = bind_timing(timing)
        started = time.perf_counter()
        status_holder = {"status": 500}

        async def send_wrapper(message):
            if message.get("type") == "http.response.start":
                status_holder["status"] = message.get("status")
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
            timing.status = status_holder["status"]
        except Exception:
            timing.status = status_holder["status"] if status_holder["status"] != 500 else 500
            raise
        finally:
            timing.total_ms = elapsed_ms(started)
            emit_timing_line(timing)
            reset_timing(token)


def _query_pairs(raw: bytes) -> list[tuple[str, str]]:
    return parse_qsl(raw.decode("latin-1"), keep_blank_values=True)


def _graph_error(exc: OneDriveError) -> HTTPException:
    if isinstance(exc, ConflictError):
        return HTTPException(status_code=412, detail=exc.message)
    if isinstance(exc, NotAuthorizedError):
        return HTTPException(status_code=401, detail=exc.message)
    return HTTPException(status_code=502, detail=exc.message)


def build_token_store(settings: Settings) -> TokenStore:
    if settings.onedrive_token_store == "secret_manager":
        return SecretManagerTokenStore(
            project_id=settings.gcp_project_id,
            secret_id=settings.gcp_refresh_token_secret_id,
        )
    return FileTokenStore(settings.onedrive_token_file)


def create_app(
    settings: Settings | None = None,
    *,
    http_client: httpx.AsyncClient | None = None,
    token_store: TokenStore | None = None,
    agent_registry_source: AgentRegistrySource | None = None,
    rate_limiter: SlidingWindowRateLimiter | None = None,
    login_ip_limiter: IpRateLimiter | None = None,
    interaction_write_limiter: WriteRateLimiter | None = None,
    archive_task_queue: ArchiveTaskQueue | None = None,
    archive_task_verifier: ArchiveTaskVerifier | None = None,
) -> FastAPI:
    settings = settings or Settings()
    own_client = http_client is None
    client = http_client or httpx.AsyncClient(base_url=GRAPH_BASE_URL, timeout=60.0)

    store = token_store or build_token_store(settings)
    auth = MicrosoftAuthService(settings, store, client)
    adapter = OneDriveAdapter(auth, client)
    registry_source = agent_registry_source or OneDriveAgentRegistryStore(adapter, settings.normalized_root)
    cached_registry = CachedAgentRegistry(registry_source, ttl=settings.ingest_registry_ttl_sec)
    inbox_sync = InboxSync(
        adapter,
        settings.normalized_root,
        min_age_seconds=settings.archive_min_age_sec,
    )
    member_store = MemberStore(
        adapter, settings.normalized_root, cache_ttl=settings.member_cache_ttl_sec
    )
    library = LibraryService(
        adapter, settings.normalized_root, cache_ttl=settings.catalog_cache_ttl_sec
    )
    interactions = InteractionService(
        adapter,
        library,
        settings.normalized_root,
        summary_cache_ttl=settings.interaction_summary_cache_ttl_sec,
    )
    refresh_sessions = RefreshSessionStore(adapter, settings.normalized_root)

    archive_after_ingest = ArchiveAfterIngest(inbox_sync)

    archive_trigger: ArchiveTrigger | None = None
    if settings.archive_tasks_configured:
        archive_trigger = ArchiveTrigger(
            adapter,
            archive_task_queue
            or ArchiveTaskQueue(
                client,
                queue=settings.archive_tasks_queue,
                url=settings.archive_tasks_url,
                service_account=settings.archive_tasks_service_account,
                audience=settings.archive_tasks_token_audience,
            ),
        )
        archive_task_verifier = archive_task_verifier or ArchiveTaskVerifier(
            audience=settings.archive_tasks_token_audience,
            service_account=settings.archive_tasks_service_account,
        )

    async def archive_accepted_upload(upload: AcceptedUpload) -> None:
        if archive_trigger is not None:
            await archive_trigger.upload_accepted(upload)
            return
        if not settings.archive_after_ingest:
            return
        if not settings.is_configured or not store.has_token:
            return
        archive_after_ingest.kick()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        stop = asyncio.Event()
        watch_task: asyncio.Task[None] | None = None
        if (
            not settings.archive_tasks_configured
            and settings.archive_watch_enabled
            and settings.archive_watch_interval_sec > 0
            and settings.is_configured
        ):
            watch_task = asyncio.create_task(
                watch_inbox(
                    inbox_sync,
                    settings.archive_watch_interval_sec,
                    stop,
                    ready=lambda: store.has_token,
                ),
                name="inbox-watch",
            )
        try:
            yield
        finally:
            stop.set()
            await archive_after_ingest.aclose()
            if watch_task is not None:
                watch_task.cancel()
                try:
                    await watch_task
                except asyncio.CancelledError:
                    pass
            if own_client:
                await client.aclose()

    # Public ingest must not advertise its route list to anonymous callers.
    docs_enabled = settings.app_mode != "ingest"
    app = FastAPI(
        title="ng-den Backend",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )
    app.state.settings = settings
    app.state.auth = auth
    app.state.adapter = adapter
    app.state.token_store = store
    app.state.agent_registry = cached_registry
    app.state.inbox_sync = inbox_sync
    app.state.members = member_store
    app.state.library = library
    app.state.interactions = interactions

    if settings.app_mode != "ingest":
        app.add_middleware(RequestTimingMiddleware)

    cors_origins = settings.cors_origin_list
    if settings.app_mode != "ingest" and cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cors_origins,
            allow_credentials=True,
            allow_methods=READER_CORS_METHODS,
            allow_headers=READER_CORS_HEADERS,
        )

    # -- health -----------------------------------------------------------
    @app.get("/health")
    async def health() -> dict:
        return {
            "status": "ok",
            "service": "ng-den-backend",
            "mode": settings.app_mode,
        }

    # -- hardened Ingestion Gateway (always mounted) ----------------------
    app.include_router(
        build_ingest_router(
            adapter,
            cached_registry,
            settings,
            rate_limiter=rate_limiter,
            on_accepted=archive_accepted_upload,
        )
    )

    if settings.app_mode == "ingest":
        return app

    app.include_router(
        build_family_router(
            settings,
            member_store,
            library,
            interactions,
            refresh_sessions,
            login_ip_limiter=login_ip_limiter,
            write_limiter=interaction_write_limiter,
        )
    )

    # -- owner OneDrive OAuth --------------------------------------------
    @app.get("/api/v1/auth/onedrive/login-url")
    async def login_url(request: Request) -> dict:
        _require_owner(settings, request)
        _require_configured(settings)
        return {"authorizeUrl": auth.create_authorize_url()}

    @app.get("/api/v1/auth/onedrive/login")
    async def login(request: Request) -> RedirectResponse:
        _require_owner(settings, request)
        _require_configured(settings)
        return RedirectResponse(auth.create_authorize_url(), status_code=307)

    @app.get("/api/v1/auth/onedrive/callback")
    async def callback(
        code: str | None = None,
        state: str | None = None,
        error: str | None = None,
        error_description: str | None = None,
    ) -> dict:
        # Microsoft redirects the browser here, so the owner key cannot be sent.
        # Only a flow started by an owner-authenticated login-url/login is accepted.
        if error:
            raise HTTPException(status_code=400, detail=f"{error}: {error_description or ''}".strip())
        if not code:
            raise HTTPException(status_code=400, detail="Missing authorization code")
        if not auth.verify_state(state):
            raise HTTPException(status_code=400, detail="Invalid OAuth state")
        _require_configured(settings)
        try:
            return await auth.exchange_code(code)
        except OneDriveError as exc:
            raise _graph_error(exc) from exc

    @app.post("/api/v1/auth/onedrive/disconnect")
    async def disconnect(request: Request) -> dict:
        _require_owner(settings, request)
        store.clear()
        auth._access_token = None
        return {"connected": False}

    # -- owner OneDrive status / inbox sync -------------------------------
    @app.get("/api/v1/onedrive/status")
    async def status(request: Request) -> dict:
        _require_owner(settings, request)
        base = {
            "configured": settings.is_configured,
            "root": settings.normalized_root,
            "loginUrl": "/api/v1/auth/onedrive/login",
        }
        if not settings.is_configured:
            return {**base, "connected": False, "reason": "not_configured"}
        if not store.has_token:
            return {**base, "connected": False, "reason": "not_authorized"}
        try:
            me = await adapter.get_me()
            drive = await adapter.get_drive()
        except NotAuthorizedError:
            return {**base, "connected": False, "reason": "not_authorized"}
        except OneDriveError as exc:
            raise _graph_error(exc) from exc
        return {**base, "connected": True, "me": me, "drive": drive}

    @app.post("/api/v1/system/inbox-sync")
    async def inbox_sync_now(request: Request) -> Any:
        """Archive ready Inbox items, for the owner or for a Cloud Tasks delivery."""
        if (
            settings.archive_tasks_configured
            and archive_task_verifier is not None
            and await archive_task_verifier.accepts(request.headers.get("authorization"))
        ):
            status_code, body = await run_archive_task(
                inbox_sync,
                budget_seconds=settings.archive_task_budget_sec,
                retry_count=request.headers.get("x-cloudtasks-taskretrycount"),
            )
            return JSONResponse(body, status_code=status_code)
        _require_owner(settings, request)
        _require_configured(settings)
        if not store.has_token:
            raise HTTPException(status_code=401, detail="OneDrive is not connected")
        try:
            result = await inbox_sync.run(trigger="http")
        except OneDriveError as exc:
            raise _graph_error(exc) from exc
        except ArchiveLockLostError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except httpx.RequestError as exc:
            raise HTTPException(status_code=502, detail=f"OneDrive network error: {type(exc).__name__}") from exc
        return result.to_dict()

    # -- OneDrive PoC surface (off unless ENABLE_POC_ROUTES) --------------
    if settings.enable_poc_routes:

        @app.post("/api/v1/onedrive/ensure-structure")
        async def ensure_structure(request: Request) -> dict:
            _require_owner(settings, request)
            _require_configured(settings)
            root = settings.normalized_root
            try:
                created_root = await adapter.ensure_folder(root)
                folders = []
                for name in ROOT_SUBFOLDERS:
                    item = await adapter.ensure_folder(f"{root}/{name}")
                    folders.append(item.to_dict())
            except OneDriveError as exc:
                raise _graph_error(exc) from exc
            return {"root": created_root.to_dict(), "folders": folders}

        @app.get("/api/v1/onedrive/list")
        async def list_items(request: Request, path: str = Query(default="/ng-den")) -> dict:
            _require_owner(settings, request)
            _require_configured(settings)
            try:
                items = await adapter.list_children(path)
            except OneDriveError as exc:
                raise _graph_error(exc) from exc
            return {"path": path, "items": [item.to_dict() for item in items]}

        @app.put("/api/v1/onedrive/poc-file")
        async def write_poc_file(body: PocFileWrite, request: Request) -> dict:
            """Write a text file under ``{root}/_poc/`` (PoC scratch area only)."""
            _require_owner(settings, request)
            _require_configured(settings)
            if "/" in body.name or body.name in ("", ".", ".."):
                raise HTTPException(status_code=400, detail="name must be a plain file name")
            path = f"{settings.normalized_root}/_poc/{body.name}"
            try:
                item = await adapter.upload_text(path, body.content, if_match=body.ifMatch)
            except OneDriveError as exc:
                raise _graph_error(exc) from exc
            return item.to_dict()

        @app.get("/api/v1/onedrive/poc-file")
        async def read_poc_file(request: Request, name: str = Query(min_length=1)) -> dict:
            _require_owner(settings, request)
            _require_configured(settings)
            if "/" in name:
                raise HTTPException(status_code=400, detail="name must be a plain file name")
            path = f"{settings.normalized_root}/_poc/{name}"
            try:
                content = await adapter.download_text(path)
            except OneDriveError as exc:
                raise _graph_error(exc) from exc
            return {"path": path, "content": content}

        @app.get("/api/v1/onedrive/delta")
        async def delta(request: Request, path: str = Query(default="/")) -> dict:
            _require_owner(settings, request)
            _require_configured(settings)
            try:
                return await adapter.delta(path)
            except OneDriveError as exc:
                raise _graph_error(exc) from exc

    return app


app = create_app()


def run() -> None:
    import uvicorn

    uvicorn.run("ng_den.main:app", host="127.0.0.1", port=8000, reload=False)


if __name__ == "__main__":
    run()
