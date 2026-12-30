"""Unit tests for Google Cloud Secret Manager token storage."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import httpx
import pytest
from google.api_core.exceptions import FailedPrecondition, NotFound, PermissionDenied, ServiceUnavailable
from google.cloud import secretmanager

from ng_den.config import Settings
from ng_den.main import build_token_store
from ng_den.onedrive import (
    FileTokenStore,
    MicrosoftAuthService,
    NotAuthorizedError,
    OneDriveError,
    SecretManagerTokenStore,
)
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
        if self.states[len(history)] != State.ENABLED:
            raise FailedPrecondition("Secret Version is in DESTROYED state.")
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


def test_cleanup_keeps_only_the_newest_version(fake, store):
    store.save_refresh_token("refresh-0")
    assert fake.enabled() == [1]
    assert fake.destroyed == []

    store.save_refresh_token("refresh-1")
    assert fake.enabled() == [2]
    assert fake.destroyed == [1]

    for i in range(10):
        store.save_refresh_token(f"refresh-more-{i}")
    assert fake.enabled() == [12]
    assert fake.destroyed == list(range(1, 12))
    assert store.load_refresh_token() == "refresh-more-9"


def test_clear_also_cleans_up_and_stays_cleared(fake, store):
    _seed(fake, store, 3)
    store.clear()
    assert fake.enabled() == [4]
    assert store.load_refresh_token() is None


def test_disabled_versions_are_destroyed_too(fake, store):
    # Disabled versions are still billed.
    _seed(fake, store, 5)
    fake.states[1] = State.DISABLED
    fake.states[5] = State.DISABLED
    store.save_refresh_token("refresh")  # version 6
    assert fake.enabled() == [6]
    assert State.DISABLED not in fake.states.values()


def test_any_secret_can_use_the_shared_writer(fake):
    for i in range(5):
        add_secret_version(fake, "projects/my-proj/secrets/my-secret", f"value-{i}".encode())
    assert MAX_SECRET_VERSIONS == 1
    assert fake.enabled() == [5]


def test_failed_write_destroys_nothing(fake, store):
    _seed(fake, store, 5)
    fake.add_error = ServiceUnavailable("down")
    with pytest.raises(ServiceUnavailable):
        store.save_refresh_token("refresh")
    assert fake.destroyed == []


@pytest.mark.parametrize("newer", [1, 2, 8])
def test_limit_holds_when_others_wrote_before_this_cleanup(fake, store, newer):
    _seed(fake, store, 3)
    # Other instances write after this one wrote version 4 and have not
    # cleaned up, for example because their own cleanup failed.
    fake.after_add = lambda: _seed(fake, store, newer)
    store.save_refresh_token("refresh")
    # Past version 9, ordering by text would pick the wrong one.
    assert fake.enabled() == [4 + newer]


def test_new_version_counts_even_if_the_listing_misses_it(fake, store):
    _seed(fake, store, 3)
    listed = fake.list_secret_versions
    fake.list_secret_versions = lambda **kw: [v for v in listed(**kw) if not v.name.endswith("/4")]
    store.save_refresh_token("refresh")
    assert fake.enabled() == [4]


def test_cleanup_with_a_stale_listing_tolerates_another_instance(fake, store, capsys):
    other = SecretManagerTokenStore("my-proj", "my-secret", client=fake)
    _seed(fake, store, 4)
    fake.after_list = lambda: other.save_refresh_token("from-other")
    store.save_refresh_token("from-first")
    assert fake.enabled() == [6]
    assert sorted(fake.destroyed) == [1, 2, 3, 4, 5]
    assert [e["event"] for e in _events(capsys)] == ["secret_versions_destroyed"]


def test_parallel_writers_always_leave_the_newest_version(fake, store, capsys):
    _seed(fake, store, 3)

    def write(worker: int) -> None:
        mine = SecretManagerTokenStore("my-proj", "my-secret", client=fake)
        for i in range(25):
            mine.save_refresh_token(f"w{worker}-{i}")
            assert len(fake.enabled()) >= 1
            assert mine.load_refresh_token()

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(write, range(4)))

    assert fake.enabled() == [103]
    assert "secret_cleanup_failed" not in capsys.readouterr().err


def test_a_backlog_is_removed_in_one_pass(fake, store):
    _seed(fake, store, 40)
    store.save_refresh_token("one")
    assert fake.enabled() == [41]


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
    assert fake.enabled() == [5]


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


async def test_overlapping_refreshes_from_two_services_both_succeed(fake, store):
    store.save_refresh_token("shared")
    other = SecretManagerTokenStore("my-proj", "my-secret", client=fake)
    both_read = asyncio.Barrier(2)
    first_done = asyncio.Event()
    seen: list[str] = []

    async def exchange(request: httpx.Request) -> httpx.Response:
        seen.append(request.content.decode())
        mine = len(seen)
        await both_read.wait()
        if mine == 2:
            # The version this service read is destroyed before it finishes.
            await first_done.wait()
            assert fake.destroyed == [1]
        return httpx.Response(
            200, json={"access_token": f"access-{mine}", "refresh_token": f"rotated-{mine}", "expires_in": 3600}
        )

    settings = Settings(
        _env_file=None, ms_client_id="client", ms_client_secret="client-secret", onedrive_token_rotate_sec=0
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(exchange)) as client:

        async def refresh(token_store) -> str:
            token = await MicrosoftAuthService(settings, token_store, client).get_access_token()
            first_done.set()
            return token

        tokens = await asyncio.wait_for(asyncio.gather(refresh(store), refresh(other)), timeout=5)

    assert sorted(tokens) == ["access-1", "access-2"]
    assert all("refresh_token=shared" in body for body in seen)
    assert fake.enabled() == [3]
    assert store.load_refresh_token() == "rotated-2"


DAY = 24 * 3600


def _seed_saved(fake, store, **fields) -> None:
    data = json.dumps({"refresh_token": "stored", **fields}).encode()
    fake.add_secret_version(request={"parent": store.secret_parent, "payload": {"data": data}})


def _rotating(calls: list[str] | None = None, status: int = 200) -> httpx.AsyncClient:
    async def exchange(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request.content.decode())
        await asyncio.sleep(0.01)
        if status != 200:
            return httpx.Response(status, json={"error": "invalid_grant"})
        return httpx.Response(200, json={"access_token": "access", "refresh_token": "rotated", "expires_in": 3600})

    return httpx.AsyncClient(transport=httpx.MockTransport(exchange))


def _auth(store, client, **overrides) -> MicrosoftAuthService:
    settings = Settings(_env_file=None, ms_client_id="client", ms_client_secret="client-secret", **overrides)
    return MicrosoftAuthService(settings, store, client)


def test_saved_token_records_when_it_was_saved(store, tmp_path):
    for target in (store, FileTokenStore(tmp_path / "token.json")):
        target.save_refresh_token("secret-value")
        stored = target.load_stored_token()
        assert stored.token == "secret-value"
        assert abs(stored.saved_at - time.time()) < 5
        assert "secret-value" not in repr(stored)


async def test_recently_saved_token_is_reused_without_writing(fake, store):
    _seed_saved(fake, store, saved_at=time.time() - 6 * DAY)
    async with _rotating() as client:
        for _ in range(3):  # Three new instances.
            assert await _auth(store, client).get_access_token() == "access"
    assert fake.enabled() == [1]
    assert store.load_refresh_token() == "stored"


@pytest.mark.parametrize(
    "fields",
    [
        {"saved_at": time.time() - 8 * DAY},
        {"saved_at": time.time() + DAY},
        {"saved_at": "yesterday"},
        {"saved_at": True},
        {},
    ],
)
async def test_old_or_undated_token_is_replaced(fake, store, fields):
    _seed_saved(fake, store, **fields)
    async with _rotating() as client:
        await _auth(store, client).get_access_token()
        await _auth(store, client).get_access_token()
    assert fake.enabled() == [2]
    assert store.load_refresh_token() == "rotated"


async def test_zero_interval_saves_every_rotation(fake, store):
    store.save_refresh_token("stored")
    async with _rotating() as client:
        await _auth(store, client, onedrive_token_rotate_sec=0).get_access_token()
    assert store.load_refresh_token() == "rotated"


def test_rotation_interval_keeps_a_margin_below_ninety_days():
    with pytest.raises(ValueError):
        Settings(_env_file=None, onedrive_token_rotate_sec=60 * DAY)


async def test_sign_in_always_saves(fake, store):
    store.save_refresh_token("stored")
    async with _rotating() as client:
        await _auth(store, client).exchange_code("code")
    assert store.load_refresh_token() == "rotated"


async def test_concurrent_callers_share_one_refresh(fake, store):
    _seed_saved(fake, store)
    calls: list[str] = []
    async with _rotating(calls) as client:
        auth = _auth(store, client)
        tokens = await asyncio.gather(*(auth.get_access_token() for _ in range(6)))
    assert tokens == ["access"] * 6
    assert len(calls) == 1
    assert fake.enabled() == [2]


async def test_failed_shared_refresh_is_retried_by_the_next_caller(fake, store):
    store.save_refresh_token("stored")
    calls: list[str] = []
    async with _rotating(calls, status=400) as client:
        auth = _auth(store, client)
        results = await asyncio.gather(*(auth.get_access_token() for _ in range(3)), return_exceptions=True)
        assert all(isinstance(result, OneDriveError) for result in results)
        assert len(calls) == 1
        with pytest.raises(OneDriveError):
            await auth.get_access_token()
    assert len(calls) == 2


async def test_cancelled_caller_does_not_cancel_the_shared_refresh(store):
    store.save_refresh_token("stored")
    async with _rotating() as client:
        auth = _auth(store, client)
        first = asyncio.create_task(auth.get_access_token())
        second = asyncio.create_task(auth.get_access_token())
        await asyncio.sleep(0)
        first.cancel()
        assert await second == "access"


async def test_disconnect_during_refresh_stays_disconnected(fake, store):
    _seed_saved(fake, store)
    entered, release = asyncio.Event(), asyncio.Event()

    async def exchange(request: httpx.Request) -> httpx.Response:
        entered.set()
        await release.wait()
        return httpx.Response(200, json={"access_token": "access", "refresh_token": "rotated"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(exchange)) as client:
        auth = _auth(store, client)
        pending = asyncio.create_task(auth.get_access_token())
        await entered.wait()
        await auth.disconnect()
        release.set()
        with pytest.raises(NotAuthorizedError):
            await pending
        with pytest.raises(NotAuthorizedError):
            await auth.get_access_token()
    assert store.load_refresh_token() is None


async def test_secret_manager_calls_leave_the_event_loop_free(fake, store):
    store.save_refresh_token("stored")
    threads: list[int] = []
    access = fake.access_secret_version

    def recording(**kwargs):
        threads.append(threading.get_ident())
        return access(**kwargs)

    fake.access_secret_version = recording
    async with _rotating() as client:
        await _auth(store, client).get_access_token()
    assert threads and threading.get_ident() not in threads
