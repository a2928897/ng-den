"""Application settings (Phase 0 PoC).

Values come from ``backend/.env`` (git-ignored). See ``backend/.env.example``.
"""

from __future__ import annotations

from pathlib import Path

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
    onedrive_root: str = "/AI-E-Book"

    # Local PoC only: where the refresh token is kept on this machine.
    # In production this moves to Google Secret Manager (see App開發構想.md 9.1).
    onedrive_token_file: Path = Path(".onedrive-token.json")

    @property
    def is_configured(self) -> bool:
        return bool(self.ms_client_id and self.ms_client_secret)

    @property
    def normalized_root(self) -> str:
        root = self.onedrive_root or "/AI-E-Book"
        if not root.startswith("/"):
            root = "/" + root
        return root.rstrip("/") or "/"

    @property
    def authority(self) -> str:
        return f"https://login.microsoftonline.com/{self.ms_tenant}"

    @property
    def scope_list(self) -> list[str]:
        return self.ms_scopes.split()
