"""Unit tests for Google Cloud Secret Manager token storage."""

from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import httpx
import pytest
from google.api_core.exceptions import FailedPrecondition, NotFound, PermissionDenied, ServiceUnavailable
from google.cloud import secretmanager

from ng_den.config import Settings
from ng_den.main import build_token_store
from ng_den.onedrive import FileTokenStore, MicrosoftAuthService, SecretManagerTokenStore
from ng_den.secret_versions import MAX_SECRET_VERSIONS, add_secret_version

State = secretmanager.SecretVersion.State


class FakeSecretManagerClient:
    """In-memory stand-in for google.cloud.secretmanager.SecretManagerServiceClient."""

    def __init__(self) -> None:
        self.versions: dict[str, list[bytes]] = {}
        self.states: dict[int, State] = {}
        self.destroyed: list[int] = []
        self.lock = threading.RLock()
        self.after_add = None
        self.after_list = None
        self.list_error: Exception | None = None
        self.destroy_error: Exception | None = None
        self.add_error: Exception | None = None

    def access_secret_version(self, *, request: dict):
        name: str = request["name"]
        # name looks like projects/{p}/secrets/{s}/versions/latest
        parent = name.rsplit("/versions/", 1)[0]
        history = self.versions.get(parent)
        if not history:
            raise NotFound(f"Secret version not found: {name}")
        return SimpleNamespace(payload=SimpleNamespace(data=history[-1]))

    def add_secret_version(self, *, request: dict):
        if self.add_error:
            raise self.add_error
        parent: str = request["parent"]
        data: bytes = request["payload"]["data"]
        with self.lock:
            self.versions.setdefault(parent, []).append(data)
            number = len(self.versions[parent])
            self.states[number] = State.ENABLED
        if self.after_add:
            hook, self.after_add = self.after_add, None
            hook()
        return self._version(number)

    @staticmethod
    def _name(number: int) -> str:
        # Like the real API, answer with a project number instead of the id.
        return f"projects/123/secrets/my-secret/versions/{number}"

    def _version(self, number: int):
        return secretmanager.SecretVersion(name=self._name(number), state=self.states[number])

    def list_secret_versions(self, *, request: dict, timeout: float):
        if self.list_error:
            raise self.list_error
        assert request["filter"] == "state:ENABLED OR state:DISABLED"
        with self.lock:
            # Unordered and unfiltered on purpose: the store must cope with both.
            listed = [self._version(n) for n in sorted(self.states, key=str)]
        if self.after_list:
            hook, self.after_list = self.after_list, None
            hook()
        return iter(listed)

    def destroy_secret_version(self, *, request: dict, timeout: float):
        if self.destroy_error:
            raise self.destroy_error
        number = int(request["name"].rsplit("/", 1)[1])
        with self.lock:
            if self.states[number] == State.DESTROYED:
                raise FailedPrecondition("SecretVersion.state is already DESTROYED.")
            self.states[number] = State.DESTROYED
            self.destroyed.append(number)
        return self._version(number)

    def enabled(self) -> list[int]:
        with self.lock:
            return sorted(n for n, state in self.states.items() if state == State.ENABLED)


@pytest.fixture
def fake() -> FakeSecretManagerClient:
    return FakeSecretManagerClient()


@pytest.fixture
def store(fake) -> SecretManagerTokenStore:
    return SecretManagerTokenStore("my-proj", "my-secret", client=fake)


def _seed(fake: FakeSecretManagerClient, store: SecretManagerTokenStore, count: int) -> None:
    for i in range(count):
        fake.add_secret_version(request={"parent": store.secret_parent, "payload": {"data": f"seed-{i}".encode()}})


def _events(capsys) -> list[dict]:
    return [json.loads(line) for line in capsys.readouterr().err.splitlines() if line.startswith("{")]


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


def test_cleanup_keeps_the_newest_three_versions(fake, store):
    for i in range(3):
        store.save_refresh_token(f"refresh-{i}")
    assert fake.enabled() == [1, 2, 3]

    # Past version 9, so ordering by text would pick the wrong ones.
    for i in range(9):
        store.save_refresh_token(f"refresh-more-{i}")
    assert fake.enabled() == [10, 11, 12]
    assert fake.destroyed == list(range(1, 10))
    assert store.load_refresh_token() == "refresh-more-8"


def test_clear_also_cleans_up_and_stays_cleared(fake, store):
    _seed(fake, store, 3)
    store.clear()
    assert fake.enabled() == [2, 3, 4]
    assert store.load_refresh_token() is None


