"""Automatic Inbox detection: Delta, scheduled scan, ingest follow-up, HTTP trigger."""

from __future__ import annotations

import asyncio
import base64
import json

import httpx
from fastapi.testclient import TestClient

from ng_den.agents import AgentRegistry, new_agent_record
from ng_den.cli import build_parser
from ng_den.inbox_sync import InboxSync, watch_inbox
from conftest import OWNER_HEADERS
from ng_den.main import create_app
from test_archive import ROOT, FakeArchiveGraph, _adapter, _put_grouped_image, _sidecar


OWNER = "usr_01MANTVSDQXPPA9RDRCXF4GY8A"


class InMemoryRegistrySource:
    def __init__(self, registry: AgentRegistry) -> None:
        self.registry = registry

    async def load(self) -> tuple[AgentRegistry, str | None]:
        return self.registry, "etag-reg-1"


def _sync(settings, token_store, graph: FakeArchiveGraph, min_age: float = 0) -> InboxSync:
    return InboxSync(_adapter(settings, token_store, graph), ROOT, min_age_seconds=min_age)


def _put_article(graph: FakeArchiveGraph, day: str, slug: str, body: str = "# Notes\n") -> str:
    name = f"muse--owner--private--{slug}"
    graph.folders.add(f"{ROOT}/Inbox/{day}")
    graph.put(f"{ROOT}/Inbox/{day}/{name}.md", body)
    graph.put(f"{ROOT}/Inbox/{day}/{name}.meta.json", _sidecar(title=slug, createdAt=f"{day}T08:00:00+08:00"))
    return name


async def test_delta_detects_inbox_and_archives(settings, token_store):
    graph = FakeArchiveGraph()
    name = _put_article(graph, "2026-12-26", "auto-delta")

    result = await _sync(settings, token_store, graph).run(trigger="watch")

    assert result.detection == "delta"
    assert result.pending >= 2
    assert result.archive.errors == []
    assert len(result.archive.archived) == 1
    content_id = result.archive.archived[0]["contentId"]
    assert f"{ROOT}/Inbox/2026-12-26/{name}.md" not in graph.files
    assert f"{ROOT}/Content/Private/{OWNER}/Articles/2026/12/{content_id}.md" in graph.files
    token = json.loads(graph.files[f"{ROOT}/System/delta-token.json"])
    assert token["deltaLink"].endswith("$deltatoken=token-1")
    history = json.loads(graph.files[f"{ROOT}/System/sync-history.json"])
    assert history["runs"][-1]["trigger"] == "watch"


async def test_expired_delta_token_falls_back_and_still_archives(settings, token_store):
    graph = FakeArchiveGraph()
    _put_article(graph, "2026-12-26", "first-pass")
    first = await _sync(settings, token_store, graph).run(trigger="watch")
    assert first.archive.archived

    name = _put_article(graph, "2026-12-27", "after-expiry", body="# After expiry\n")
    graph.delta_status = 410
    second = await _sync(settings, token_store, graph).run(trigger="watch")

    assert second.archive.errors == []
    assert len(second.archive.archived) == 1
    assert f"{ROOT}/Inbox/2026-12-27/{name}.md" not in graph.files
    token = json.loads(graph.files[f"{ROOT}/System/delta-token.json"])
    assert "deltatoken=" in token["deltaLink"]


async def test_invalid_item_stays_and_retries_on_next_sync(settings, token_store):
    graph = FakeArchiveGraph()
    name = "muse--owner--private--needs-fix"
    graph.folders.add(f"{ROOT}/Inbox/2026-12-26")
    graph.put(f"{ROOT}/Inbox/2026-12-26/{name}.md", "# Broken\n")
    graph.put(
        f"{ROOT}/Inbox/2026-12-26/{name}.meta.json",
        _sidecar(title="Broken", tags=[]),
    )

    first = await _sync(settings, token_store, graph).run(trigger="watch")
    assert first.archive.archived == []
    assert first.archive.errors
    assert f"{ROOT}/Inbox/2026-12-26/{name}.md" in graph.files

    graph.put(
        f"{ROOT}/Inbox/2026-12-26/{name}.meta.json",
        _sidecar(title="Fixed", tags=["life"]),
    )
    second = await _sync(settings, token_store, graph).run(trigger="watch")
    assert second.archive.errors == []
    assert len(second.archive.archived) == 1
    assert f"{ROOT}/Inbox/2026-12-26/{name}.md" not in graph.files


