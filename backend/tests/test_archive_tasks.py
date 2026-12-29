"""Archive through Cloud Tasks: enqueue on ingest, authenticated delivery, retries.

Graph, Cloud Tasks and Google's certificate endpoint are all in-memory fakes.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError

from conftest import OWNER_HEADERS
from ng_den import archive_tasks
from ng_den.agents import AgentRegistry, new_agent_record
from ng_den.archive_tasks import ArchiveTaskQueue, ArchiveTaskVerifier
from ng_den.config import Settings
from ng_den.family_auth import issue_token
from ng_den.inbox_sync import InboxSync
from ng_den.main import create_app
from test_archive import ROOT, FakeArchiveGraph, _put_article, _put_grouped_image, _sidecar

OWNER = "usr_01MANTVSDQXPPA9RDRCXF4GY8A"
QUEUE = "projects/test-project/locations/test-region/queues/test-queue"
URL = "https://backend.example/api/v1/system/inbox-sync"
SERVICE_ACCOUNT = "archive-tasks@test-project.iam.gserviceaccount.com"
LOCK = f"{ROOT}/System/archive.lock"
DAY = "2026-12-27"
TASK_SETTINGS = {
    "archive_tasks_queue": QUEUE,
    "archive_tasks_url": URL,
    "archive_tasks_service_account": SERVICE_ACCOUNT,
}

SIGNING_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class RegistrySource:
    def __init__(self) -> None:
        self.registry = AgentRegistry()
        record, self.key = new_agent_record(
            member_id=OWNER, member_handle="owner", member_name="Owner", source="meta-muse", note=None
        )
        self.registry.agents.append(record)

    async def load(self):
        return self.registry, "etag-1"


class FakeCloudTasks:
    def __init__(self, graph: FakeArchiveGraph) -> None:
        self.graph = graph
        self.created: list[dict] = []
        self.headers: list[httpx.Headers] = []
        self.inbox_at_enqueue: list[set[str]] = []
        self.answers: list[int | Exception] = []
        self.calls = 0
        self.gate: asyncio.Event | None = None
        self.reached = asyncio.Event()

    async def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.url == f"https://cloudtasks.googleapis.com/v2/{QUEUE}/tasks"
        self.calls += 1
        self.reached.set()
        if self.gate is not None:
            await self.gate.wait()
        answer = self.answers.pop(0) if self.answers else 200
        if isinstance(answer, Exception):
            raise answer
        if answer < 400:
            self.created.append(json.loads(request.content)["task"])
            self.headers.append(request.headers)
            self.inbox_at_enqueue.append({p for p in self.graph.files if p.startswith(f"{ROOT}/Inbox/")})
        return httpx.Response(answer, json={"name": f"{QUEUE}/tasks/1"})


def _google_certs(_url: str, method: str = "GET", **_kwargs) -> SimpleNamespace:
    public = SIGNING_KEY.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return SimpleNamespace(status=200, data=json.dumps({"key-1": public.decode("ascii")}).encode("utf-8"))


def _task_token(*, key=SIGNING_KEY, **overrides) -> str:
    now = int(time.time())
    claims = {
        "iss": "https://accounts.google.com",
        "aud": URL,
        "email": SERVICE_ACCOUNT,
        "email_verified": True,
        "sub": "1",
        "iat": now,
        "exp": now + 3600,
        **overrides,
    }
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "key-1"})


class Harness:
    def __init__(self, settings, token_store, **overrides) -> None:
        self.graph = FakeArchiveGraph()
        self.tasks = FakeCloudTasks(self.graph)
        self.source = RegistrySource()
        token_store.save_refresh_token("seed-refresh-token")

        async def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "cloudtasks.googleapis.com":
                return await self.tasks.handler(request)
            return self.graph.handler(request)

        async def access_token() -> str:
            return "fake-google-access-token"

        self.http = httpx.AsyncClient(
            base_url="https://graph.microsoft.com/v1.0", transport=httpx.MockTransport(handler), timeout=10.0
        )
        self.app = create_app(
            settings.model_copy(update={**TASK_SETTINGS, **overrides}),
            http_client=self.http,
            token_store=token_store,
            agent_registry_source=self.source,
            archive_task_queue=ArchiveTaskQueue(
                self.http,
                queue=QUEUE,
                url=URL,
                service_account=SERVICE_ACCOUNT,
                audience=URL,
                token_provider=access_token,
            ),
            archive_task_verifier=ArchiveTaskVerifier(
                audience=URL, service_account=SERVICE_ACCOUNT, certs_request=_google_certs
            ),
        )

    async def __aenter__(self) -> Harness:
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test")
        return self

    async def __aexit__(self, *_exc) -> None:
        await self.client.aclose()
        await self.http.aclose()

    async def upload(self, slug: str, group: dict | None = None, visibility: str = "family") -> httpx.Response:
        if group is None:
            kind, data = "article", f"# {slug}\n".encode()
            meta: dict = {"title": slug, "tags": ["life"]}
        else:
            buf = io.BytesIO()
            Image.new("RGB", (32, 24), (group["order"] * 20, 40, 90)).save(buf, format="PNG")
            kind, data = "image", buf.getvalue()
            meta = {"title": slug, "tags": ["life"], "caption": "c", "alt": "a", "description": "d", "group": group}
        return await self.client.post(
            "/api/v1/ingest/items",
            headers={"Authorization": f"Bearer {self.source.key}"},
            json={
                "kind": kind,
                "date": DAY,
                "visibility": visibility,
                "slug": slug,
                "meta": meta,
                "file": {"contentBase64": base64.b64encode(data).decode("ascii")},
            },
        )

    async def deliver(self, token: str | None = None) -> httpx.Response:
        """What Cloud Tasks sends for a created task."""
        return await self.client.post(
            "/api/v1/system/inbox-sync",
            headers={"Authorization": f"Bearer {token or _task_token()}", "X-CloudTasks-TaskRetryCount": "0"},
            json={},
        )

    def inbox(self) -> set[str]:
        return {path for path in self.graph.files if path.startswith(f"{ROOT}/Inbox/")}


def _events(capsys) -> list[dict]:
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    return [event for event in map(json.loads, lines) if str(event.get("event", "")).startswith("archive_")]


@pytest.fixture(autouse=True)
def _fast_enqueue_retries(monkeypatch):
    monkeypatch.setattr(archive_tasks, "ENQUEUE_BACKOFF_SECONDS", 0)


# -- ingest: enqueue ---------------------------------------------------------


@pytest.mark.parametrize("app_mode", ["ingest", "full"])
async def test_task_is_created_before_the_reply(settings, token_store, app_mode):
    async with Harness(settings, token_store, app_mode=app_mode) as h:
        h.tasks.gate = asyncio.Event()
        request = asyncio.create_task(h.upload("queued-article"))
        await asyncio.wait_for(h.tasks.reached.wait(), 2)
        await asyncio.sleep(0.05)
        assert not request.done()

        h.tasks.gate.set()
        response = await request
        assert response.status_code == 201
        assert len(h.tasks.created) == 1
        stored = {response.json()["path"], response.json()["metaPath"]}
        assert h.tasks.inbox_at_enqueue == [stored]
        assert h.inbox() == stored


async def test_task_content_carries_no_owner_key(settings, token_store):
    async with Harness(settings, token_store) as h:
        await h.upload("task-content")
        task = h.tasks.created[0]
        assert task["dispatchDeadline"] == "1800s"
        assert task["httpRequest"]["url"] == URL
        assert task["httpRequest"]["httpMethod"] == "POST"
        assert task["httpRequest"]["oidcToken"] == {"serviceAccountEmail": SERVICE_ACCOUNT, "audience": URL}
        assert h.tasks.headers[0]["authorization"] == "Bearer fake-google-access-token"
        sent = json.dumps(task) + str(h.tasks.headers[0])
        for secret in (settings.owner_api_key, h.source.key, settings.ms_client_secret, "fake-access-token"):
            assert secret not in sent


async def test_group_creates_one_task_once_complete_in_any_order(settings, token_store):
    async with Harness(settings, token_store) as h:
        for order in (3, 1):
            assert (await h.upload(f"cat-{order}", {"slug": "cat", "order": order, "total": 3})).status_code == 201
            assert h.tasks.created == []
        # Enough images in the folder, but this one belongs to another group.
        await h.upload("dog-1", {"slug": "dog", "order": 1, "total": 2})
        await h.upload("cat-2-private", {"slug": "cat", "order": 2, "total": 3}, visibility="private")
        assert h.tasks.created == []

        await h.upload("cat-2", {"slug": "cat", "order": 2, "total": 3})
        assert len(h.tasks.created) == 1

        delivered = await h.deliver()
        assert delivered.status_code == 200
        assert len(delivered.json()["archived"]) == 1
        assert len(h.inbox()) == 4


async def test_group_check_failure_creates_a_task_anyway(settings, token_store, capsys):
    async with Harness(settings, token_store) as h:

        def refuse_listing(method: str, path: str) -> None:
            if method == "GET" and path == f"{ROOT}/Inbox/{DAY}" and h.inbox():
                raise httpx.ConnectError("refused")

        h.graph.before = refuse_listing
        response = await h.upload("cat-1", {"slug": "cat", "order": 1, "total": 2})
        assert response.status_code == 201
        assert len(h.tasks.created) == 1
        assert [event["event"] for event in _events(capsys)] == ["archive_group_check_failed"]


@pytest.mark.parametrize("failure", [403, 503, httpx.ConnectError("refused"), httpx.ReadTimeout("slow")])
async def test_enqueue_failure_still_succeeds_and_is_logged(settings, token_store, capsys, failure):
    async with Harness(settings, token_store) as h:
        h.tasks.answers = [failure] * 3
        response = await h.upload("not-queued")
        assert response.status_code == 201
        assert h.tasks.created == []
        assert h.inbox() == {response.json()["path"], response.json()["metaPath"]}
        [event] = _events(capsys)
        assert event["severity"] == "ERROR"
        assert event["event"] == "archive_enqueue_failed"
        assert event["path"].endswith("muse--owner--family--not-queued")
        h.tasks.answers.clear()

        # Fallback: the next upload makes up for it even with its own group
        # incomplete, and that single run archives what was left behind.
        await h.upload("cat-1", {"slug": "cat", "order": 1, "total": 2})
        assert len(h.tasks.created) == 1
        assert [item["kind"] for item in (await h.deliver()).json()["archived"]] == ["article"]
        await h.upload("bird-1", {"slug": "bird", "order": 1, "total": 2})
        assert len(h.tasks.created) == 1


async def test_brief_cloud_tasks_error_is_retried_within_the_request(settings, token_store, capsys):
    async with Harness(settings, token_store) as h:
        h.tasks.answers = [503, httpx.ConnectError("refused")]
        assert (await h.upload("second-try")).status_code == 201
        assert h.tasks.calls == 3
        assert len(h.tasks.created) == 1
        assert _events(capsys) == []


@pytest.mark.parametrize("app_mode", ["ingest", "full"])
async def test_background_archiving_is_off_with_a_queue(settings, token_store, monkeypatch, app_mode):
    runs: list[str] = []

    async def record(self, **kwargs):
        runs.append(kwargs["trigger"])

    monkeypatch.setattr(InboxSync, "run", record)
    h = Harness(
        settings,
        token_store,
        app_mode=app_mode,
        archive_watch_enabled=True,
        archive_watch_interval_sec=0.01,
        archive_after_ingest=True,
    )
    async with h, h.app.router.lifespan_context(h.app):
        await h.upload("no-background")
        await asyncio.sleep(0.1)
    assert len(h.tasks.created) == 1
    assert runs == []


def test_watch_still_runs_without_a_queue(settings, token_store, monkeypatch):
    runs: list[str] = []

    async def record(self, **kwargs):
        runs.append(kwargs["trigger"])

    monkeypatch.setattr(InboxSync, "run", record)
    token_store.save_refresh_token("seed-refresh-token")
    app = create_app(settings.model_copy(update={"archive_watch_enabled": True}), token_store=token_store)
    with TestClient(app):
        for _ in range(50):
            if runs:
                break
            time.sleep(0.02)
    assert runs == ["watch"]


# -- backend: delivery -------------------------------------------------------


async def test_delivery_archives_an_upload_from_seconds_ago(settings, token_store):
    async with Harness(settings, token_store, archive_min_age_sec=15) as h:
        path = _put_article(h.graph, DAY, "just-now", "# Now\n")
        h.graph.modified[path] = datetime.now(timezone.utc).isoformat()
        response = await h.deliver()
        assert response.status_code == 200
        assert response.json()["status"] == "done"
        assert response.json()["trigger"] == "task"
        assert h.inbox() == set()
        # A duplicate delivery finds nothing to do.
        assert (await h.deliver()).status_code == 200
        catalog = json.loads(h.graph.files[f"{ROOT}/Catalog/private/{OWNER}/articles-2026.json"])
        assert len(catalog["items"]) == 1


async def test_held_lock_is_retried_until_free(settings, token_store, monkeypatch):
    monkeypatch.setattr("ng_den.inbox_sync.TASK_LOCK_WAIT_SECONDS", 0)
    async with Harness(settings, token_store) as h:
        path = _put_article(h.graph, DAY, "waits", "# Waits\n")
        expires = datetime.now(timezone.utc) + timedelta(minutes=10)
        h.graph.put(LOCK, json.dumps({"owner": "manual-run", "expiresAt": expires.isoformat()}))
        assert (await h.deliver()).status_code == 423
        assert path in h.graph.files
        assert json.loads(h.graph.files[LOCK])["owner"] == "manual-run"

        del h.graph.files[LOCK]
        assert (await h.deliver()).status_code == 200
        assert h.inbox() == set()


async def test_second_run_in_the_same_process_is_told_to_retry(settings, token_store):
    async with Harness(settings, token_store) as h:
        async with h.app.state.inbox_sync._lock:
            assert (await asyncio.wait_for(h.deliver(), 1)).status_code == 423


async def test_lost_lock_is_retried(settings, token_store, monkeypatch):
    from ng_den.archive_lock import ArchiveLockLostError

    async def lost(self, **_kwargs):
        raise ArchiveLockLostError("gone")

    monkeypatch.setattr("ng_den.inbox_sync.ArchiveJob.run", lost)
    async with Harness(settings, token_store) as h:
        _put_article(h.graph, DAY, "lost", "# Lost\n")
        assert (await h.deliver()).status_code == 503


async def test_network_error_in_one_group_retries_the_task(settings, token_store):
    async with Harness(settings, token_store) as h:
        for n in (1, 2):
            _put_grouped_image(h.graph, day=DAY, slug=f"a-{n}", order=n, group_slug="a")
            _put_grouped_image(h.graph, day=DAY, slug=f"b-{n}", order=n, group_slug="b", color=(n, 1, 1))
        failed: list[str] = []

        def drop_once(method: str, path: str) -> None:
            if method == "PUT" and path.endswith("/display.webp") and not failed:
                failed.append(path)
                raise httpx.ReadError("reset")

        h.graph.before = drop_once
        first = await h.deliver()
        assert first.status_code == 503
        assert len(first.json()["archived"]) == 1
        second = await h.deliver()
        assert second.status_code == 200
        assert h.inbox() == set()


async def test_outage_before_the_run_is_retried(settings, token_store):
    async with Harness(settings, token_store) as h:

        def offline(_method: str, _path: str) -> None:
            raise httpx.ConnectTimeout("offline")

        h.graph.before = offline
        assert (await h.deliver()).status_code == 503


async def test_run_out_of_time_is_retried(settings, token_store):
    async with Harness(settings, token_store, archive_task_budget_sec=0) as h:
        _put_article(h.graph, DAY, "later", "# Later\n")
        response = await h.deliver()
        assert response.status_code == 503
        assert response.json()["deferred"] is True


async def test_permanent_errors_finish_the_task(settings, token_store, capsys):
    async with Harness(settings, token_store) as h:
        h.graph.put(f"{ROOT}/Inbox/{DAY}/muse--owner--private--bad.md", "# Bad\n")
        h.graph.put(f"{ROOT}/Inbox/{DAY}/muse--owner--private--bad.meta.json", _sidecar(tags=[]))
        response = await h.deliver()
        assert response.status_code == 200
        assert response.json()["errors"]
        assert len(h.inbox()) == 2
        assert _events(capsys)[-1]["severity"] == "ERROR"


async def test_disconnected_onedrive_finishes_the_task(settings, token_store, capsys):
    async with Harness(settings, token_store) as h:
        token_store.clear()
        response = await h.deliver()
        assert response.status_code == 200
        assert response.json()["status"] == "failed"
        assert _events(capsys)[-1]["event"] == "archive_task_failed"


# -- backend: authentication -------------------------------------------------


def _stripped_signature() -> str:
    return _task_token().rsplit(".", 1)[0] + ".SIGNATURE_REMOVED_BY_GOOGLE"


@pytest.mark.parametrize(
    "make_token",
    [
        pytest.param(lambda: _task_token(aud="https://other.example"), id="audience"),
        pytest.param(lambda: _task_token(email="someone@test-project.iam.gserviceaccount.com"), id="account"),
        pytest.param(lambda: _task_token(email_verified=False), id="unverified-email"),
        pytest.param(lambda: _task_token(iss="https://issuer.example"), id="issuer"),
        pytest.param(lambda: _task_token(exp=int(time.time()) - 60, iat=int(time.time()) - 3660), id="expired"),
        pytest.param(lambda: _task_token(key=OTHER_KEY), id="signature"),
        pytest.param(_stripped_signature, id="stripped-signature"),
        pytest.param(lambda: "not-a-token", id="garbage"),
        pytest.param(lambda: "a.b.c", id="garbage-jwt"),
    ],
)
async def test_bad_tokens_are_rejected(settings, token_store, make_token):
    async with Harness(settings, token_store) as h:
        path = _put_article(h.graph, DAY, "guarded", "# Guarded\n")
        response = await h.deliver(make_token())
        assert response.status_code == 401
        assert path in h.graph.files
        assert h.graph.seen == []


async def test_member_login_and_missing_token_are_rejected(settings, token_store):
    member = issue_token(
        settings.jwt_secret, user_id=OWNER, role="owner", token_version=1, token_type="access", ttl_sec=900
    )
    async with Harness(settings, token_store) as h:
        assert (await h.deliver(member)).status_code == 401
        assert (await h.client.post("/api/v1/system/inbox-sync")).status_code == 401


async def test_task_token_is_refused_without_a_queue(settings, token_store):
    async with Harness(settings, token_store, archive_tasks_queue="") as h:
        assert (await h.deliver()).status_code == 401


async def test_task_token_opens_no_other_owner_route(settings, token_store):
    async with Harness(settings, token_store) as h:
        response = await h.client.get(
            "/api/v1/onedrive/status", headers={"Authorization": f"Bearer {_task_token()}"}
        )
        assert response.status_code == 401


async def test_owner_can_still_archive_by_hand(settings, token_store):
    async with Harness(settings, token_store) as h:
        _put_article(h.graph, DAY, "by-hand", "# By hand\n")
        response = await h.client.post("/api/v1/system/inbox-sync", headers=OWNER_HEADERS)
        assert response.status_code == 200
        assert response.json()["trigger"] == "http"
        assert h.inbox() == set()


# -- settings ----------------------------------------------------------------


@pytest.mark.parametrize(
    "values",
    [
        {"archive_tasks_queue": QUEUE},
        {"archive_tasks_url": URL, "archive_tasks_service_account": SERVICE_ACCOUNT},
        {**TASK_SETTINGS, "archive_tasks_queue": "just-a-name"},
        {**TASK_SETTINGS, "archive_tasks_url": "http://backend.example"},
    ],
)
def test_partial_queue_settings_stop_startup(values):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **values)


def test_audience_defaults_to_the_url():
    assert Settings(_env_file=None, **TASK_SETTINGS).archive_tasks_token_audience == URL
    assert not Settings(_env_file=None).archive_tasks_configured
