"""Detect Inbox uploads and archive them into Content and Catalog.

Cloud Run uses Microsoft Graph Delta on ``{root}/Inbox`` and falls back to a
folder scan when the delta token is missing or expired. The existing
``ArchiveJob`` still validates each pair, writes Content and Catalog, and
cleans Inbox only after that succeeds. Failed items stay in Inbox and are
retried on the next sync.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from ng_den.archive import DATE_FOLDER_RE, ArchiveJob, ArchiveResult
from ng_den.archive_lock import DEFAULT_LOCK_WAIT_SECONDS, ArchiveLockHeldError
from ng_den.onedrive import NotAuthorizedError, OneDriveAdapter, OneDriveError

log = logging.getLogger("ng_den.inbox_sync")


class ArchiveAfterIngest:
    """Run Inbox archive after the ingest reply, coalescing overlapping kicks."""

    def __init__(self, sync: InboxSync) -> None:
        self.sync = sync
        self._task: asyncio.Task[None] | None = None
        self._rerun = False

    def kick(self) -> None:
        if self._task is not None and not self._task.done():
            self._rerun = True
            return
        self._rerun = False
        self._task = asyncio.create_task(self._run(), name="archive-after-ingest")

    async def wait(self) -> None:
        task = self._task
        if task is not None:
            await task

    async def aclose(self) -> None:
        self._rerun = False
        task = self._task
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        self._task = None

    async def _run(self) -> None:
        try:
            while True:
                self._rerun = False
                try:
                    await self.sync.run(trigger="ingest", min_age_seconds=0)
                except Exception:
                    log.exception("ingest archive follow-up failed")
                if not self._rerun:
                    return
        finally:
            self._task = None
            if self._rerun:
                self.kick()

TAIPEI_TZ = timezone(timedelta(hours=8))
DELTA_TOKEN_SUFFIX = "/System/delta-token.json"
SYNC_HISTORY_SUFFIX = "/System/sync-history.json"
MAX_DELTA_PAGES = 50
MAX_HISTORY = 20
# Cloud Tasks retries a held lock later, so a task does not wait and bill for it.
TASK_LOCK_WAIT_SECONDS = 5.0


@dataclass
class InboxSyncResult:
    trigger: str
    detection: str
    pending: int
    inbox_changed: bool
    archive: ArchiveResult = field(default_factory=ArchiveResult)

    def to_dict(self) -> dict[str, Any]:
        payload = self.archive.to_dict()
        payload.update(
            {
                "trigger": self.trigger,
                "detection": self.detection,
                "pending": self.pending,
                "inboxChanged": self.inbox_changed,
            }
        )
        return payload


class InboxSync:
    def __init__(
        self,
        adapter: OneDriveAdapter,
        root: str,
        *,
        min_age_seconds: float = 0,
        lock: asyncio.Lock | None = None,
    ) -> None:
        self.adapter = adapter
        self.root = root.rstrip("/") or "/ng-den"
        self.min_age_seconds = min_age_seconds
        self._lock = lock or asyncio.Lock()

    async def run(self, *, trigger: str = "manual", min_age_seconds: float | None = None) -> InboxSyncResult:
        async with self._lock:
            try:
                return await self._run_locked(trigger=trigger, min_age_seconds=min_age_seconds)
            except NotAuthorizedError:
                log.info("inbox sync skipped: OneDrive is not connected")
                return InboxSyncResult(
                    trigger=trigger,
                    detection="skipped",
                    pending=0,
                    inbox_changed=False,
                )

    async def run_task(self, *, budget_seconds: float | None = None) -> InboxSyncResult:
        """Run for a Cloud Tasks delivery.

        Raises instead of waiting or skipping, so the caller can answer with a
        status that makes Cloud Tasks retry. Files are taken at any age: the
        task is created right after an upload finished.
        """
        if self._lock.locked():
            raise ArchiveLockHeldError()
        async with self._lock:
            return await self._run_locked(
                trigger="task",
                min_age_seconds=0,
                lock_wait_seconds=TASK_LOCK_WAIT_SECONDS,
                budget_seconds=budget_seconds,
            )

    async def _run_locked(
        self,
        *,
        trigger: str,
        min_age_seconds: float | None,
        lock_wait_seconds: float = DEFAULT_LOCK_WAIT_SECONDS,
        budget_seconds: float | None = None,
    ) -> InboxSyncResult:
        detection, inbox_changed = await self._detect()
        pending = await self._pending_count()
        archive = ArchiveResult()
        if pending:
            age = self.min_age_seconds if min_age_seconds is None else min_age_seconds
            archive = await ArchiveJob(
                self.adapter,
                self.root,
                min_age_seconds=age,
                lock_wait_seconds=lock_wait_seconds,
                budget_seconds=budget_seconds,
            ).run()
        result = InboxSyncResult(
            trigger=trigger,
            detection=detection,
            pending=pending,
            inbox_changed=inbox_changed,
            archive=archive,
        )
        await self._record_history(result)
        log.info(
            "inbox sync trigger=%s detection=%s pending=%s archived=%s errors=%s",
            trigger,
            detection,
            pending,
            len(archive.archived) + len(archive.reused),
            len(archive.errors),
        )
        return result

    async def _detect(self) -> tuple[str, bool]:
        try:
            return await self._detect_delta()
        except httpx.RequestError as exc:
            # Detection is only reported; the folder scan decides what to archive.
            log.warning("inbox delta failed (%s); using folder scan", type(exc).__name__)
            return "scan", False

    async def _detect_delta(self) -> tuple[str, bool]:
        inbox = f"{self.root}/Inbox"
        stored = await self._load_delta_token()
        try:
            items, delta_link = await self._collect_delta(inbox, stored)
        except OneDriveError as exc:
            if stored and exc.status_code in {400, 404, 410}:
                log.info("inbox delta token rejected (%s); rescanning", exc.status_code)
                try:
                    items, delta_link = await self._collect_delta(inbox, None)
                except OneDriveError as retry_exc:
                    if retry_exc.status_code == 404:
                        return "scan", False
                    log.info("inbox delta unavailable (%s); using folder scan", retry_exc.status_code)
                    return "scan", False
            elif exc.status_code == 404:
                return "scan", False
            else:
                log.info("inbox delta unavailable (%s); using folder scan", exc.status_code)
                return "scan", False
        if delta_link:
            await self._save_delta_token(delta_link)
        inbox_changed = any(not item.get("isFolder") for item in items)
        return "delta", inbox_changed

    async def _collect_delta(self, path: str, link: str | None) -> tuple[list[dict[str, Any]], str | None]:
        items: list[dict[str, Any]] = []
        next_link = link
        first = True
        delta_link: str | None = None
        for _ in range(MAX_DELTA_PAGES):
            page = await self.adapter.delta(path, link=next_link if not first or link else None)
            first = False
            items.extend(page.get("items") or [])
            next_link = page.get("nextLink")
            delta_link = page.get("deltaLink") or delta_link
            if not next_link:
                return items, delta_link
        return items, delta_link

    async def _pending_count(self) -> int:
        inbox = f"{self.root}/Inbox"
        try:
            children = await self.adapter.list_children(inbox)
        except OneDriveError as exc:
            if exc.status_code == 404:
                return 0
            raise
        pending = 0
        for child in children:
            if not child.is_folder or not DATE_FOLDER_RE.match(child.name):
                continue
            try:
                files = await self.adapter.list_children(f"{inbox}/{child.name}")
            except OneDriveError as exc:
                if exc.status_code == 404:
                    continue
                raise
            pending += sum(1 for item in files if not item.is_folder)
        return pending

    async def _load_delta_token(self) -> str | None:
        data = await self._load_json(f"{self.root}{DELTA_TOKEN_SUFFIX}")
        if not isinstance(data, dict):
            return None
        token = data.get("deltaLink")
        return token if isinstance(token, str) and token else None

    async def _save_delta_token(self, delta_link: str) -> None:
        payload = {
            "schemaVersion": 1,
            "path": f"{self.root}/Inbox",
            "deltaLink": delta_link,
            "updatedAt": datetime.now(TAIPEI_TZ).isoformat(),
        }
        await self.adapter.ensure_folder(f"{self.root}/System")
        await self._put_json(f"{self.root}{DELTA_TOKEN_SUFFIX}", payload)

    async def _record_history(self, result: InboxSyncResult) -> None:
        try:
            await self._append_history(result)
        except (OneDriveError, httpx.RequestError) as exc:
            log.warning("could not write sync history: %s", type(exc).__name__)

    async def _append_history(self, result: InboxSyncResult) -> None:
        path = f"{self.root}{SYNC_HISTORY_SUFFIX}"
        data = await self._load_json(path)
        history: list[Any]
        if isinstance(data, dict) and isinstance(data.get("runs"), list):
            history = list(data["runs"])
        else:
            history = []
        history.append(
            {
                "at": datetime.now(TAIPEI_TZ).isoformat(),
                "trigger": result.trigger,
                "detection": result.detection,
                "pending": result.pending,
                "inboxChanged": result.inbox_changed,
                "archived": len(result.archive.archived),
                "reused": len(result.archive.reused),
                "errors": len(result.archive.errors),
            }
        )
        payload = {"schemaVersion": 1, "runs": history[-MAX_HISTORY:]}
        await self.adapter.ensure_folder(f"{self.root}/System")
        await self._put_json(path, payload)

    async def _load_json(self, path: str) -> Any:
        try:
            raw = await self.adapter.download_bytes(path)
        except OneDriveError as exc:
            if exc.status_code == 404:
                return None
            raise
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None

    async def _put_json(self, path: str, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        item = None
        try:
            item = await self.adapter.get_item_by_path(path)
        except OneDriveError as exc:
            if exc.status_code != 404:
                raise
        if item is None:
            await self.adapter.upload_new_file(path, body.encode("utf-8"), "application/json; charset=utf-8")
            return
        await self.adapter.upload_text(path, body, if_match=item.e_tag)


async def watch_inbox(
    sync: InboxSync,
    interval_sec: float,
    stop: asyncio.Event,
    *,
    ready: Any = None,
) -> None:
    """Periodic Cloud Run check. Runs once at startup, then on ``interval_sec``."""
    while not stop.is_set():
        if ready is None or ready():
            try:
                await sync.run(trigger="watch")
            except Exception:
                log.exception("inbox watch failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=max(interval_sec, 1.0))
        except TimeoutError:
            continue