async def test_empty_inbox_skips_archive_job(settings, token_store):
    graph = FakeArchiveGraph()
    result = await _sync(settings, token_store, graph).run(trigger="watch")
    assert result.pending == 0
    assert result.archive.archived == []
    assert f"{ROOT}/System/delta-token.json" in graph.files


async def test_watch_loop_archives_without_cli(settings, token_store):
    graph = FakeArchiveGraph()
    name = _put_article(graph, "2026-12-26", "watch-loop")
    stop = asyncio.Event()
    task = asyncio.create_task(watch_inbox(_sync(settings, token_store, graph), 30, stop))
    for _ in range(50):
        if f"{ROOT}/Inbox/2026-12-26/{name}.md" not in graph.files:
            break
        await asyncio.sleep(0.05)
    stop.set()
    await asyncio.wait_for(task, timeout=2)
    assert f"{ROOT}/Inbox/2026-12-26/{name}.md" not in graph.files


def test_cli_archive_command_still_registered():
    parser = build_parser()
    args = parser.parse_args(["archive"])
    assert args.command == "archive"


def _http_app(settings, token_store, graph: FakeArchiveGraph, **overrides):
    token_store.save_refresh_token("seed-refresh-token")
    cfg = settings.model_copy(update=overrides)
    client = httpx.AsyncClient(
        base_url="https://graph.microsoft.com/v1.0",
        transport=httpx.MockTransport(graph.handler),
        timeout=10.0,
    )
    app = create_app(cfg, http_client=client, token_store=token_store)
    return app, client


