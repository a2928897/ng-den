"""Event-triggered archive through Google Cloud Tasks.

Ingest side: once an upload is safe in Inbox, ``ArchiveTrigger`` creates one
task before the reply goes out. A grouped image creates it only when the whole
group is present.

Backend side: Cloud Tasks calls ``POST /api/v1/system/inbox-sync`` with an OIDC
token that ``ArchiveTaskVerifier`` checks. ``run_archive_task`` archives inside
that request, so Cloud Run keeps the CPU on, and turns the outcome into a
status code: 2xx finishes the task, anything else makes Cloud Tasks retry.
"""

from __future__ import annotations

import asyncio
import base64
import json
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx

from ng_den.archive import IMAGE_EXTS, parse_inbox_filename
from ng_den.archive_lock import ArchiveLockHeldError, ArchiveLockLostError
from ng_den.inbox_sync import InboxSync
from ng_den.ingest_validation import GroupInfo
from ng_den.onedrive import DriveItem, OneDriveAdapter, OneDriveError, is_retryable_error

CLOUD_TASKS_BASE_URL = "https://cloudtasks.googleapis.com/v2"
CLOUD_PLATFORM_SCOPE = "https://www.googleapis.com/auth/cloud-platform"
# The longest Cloud Tasks allows for an HTTP target.
DISPATCH_DEADLINE_SECONDS = 1800

ENQUEUE_ATTEMPTS = 3
ENQUEUE_TIMEOUT_SECONDS = 5.0
ENQUEUE_BACKOFF_SECONDS = 0.5
GROUP_CHECK_TIMEOUT_SECONDS = 10.0
SIDECAR_READS_AT_ONCE = 8


def log_event(severity: str, event: str, **fields: Any) -> None:
    """One JSON line on stdout; Cloud Logging reads ``severity`` from it."""
    line = {"severity": severity, "message": event, "event": event, **fields}
    sys.stdout.write(json.dumps(line, ensure_ascii=False, separators=(",", ":")) + "\n")
    sys.stdout.flush()


class EnqueueError(RuntimeError):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"Cloud Tasks answered {status_code}")
        self.retryable = status_code in {408, 429} or status_code >= 500


async def google_access_token() -> str:
    """Access token of the Cloud Run service account."""

    def fetch() -> str:
        import google.auth
        from google.auth.transport.requests import Request

        credentials, _ = google.auth.default(scopes=[CLOUD_PLATFORM_SCOPE])
        credentials.refresh(Request())
        return credentials.token

    return await asyncio.to_thread(fetch)


class ArchiveTaskQueue:
    def __init__(
        self,
        http_client: httpx.AsyncClient,
        *,
        queue: str,
        url: str,
        service_account: str,
        audience: str,
        token_provider: Callable[[], Awaitable[str]] = google_access_token,
    ) -> None:
        self.http = http_client
        self.queue = queue
        self.url = url
        self.service_account = service_account
        self.audience = audience
        self._token_provider = token_provider

    async def enqueue(self) -> None:
        token = await self._token_provider()
        response = await self.http.post(
            f"{CLOUD_TASKS_BASE_URL}/{self.queue}/tasks",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "task": {
                    "httpRequest": {
                        "url": self.url,
                        "httpMethod": "POST",
                        "headers": {"Content-Type": "application/json"},
                        "body": base64.b64encode(b"{}").decode("ascii"),
                        "oidcToken": {
                            "serviceAccountEmail": self.service_account,
                            "audience": self.audience,
                        },
                    },
                    "dispatchDeadline": f"{DISPATCH_DEADLINE_SECONDS}s",
                }
            },
        )
        if response.status_code >= 400:
            raise EnqueueError(response.status_code)


@dataclass(frozen=True)
class AcceptedUpload:
    """What the ingestion gateway just stored in Inbox."""

    day_folder: str
    basename: str
    owner_id: str
    visibility: str
    group: GroupInfo | None = None


