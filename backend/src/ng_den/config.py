"""Application settings (Phase 0 PoC).

Values come from ``backend/.env`` (git-ignored). See ``backend/.env.example``.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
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
    # Store a rotated refresh token only when the stored one is at least this
    # old. Microsoft keeps used refresh tokens valid for 90 days. 0 stores
    # every rotation. Capped at 30 days to keep a wide margin.
    onedrive_token_rotate_sec: float = Field(default=7 * 24 * 3600, ge=0, le=30 * 24 * 3600)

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

    # Event-triggered archive through Cloud Tasks. Set the first three on both
    # Cloud Run services, or none of them. With them set, the watch loop and the
    # in-process archive after ingest stay off regardless of the values above.
    # - queue: projects/{project}/locations/{region}/queues/{queue}
    # - url: the full backend's /api/v1/system/inbox-sync
    # - service_account: identity in the OIDC token that Cloud Tasks sends
    # - audience: expected token audience; empty means the url
    archive_tasks_queue: str = ""
    archive_tasks_url: str = ""
    archive_tasks_service_account: str = ""
    archive_tasks_audience: str = ""
    # Start no new post after this long, so the run ends cleanly and is retried
    # before the 30-minute limit of Cloud Tasks.
    archive_task_budget_sec: float = 1500.0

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

    @model_validator(mode="after")
    def _check_archive_tasks(self) -> Settings:
        """Refuse to start half configured: that could leave nothing archiving."""
        values = (self.archive_tasks_queue, self.archive_tasks_url, self.archive_tasks_service_account)
        if not any(values):
            return self
        if not all(values):
            raise ValueError(
                "ARCHIVE_TASKS_QUEUE, ARCHIVE_TASKS_URL and ARCHIVE_TASKS_SERVICE_ACCOUNT must be set together"
            )
        if not re.fullmatch(r"projects/[^/]+/locations/[^/]+/queues/[^/]+", self.archive_tasks_queue):
            raise ValueError("ARCHIVE_TASKS_QUEUE must be projects/{project}/locations/{region}/queues/{queue}")
        if not self.archive_tasks_url.startswith("https://"):
            raise ValueError("ARCHIVE_TASKS_URL must be an https URL")
        return self

    @property
    def archive_tasks_configured(self) -> bool:
        return bool(self.archive_tasks_queue)

    @property
    def archive_tasks_token_audience(self) -> str:
        return self.archive_tasks_audience or self.archive_tasks_url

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