def test_full_mode_http_sync_archives_inbox(settings, token_store):
    graph = FakeArchiveGraph()
    name = _put_article(graph, "2026-12-26", "http-sync")
    app, http = _http_app(settings, token_store, graph)
    with TestClient(app) as client:
        response = client.post("/api/v1/system/inbox-sync", headers=OWNER_HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body["trigger"] == "http"
    assert body["archived"]
    assert f"{ROOT}/Inbox/2026-12-26/{name}.md" not in graph.files


def test_ingest_mode_hides_http_sync(settings, token_store):
    graph = FakeArchiveGraph()
    app, http = _http_app(settings, token_store, graph, app_mode="ingest")
    with TestClient(app) as client:
        assert client.post("/api/v1/system/inbox-sync").status_code == 404
        health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["mode"] == "ingest"


async def test_ingest_reply_does_not_wait_for_archive(settings, token_store, monkeypatch):
    graph = FakeArchiveGraph()
    registry = AgentRegistry()
    record, key = new_agent_record(
        member_id=OWNER,
        member_handle="owner",
        member_name="Owner",
        source="meta-muse",
        note=None,
    )
    registry.agents.append(record)
    token_store.save_refresh_token("seed-refresh-token")
    cfg = settings.model_copy(update={"archive_after_ingest": True, "app_mode": "ingest"})
    http = httpx.AsyncClient(
        base_url="https://graph.microsoft.com/v1.0",
        transport=httpx.MockTransport(graph.handler),
        timeout=10.0,
    )
    app = create_app(
        cfg,
        http_client=http,
        token_store=token_store,
        agent_registry_source=InMemoryRegistrySource(registry),
    )
    gate = asyncio.Event()
    original_run = InboxSync.run

    async def blocked_run(self, **kwargs):
        await gate.wait()
        return await original_run(self, **kwargs)

    monkeypatch.setattr(InboxSync, "run", blocked_run)
    payload = {
        "kind": "article",
        "date": "2026-12-26",
        "slug": "muse-fast-reply",
        "meta": {"schemaVersion": 1, "title": "Muse fast reply", "tags": ["life"]},
        "file": {"contentBase64": base64.b64encode(b"# Fast\n").decode("ascii")},
    }
    inbox_body = f"{ROOT}/Inbox/2026-12-26/muse--owner--private--muse-fast-reply.md"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        pending = asyncio.create_task(
            client.post(
                "/api/v1/ingest/items",
                headers={"Authorization": f"Bearer {key}"},
                json=payload,
            )
        )
        response = await asyncio.wait_for(pending, timeout=2)
        assert response.status_code == 201, response.text
        assert inbox_body in graph.files
        gate.set()
        for _ in range(50):
            if inbox_body not in graph.files:
                break
            await asyncio.sleep(0.02)
    await http.aclose()
    assert inbox_body not in graph.files


async def test_ingest_upload_archives_without_manual_cli(settings, token_store):
    graph = FakeArchiveGraph()
    registry = AgentRegistry()
    record, key = new_agent_record(
        member_id=OWNER,
        member_handle="owner",
        member_name="Owner",
        source="meta-muse",
        note=None,
    )
    registry.agents.append(record)
    token_store.save_refresh_token("seed-refresh-token")
    cfg = settings.model_copy(update={"archive_after_ingest": True, "app_mode": "ingest"})
    http = httpx.AsyncClient(
        base_url="https://graph.microsoft.com/v1.0",
        transport=httpx.MockTransport(graph.handler),
        timeout=10.0,
    )
    app = create_app(
        cfg,
        http_client=http,
        token_store=token_store,
        agent_registry_source=InMemoryRegistrySource(registry),
    )
    payload = {
        "kind": "article",
        "date": "2026-12-26",
        "slug": "muse-auto",
        "meta": {"schemaVersion": 1, "title": "Muse auto", "tags": ["life"]},
        "file": {"contentBase64": base64.b64encode(b"# Auto\n").decode("ascii")},
    }
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/ingest/items",
            headers={"Authorization": f"Bearer {key}"},
            json=payload,
        )
        assert response.status_code == 201, response.text
        inbox_body = f"{ROOT}/Inbox/2026-12-26/muse--owner--private--muse-auto.md"
        for _ in range(50):
            if inbox_body not in graph.files:
                break
            await asyncio.sleep(0.02)
    await http.aclose()
    assert inbox_body not in graph.files
    articles = [
        path
        for path in graph.files
        if path.startswith(f"{ROOT}/Content/Private/{OWNER}/Articles/") and path.endswith(".md")
    ]
    assert len(articles) == 1
    catalog = json.loads(graph.files[f"{ROOT}/Catalog/private/{OWNER}/articles-2026.json"])
    assert catalog["items"][0]["title"] == "Muse auto"


async def test_auto_sync_waits_for_complete_group_then_archives(settings, token_store):
    graph = FakeArchiveGraph()
    first = _put_grouped_image(graph, day="2026-12-26", slug="sync-01", order=1)
    waiting = await _sync(settings, token_store, graph).run(trigger="watch")
    assert waiting.archive.archived == []
    assert f"{ROOT}/Inbox/2026-12-26/{first}.png" in graph.files

    second = _put_grouped_image(graph, day="2026-12-26", slug="sync-02", order=2)
    done = await _sync(settings, token_store, graph).run(trigger="watch")
    assert done.archive.errors == []
    assert len(done.archive.archived) == 1
    assert f"{ROOT}/Inbox/2026-12-26/{first}.png" not in graph.files
    assert f"{ROOT}/Inbox/2026-12-26/{second}.png" not in graph.files
    catalog = json.loads(graph.files[f"{ROOT}/Catalog/family/images-2026.json"])
    assert catalog["items"][0]["imageCount"] == 2
    assert catalog["items"][0]["groupSlug"] == "garden-day"
