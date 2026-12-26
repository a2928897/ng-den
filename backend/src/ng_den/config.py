"""Application settings (Phase 0 PoC).

Values come from ``backend/.env`` (git-ignored). See ``backend/.env.example``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Microsoft Entra ID app registration (personal account)
    ms_client_id: str = ""
    ms_client_secret: str = ""
    ms_tenant: str = "consumers"  # personal Microsoft accounts only
    ms_redirect_uri: str = "http://localhost:8000/api/v1/auth/onedrive/callback"
    ms_scopes: str = "Files.ReadWrite offline_access User.Read"

    # OneDrive data root inside the owner's OneDrive
    onedrive_root: str = "/ng-den"

    # Refresh token storage backend:
    # - "file": local PoC only (git-ignored JSON file)
    # - "secret_manager": Google Cloud Secret Manager (Cloud Run production)
    onedrive_token_store: Literal["file", "secret_manager"] = "file"
    onedrive_token_file: Path = Path(".onedrive-token.json")
    gcp_project_id: str = ""
    gcp_refresh_token_secret_id: str = ""

    # Service surface:
    # - "full": family reader + ingest + owner routes (local dev / private Cloud Run)
    # - "ingest": /health + /api/v1/ingest/* only (public Ingestion Gateway)
    app_mode: Literal["full", "ingest"] = "full"

    # Owner-only OneDrive / OAuth / inbox-sync credential. Not a family member JWT.
    # Empty means owner routes fail closed (503) until the key is set.
    owner_api_key: str = ""
    # PoC smoke-test routes (list, delta, poc-file, ensure-structure) stay off unless enabled.
    enable_poc_routes: bool = False
    ingest_rate_limit_per_min: int = 30
    ingest_rate_limit_per_hour: int = 200
    ingest_registry_ttl_sec: float = 60.0

    # Automatic Inbox archive (Cloud Run detection).
    # Delta on /Inbox plus a periodic scan. Watch interval 0 disables the loop.
    archive_watch_enabled: bool = True
    archive_watch_interval_sec: float = 60.0
    archive_after_ingest: bool = True
    archive_min_age_sec: float = 15.0

    # Browser origins allowed to call the full-mode reader API (comma-separated).
    # Empty means no cross-origin CORS headers. "*" is ignored; credentials are sent.
    cors_allowed_origins: str = ""

    # Family member login. JWT_SECRET must be set locally or in Secret Manager.
    jwt_secret: str = ""
    jwt_access_ttl_sec: int = 900
    jwt_refresh_ttl_sec: int = 2_592_000
    member_cache_ttl_sec: float = 60.0
    catalog_cache_ttl_sec: float = 60.0
    login_max_failures: int = 5
    login_lock_sec: int = 900
    login_ip_limit_per_min: int = 10
    interaction_write_limit_per_min: int = 30
    interaction_summary_cache_ttl_sec: float = 10.0

    @property
    def is_configured(self) -> bool:
        return bool(self.ms_client_id and self.ms_client_secret)

    @property
    def cors_origin_list(self) -> list[str]:
        origins: list[str] = []
        for part in self.cors_allowed_origins.split(","):
            origin = part.strip().rstrip("/")
            if not origin or origin == "*":
                continue
            if origin not in origins:
                origins.append(origin)
        return origins

    @property
    def normalized_root(self) -> str:
        root = self.onedrive_root or "/ng-den"
        if not root.startswith("/"):
            root = "/" + root
        return root.rstrip("/") or "/"

    @property
    def authority(self) -> str:
        return f"https://login.microsoftonline.com/{self.ms_tenant}"

    @property
    def scope_list(self) -> list[str]:
        return self.ms_scopes.split()