class ArchiveTrigger:
    """Creates an archive task for each upload that is ready to archive."""

    def __init__(self, adapter: OneDriveAdapter, queue: ArchiveTaskQueue) -> None:
        self.adapter = adapter
        self.queue = queue
        # A failed enqueue leaves ready files in Inbox. The next upload then
        # creates a task even if its own group is incomplete, because every
        # run archives everything that is waiting.
        self._owed = False
        self._sidecars: dict[tuple[str, str | None], dict[str, Any] | None] = {}
        self._sidecars_folder: str | None = None

    async def upload_accepted(self, upload: AcceptedUpload) -> None:
        if not self._owed and not await self._ready(upload):
            return
        self._owed = not await self._enqueue(upload)

    async def _enqueue(self, upload: AcceptedUpload) -> bool:
        error = ""
        for attempt in range(1, ENQUEUE_ATTEMPTS + 1):
            try:
                await asyncio.wait_for(self.queue.enqueue(), ENQUEUE_TIMEOUT_SECONDS)
                return True
            except Exception as exc:  # the upload is stored, so nothing here may fail the reply
                error = f"{type(exc).__name__}: {exc}" if isinstance(exc, EnqueueError) else type(exc).__name__
                if isinstance(exc, EnqueueError) and not exc.retryable:
                    break
            if attempt < ENQUEUE_ATTEMPTS:
                await asyncio.sleep(ENQUEUE_BACKOFF_SECONDS * attempt)
        log_event(
            "ERROR",
            "archive_enqueue_failed",
            path=f"{upload.day_folder}/{upload.basename}",
            error=error,
            effect="stored in Inbox; archived by the next task or a manual archive",
        )
        return False

    async def _ready(self, upload: AcceptedUpload) -> bool:
        if upload.group is None:
            return True
        try:
            return await asyncio.wait_for(self._group_complete(upload, upload.group), GROUP_CHECK_TIMEOUT_SECONDS)
        except Exception as exc:
            # An extra run costs little; a group nobody announces would wait.
            log_event(
                "WARNING",
                "archive_group_check_failed",
                path=f"{upload.day_folder}/{upload.basename}",
                error=type(exc).__name__,
                effect="created an archive task anyway",
            )
            return True

    async def _group_complete(self, upload: AcceptedUpload, group: GroupInfo) -> bool:
        listed = {item.name: item for item in await self.adapter.list_children(upload.day_folder)}
        candidates: list[DriveItem] = []
        for name in listed:
            parsed = parse_inbox_filename(name)
            if parsed is None or parsed.ext not in IMAGE_EXTS or parsed.visibility != upload.visibility:
                continue
            sidecar = listed.get(f"{parsed.basename}.meta.json")
            if sidecar is None or parsed.basename == upload.basename:
                continue
            candidates.append(sidecar)
        # Sidecars are only read once enough images exist, so earlier images
        # of a group cost a single listing.
        if len(candidates) + 1 < group.total:
            return False

        limit = asyncio.Semaphore(SIDECAR_READS_AT_ONCE)

        async def read(item: DriveItem) -> dict[str, Any] | None:
            async with limit:
                return await self._sidecar(upload.day_folder, item)

        orders = {group.order}
        for meta in await asyncio.gather(*(read(item) for item in candidates)):
            if meta is None or meta.get("ownerMemberId") != upload.owner_id:
                continue
            other = meta.get("group")
            if isinstance(other, dict) and other.get("slug") == group.slug:
                orders.add(other.get("order"))
        return orders >= set(range(1, group.total + 1))

    async def _sidecar(self, folder: str, item: DriveItem) -> dict[str, Any] | None:
        if folder != self._sidecars_folder:
            self._sidecars = {}
            self._sidecars_folder = folder
        key = (item.name, item.e_tag)
        if key not in self._sidecars:
            raw = await self.adapter.download_bytes(f"{folder}/{item.name}")
            try:
                meta = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                meta = None
            self._sidecars[key] = meta if isinstance(meta, dict) else None
        return self._sidecars[key]


class ArchiveTaskVerifier:
    """Accepts only Google-signed OIDC tokens of the archive service account."""

    def __init__(
        self,
        *,
        audience: str,
        service_account: str,
        certs_request: Callable[..., Any] | None = None,
    ) -> None:
        self.audience = audience
        self.service_account = service_account
        self._certs_request = certs_request

    async def accepts(self, authorization: str | None) -> bool:
        scheme, _, token = (authorization or "").partition(" ")
        token = token.strip()
        # Checked before any signature work, so other bearer values and
        # unrelated JWTs never cause a request for Google's certificates.
        if scheme.lower() != "bearer" or _unverified_audience(token) != self.audience:
            return False
        try:
            claims = await asyncio.to_thread(self._verify, token)
        except Exception as exc:
            log_event("WARNING", "archive_task_rejected", reason=type(exc).__name__)
            return False
        if claims.get("email") != self.service_account or claims.get("email_verified") is not True:
            log_event("WARNING", "archive_task_rejected", reason="unexpected service account")
            return False
        return True

    def _verify(self, token: str) -> dict[str, Any]:
        from google.oauth2 import id_token

        request = self._certs_request
        if request is None:
            from google.auth.transport.requests import Request

            request = Request()
        # Checks signature, expiry, audience and the Google issuer.
        return dict(id_token.verify_oauth2_token(token, request, self.audience, clock_skew_in_seconds=10))


def _unverified_audience(token: str) -> str | None:
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    except ValueError:
        return None
    audience = payload.get("aud") if isinstance(payload, dict) else None
    return audience if isinstance(audience, str) else None


async def run_archive_task(
    sync: InboxSync, *, budget_seconds: float, retry_count: str | None = None
) -> tuple[int, dict[str, Any]]:
    """Archive Inbox for one Cloud Tasks delivery. Returns status code and body."""
    try:
        result = await sync.run_task(budget_seconds=budget_seconds)
    except ArchiveLockHeldError as exc:
        log_event("WARNING", "archive_task_retry", reason=exc.message, retryCount=retry_count)
        return 423, {"status": "retry", "reason": exc.message}
    except (ArchiveLockLostError, OneDriveError, httpx.RequestError) as exc:
        reason = getattr(exc, "message", None) or type(exc).__name__
        if isinstance(exc, ArchiveLockLostError) or is_retryable_error(exc):
            log_event("WARNING", "archive_task_retry", reason=reason, retryCount=retry_count)
            return 503, {"status": "retry", "reason": reason}
        # Repeating cannot help. Finish the task; the files stay in Inbox.
        log_event("ERROR", "archive_task_failed", reason=reason, retryCount=retry_count)
        return 200, {"status": "failed", "reason": reason}

    retry = result.archive.needs_retry
    log_event(
        "ERROR" if result.archive.errors else "INFO",
        "archive_task_retry" if retry else "archive_task_done",
        pending=result.pending,
        archived=len(result.archive.archived),
        reused=len(result.archive.reused),
        skipped=len(result.archive.skipped),
        errors=result.archive.errors,
        deferred=result.archive.deferred,
        retryCount=retry_count,
    )
    return (503 if retry else 200), {"status": "retry" if retry else "done", **result.to_dict()}
