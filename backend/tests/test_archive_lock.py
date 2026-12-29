"""archive.lock renewal, takeover and loss, against the in-memory Graph fake."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from ng_den.archive import ArchiveJob
from ng_den.archive_lock import ArchiveLease, ArchiveLockHeldError, ArchiveLockLostError
from test_archive import ROOT, FakeArchiveGraph, _adapter, _put_article

LOCK = f"{ROOT}/System/archive.lock"
CATALOG_PREFIX = f"{ROOT}/Catalog/"


def _lock_body(owner: str, expires_in: float) -> str:
    now = datetime.now(timezone.utc)
    return json.dumps(
        {
            "schemaVersion": 1,
            "owner": owner,
            "acquiredAt": now.isoformat(),
            "expiresAt": (now + timedelta(seconds=expires_in)).isoformat(),
        }
    )


def _slow_article_write(monkeypatch, during) -> None:
    """Run ``during`` in the middle of a post, before Content is written."""
    original = ArchiveJob._write_article

    async def slowed(self, *args, **kwargs):
        await during()
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(ArchiveJob, "_write_article", slowed)


async def test_run_longer_than_the_ttl_keeps_the_lock(settings, token_store, monkeypatch):
    graph = FakeArchiveGraph()
    inbox = _put_article(graph, "2026-12-27", "long-run", "# Long\n")

    async def outlast_first_expiry():
        await asyncio.sleep(1.3)
        with pytest.raises(ArchiveLockHeldError):
            await ArchiveLease(_adapter(settings, token_store, graph), ROOT, 1).acquire(0)

    _slow_article_write(monkeypatch, outlast_first_expiry)
    job = ArchiveJob(
        _adapter(settings, token_store, graph), ROOT, lock_ttl_seconds=1, lock_renew_seconds=0.1
    )
    result = await job.run()

    assert result.errors == []
    assert len(result.archived) == 1
    assert inbox not in graph.files
    assert LOCK not in graph.files


async def test_run_stops_writing_when_another_writer_owns_the_lock(settings, token_store, monkeypatch):
    graph = FakeArchiveGraph()
    inbox = _put_article(graph, "2026-12-27", "taken", "# Taken\n")

    async def lose_the_lock():
        graph.put(LOCK, _lock_body("someone-else", 600))
        await asyncio.sleep(0.2)

    _slow_article_write(monkeypatch, lose_the_lock)
    job = ArchiveJob(_adapter(settings, token_store, graph), ROOT, lock_renew_seconds=0.02)
    with pytest.raises(ArchiveLockLostError):
        await job.run()

    assert inbox in graph.files
    assert not any(path.startswith((CATALOG_PREFIX, f"{ROOT}/Content/")) for path in graph.files)
    state = json.loads(graph.files[f"{ROOT}/System/ingestion-state.json"])
    assert all("archivedAt" not in item for item in state["items"].values())
    assert json.loads(graph.files[LOCK])["owner"] == "someone-else"


async def test_run_stops_before_expiry_when_renewal_keeps_failing(settings, token_store, monkeypatch):
    graph = FakeArchiveGraph()
    inbox = _put_article(graph, "2026-12-27", "offline", "# Offline\n")

    async def go_offline_for_the_lock():
        def refuse(method: str, path: str) -> None:
            if path == LOCK:
                raise httpx.ConnectError("offline")

        graph.before = refuse
        await asyncio.sleep(0.9)

    _slow_article_write(monkeypatch, go_offline_for_the_lock)
    job = ArchiveJob(
        _adapter(settings, token_store, graph), ROOT, lock_ttl_seconds=1, lock_renew_seconds=0.1
    )
    with pytest.raises(ArchiveLockLostError):
        await job.run()

    assert inbox in graph.files
    assert not any(path.startswith(CATALOG_PREFIX) for path in graph.files)


async def test_one_failed_renewal_does_not_end_the_run(settings, token_store, monkeypatch):
    graph = FakeArchiveGraph()
    _put_article(graph, "2026-12-27", "hiccup", "# Hiccup\n")
    failures: list[str] = []

    async def fail_once():
        def refuse_once(method: str, path: str) -> None:
            if path == LOCK and method == "PUT" and not failures:
                failures.append(path)
                raise httpx.ReadTimeout("slow")

        graph.before = refuse_once
        await asyncio.sleep(1.2)

    _slow_article_write(monkeypatch, fail_once)
    job = ArchiveJob(
        _adapter(settings, token_store, graph), ROOT, lock_ttl_seconds=1, lock_renew_seconds=0.1
    )
    result = await job.run()
    assert failures and result.errors == []
    assert len(result.archived) == 1


async def test_only_one_writer_takes_over_an_expired_lock(settings, token_store):
    graph = FakeArchiveGraph()
    graph.put(LOCK, _lock_body("crashed-run", -1))
    leases = [ArchiveLease(_adapter(settings, token_store, graph), ROOT) for _ in range(4)]
    outcomes = await asyncio.gather(*(lease.acquire(0) for lease in leases), return_exceptions=True)
    winners = [lease for lease, outcome in zip(leases, outcomes, strict=True) if outcome is None]
    assert len(winners) == 1
    assert all(isinstance(outcome, ArchiveLockHeldError) for outcome in outcomes if outcome is not None)
    assert json.loads(graph.files[LOCK])["owner"] == winners[0].owner


async def test_takeover_loses_to_a_writer_that_moved_first(settings, token_store):
    graph = FakeArchiveGraph()
    graph.put(LOCK, _lock_body("crashed-run", -1))

    def someone_is_faster(method: str, path: str) -> None:
        # Between reading the expired lock and overwriting it.
        if method == "PUT" and path == LOCK and b"crashed-run" in graph.files[LOCK] and reads:
            graph.put(LOCK, _lock_body("faster-run", 600))
        if method == "GET" and path == LOCK:
            reads.append(path)

    reads: list[str] = []
    graph.before = someone_is_faster
    with pytest.raises(ArchiveLockHeldError):
        await ArchiveLease(_adapter(settings, token_store, graph), ROOT).acquire(0)
    assert json.loads(graph.files[LOCK])["owner"] == "faster-run"


async def test_unreadable_lock_does_not_block_forever(settings, token_store):
    graph = FakeArchiveGraph()
    graph.put(LOCK, "")
    lease = ArchiveLease(_adapter(settings, token_store, graph), ROOT)
    await lease.acquire(0)
    await lease.release()
    assert LOCK not in graph.files