def test_disabled_versions_are_destroyed_too(fake, store):
    # Disabled versions are still billed and count toward the limit.
    _seed(fake, store, 5)
    fake.states[1] = State.DISABLED
    fake.states[5] = State.DISABLED
    store.save_refresh_token("refresh")  # version 6
    assert fake.enabled() == [3, 4, 6]
    assert State.DISABLED not in fake.states.values()


def test_any_secret_can_use_the_shared_writer(fake):
    for i in range(5):
        add_secret_version(fake, "projects/my-proj/secrets/my-secret", f"value-{i}".encode())
    assert MAX_SECRET_VERSIONS == 3
    assert fake.enabled() == [3, 4, 5]


def test_failed_write_destroys_nothing(fake, store):
    _seed(fake, store, 5)
    fake.add_error = ServiceUnavailable("down")
    with pytest.raises(ServiceUnavailable):
        store.save_refresh_token("refresh")
    assert fake.destroyed == []


@pytest.mark.parametrize("newer", [1, 2, 3, 5])
def test_limit_holds_when_others_wrote_before_this_cleanup(fake, store, newer):
    _seed(fake, store, 3)
    # Other instances write after this one wrote version 4 and have not
    # cleaned up, for example because their own cleanup failed.
    fake.after_add = lambda: _seed(fake, store, newer)
    store.save_refresh_token("refresh")
    assert fake.enabled() == [2 + newer, 3 + newer, 4 + newer]


def test_new_version_counts_even_if_the_listing_misses_it(fake, store):
    _seed(fake, store, 3)
    listed = fake.list_secret_versions
    fake.list_secret_versions = lambda **kw: [v for v in listed(**kw) if not v.name.endswith("/4")]
    store.save_refresh_token("refresh")
    assert fake.enabled() == [2, 3, 4]


def test_cleanup_with_a_stale_listing_tolerates_another_instance(fake, store, capsys):
    other = SecretManagerTokenStore("my-proj", "my-secret", client=fake)
    _seed(fake, store, 4)
    fake.after_list = lambda: other.save_refresh_token("from-other")
    store.save_refresh_token("from-first")
    assert fake.enabled() == [4, 5, 6]
    assert sorted(fake.destroyed) == [1, 2, 3]
    assert [e["event"] for e in _events(capsys)] == ["secret_versions_destroyed"]


def test_parallel_writers_always_leave_the_newest_versions(fake, store, capsys):
    _seed(fake, store, 3)

    def write(worker: int) -> None:
        mine = SecretManagerTokenStore("my-proj", "my-secret", client=fake)
        for i in range(25):
            mine.save_refresh_token(f"w{worker}-{i}")
            assert len(fake.enabled()) >= 3

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(write, range(4)))

    assert fake.enabled() == [101, 102, 103]
    assert "secret_cleanup_failed" not in capsys.readouterr().err


def test_a_backlog_is_removed_in_one_pass(fake, store):
    _seed(fake, store, 40)
    store.save_refresh_token("one")
    assert fake.enabled() == [39, 40, 41]


@pytest.mark.parametrize("failing", ["list_error", "destroy_error"])
def test_cleanup_failure_is_logged_without_details(fake, store, capsys, failing):
    _seed(fake, store, 3)
    setattr(fake, failing, PermissionDenied(f"denied on {store.secret_parent}"))
    store.save_refresh_token("refresh-secret-value")
    assert store.load_refresh_token() == "refresh-secret-value"

    err = capsys.readouterr().err
    assert "my-secret" not in err and "refresh-secret-value" not in err
    event = json.loads(err)
    assert (event["severity"], event["event"], event["error"]) == (
        "WARNING",
        "secret_cleanup_failed",
        "PermissionDenied",
    )

    # The next write catches up.
    setattr(fake, failing, None)
    store.save_refresh_token("next")
    assert fake.enabled() == [3, 4, 5]


async def test_token_refresh_succeeds_when_cleanup_fails(fake, store):
    _seed(fake, store, 3)
    fake.destroy_error = PermissionDenied("denied")
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200, json={"access_token": "access", "refresh_token": "rotated", "expires_in": 3600}
        )
    )
    settings = Settings(_env_file=None, ms_client_id="client", ms_client_secret="client-secret")
    async with httpx.AsyncClient(transport=transport) as client:
        auth = MicrosoftAuthService(settings, store, client)
        assert await auth.get_access_token() == "access"
    assert store.load_refresh_token() == "rotated"
