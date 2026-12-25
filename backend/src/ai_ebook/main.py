"""AI-E-Book backend — Phase 0 PoC entry point.

Run locally (from ``backend/``)::

    uv run uvicorn ai_ebook.main:app --port 8000

Then open http://localhost:8000/api/v1/auth/onedrive/login in a browser
to connect the owner's OneDrive, and use the ``/api/v1/onedrive/*``
endpoints as a Postman-style smoke test surface.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from ai_ebook.agents import AgentRegistrySource, CachedAgentRegistry, OneDriveAgentRegistryStore
from ai_ebook.config import Settings
from ai_ebook.ingest_gateway import SlidingWindowRateLimiter, build_ingest_router
from ai_ebook.onedrive import (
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

# Folders created under ONEDRIVE_ROOT by the ensure-structure PoC endpoint.
# Mirrors the layout in App開發構想.md §4.1 (plus a _poc scratch folder).
ROOT_SUBFOLDERS = ["Inbox", "Content", "Catalog", "UserData", "System", "_poc"]


class PocFileWrite(BaseModel):
    name: str
    content: str
    ifMatch: str | None = None


def _require_configured(settings: Settings) -> None:
    if not settings.is_configured:
        raise HTTPException(
            status_code=503,
            detail="MS_CLIENT_ID / MS_CLIENT_SECRET are not set in backend/.env",
        )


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
) -> FastAPI:
    settings = settings or Settings()
    own_client = http_client is None
    client = http_client or httpx.AsyncClient(base_url=GRAPH_BASE_URL, timeout=60.0)

    store = token_store or build_token_store(settings)
    auth = MicrosoftAuthService(settings, store, client)
    adapter = OneDriveAdapter(auth, client)
    registry_source = agent_registry_source or OneDriveAgentRegistryStore(adapter, settings.normalized_root)
    cached_registry = CachedAgentRegistry(registry_source, ttl=settings.ingest_registry_ttl_sec)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            if own_client:
                await client.aclose()

    app = FastAPI(title="AI-E-Book Backend", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.auth = auth
    app.state.adapter = adapter
    app.state.token_store = store
    app.state.agent_registry = cached_registry

    # -- health -----------------------------------------------------------
    @app.get("/health")
    async def health() -> dict:
        return {
            "status": "ok",
            "service": "ai-e-book-backend",
            "mode": settings.app_mode,
        }

    # -- hardened Ingestion Gateway (always mounted) ----------------------
    app.include_router(
        build_ingest_router(adapter, cached_registry, settings, rate_limiter=rate_limiter)
    )

    if settings.app_mode == "ingest":
        return app

    # -- owner OneDrive OAuth --------------------------------------------
    @app.get("/api/v1/auth/onedrive/login-url")
    async def login_url() -> dict:
        _require_configured(settings)
        return {"authorizeUrl": auth.create_authorize_url()}

    @app.get("/api/v1/auth/onedrive/login")
    async def login() -> RedirectResponse:
        _require_configured(settings)
        return RedirectResponse(auth.create_authorize_url(), status_code=307)

    @app.get("/api/v1/auth/onedrive/callback")
    async def callback(
        code: str | None = None,
        state: str | None = None,
        error: str | None = None,
        error_description: str | None = None,
    ) -> dict:
        if error:
            raise HTTPException(status_code=400, detail=f"{error}: {error_description or ''}".strip())
        if not code:
            raise HTTPException(status_code=400, detail="Missing authorization code")
        if auth._state is not None and not auth.verify_state(state):
            raise HTTPException(status_code=400, detail="Invalid OAuth state")
        _require_configured(settings)
        try:
            return await auth.exchange_code(code)
        except OneDriveError as exc:
            raise _graph_error(exc) from exc

    @app.post("/api/v1/auth/onedrive/disconnect")
    async def disconnect() -> dict:
        store.clear()
        auth._access_token = None
        return {"connected": False}

    # -- OneDrive PoC surface --------------------------------------------
    @app.get("/api/v1/onedrive/status")
    async def status() -> dict:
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

    @app.post("/api/v1/onedrive/ensure-structure")
    async def ensure_structure() -> dict:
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
    async def list_items(path: str = Query(default="/AI-E-Book")) -> dict:
        _require_configured(settings)
        try:
            items = await adapter.list_children(path)
        except OneDriveError as exc:
            raise _graph_error(exc) from exc
        return {"path": path, "items": [item.to_dict() for item in items]}

    @app.put("/api/v1/onedrive/poc-file")
    async def write_poc_file(body: PocFileWrite) -> dict:
        """Write a text file under ``{root}/_poc/`` (PoC scratch area only)."""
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
    async def read_poc_file(name: str = Query(min_length=1)) -> dict:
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
    async def delta(path: str = Query(default="/")) -> dict:
        _require_configured(settings)
        try:
            return await adapter.delta(path)
        except OneDriveError as exc:
            raise _graph_error(exc) from exc

    return app


app = create_app()


def run() -> None:
    import uvicorn

    uvicorn.run("ai_ebook.main:app", host="127.0.0.1", port=8000, reload=False)


if __name__ == "__main__":
    run()
