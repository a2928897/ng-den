"""Unit tests for Google Cloud Secret Manager token storage."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from google.api_core.exceptions import NotFound

from ai_ebook.config import Settings
from ai_ebook.main import build_token_store
from ai_ebook.onedrive import FileTokenStore, SecretManagerTokenStore


class FakeSecretManagerClient:
    """In-memory stand-in for google.cloud.secretmanager.SecretManagerServiceClient."""

    def __init__(self) -> None:
        self.versions: dict[str, list[bytes]] = {}

    def access_secret_version(self, *, request: dict):
        name: str = request["name"]
        # name looks like projects/{p}/secrets/{s}/versions/latest
        parent = name.rsplit("/versions/", 1)[0]
        history = self.versions.get(parent)
        if not history:
            raise NotFound(f"Secret version not found: {name}")
        return SimpleNamespace(payload=SimpleNamespace(data=history[-1]))

    def add_secret_version(self, *, request: dict):
        parent: str = request["parent"]
        data: bytes = request["payload"]["data"]
        self.versions.setdefault(parent, []).append(data)
        return SimpleNamespace(name=f"{parent}/versions/{len(self.versions[parent])}")


def test_secret_manager_store_returns_none_when_missing():
    fake = FakeSecretManagerClient()
    store = SecretManagerTokenStore("my-proj", "my-secret", client=fake)
    assert store.load_refresh_token() is None
    assert store.has_token is False


def test_secret_manager_store_save_load_rotate_and_clear():
    fake = FakeSecretManagerClient()
    store = SecretManagerTokenStore("my-proj", "my-secret", client=fake)

    store.save_refresh_token("refresh-v1")
    assert store.has_token is True
    assert store.load_refresh_token() == "refresh-v1"

    # Simulated token rotation appends a new version; latest wins.
    store.save_refresh_token("refresh-v2")
    assert store.load_refresh_token() == "refresh-v2"
    assert len(fake.versions[store.secret_parent]) == 2

    # Clear writes a null marker rather than an empty payload.
    store.clear()
    assert store.load_refresh_token() is None
    assert store.has_token is False


def test_secret_manager_store_accepts_raw_string_seed():
    fake = FakeSecretManagerClient()
    store = SecretManagerTokenStore("my-proj", "my-secret", client=fake)
    fake.add_secret_version(
        request={"parent": store.secret_parent, "payload": {"data": b"raw-refresh-token\n"}}
    )
    assert store.load_refresh_token() == "raw-refresh-token"


def test_secret_manager_store_requires_project_id():
    with pytest.raises(ValueError, match="GCP_PROJECT_ID"):
        SecretManagerTokenStore("", "my-secret")


def test_build_token_store_selects_backend():
    file_settings = Settings(_env_file=None, onedrive_token_store="file")
    assert isinstance(build_token_store(file_settings), FileTokenStore)

    sm_settings = Settings(
        _env_file=None,
        onedrive_token_store="secret_manager",
        gcp_project_id="my-proj",
        gcp_refresh_token_secret_id="my-secret",
    )
    store = build_token_store(sm_settings)
    assert isinstance(store, SecretManagerTokenStore)
    assert store.secret_parent == "projects/my-proj/secrets/my-secret"
