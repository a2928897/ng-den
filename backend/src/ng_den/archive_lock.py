"""Cross-process archive lock on OneDrive, renewed for as long as a run lasts.

``/System/archive.lock`` holds an owner token and an expiry. The holder renews
it in the background. Every takeover and renewal is an ``If-Match`` write, so
two processes can never both succeed. ``LeasedAdapter`` refuses OneDrive writes
once the lock is lost, which keeps a stalled run from writing over its
successor.
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from ng_den.onedrive import OneDriveAdapter, OneDriveError

log = logging.getLogger("ng_den.archive")

LOCK_PATH_SUFFIX = "/System/archive.lock"
DEFAULT_LOCK_TTL_SECONDS = 600.0
DEFAULT_LOCK_WAIT_SECONDS = 300.0
LOCK_POLL_SECONDS = 0.25
LOCK_POLL_MAX_SECONDS = 5.0
RENEW_RETRY_SECONDS = 15.0
# Stop writing this far ahead of expiry, so a request already in flight
# (60 s client timeout) lands before another run may take over.
SAFETY_MARGIN_FRACTION = 0.2


class ArchiveLockHeldError(OneDriveError):
    """Another archive run holds the lock. Try again later."""

    def __init__(self) -> None:
        super().__init__(423, "archive lock is held by another writer")


class ArchiveLockLostError(RuntimeError):
    """This run no longer holds the lock and must stop writing.

    Deliberately not a ``OneDriveError``: per-item handlers must not swallow it.
    """


class ArchiveLease:
    def __init__(self, adapter: OneDriveAdapter, root: str, ttl_seconds: float = DEFAULT_LOCK_TTL_SECONDS) -> None:
        self.adapter = adapter
        self.path = f"{root}{LOCK_PATH_SUFFIX}"
        self.ttl_seconds = max(ttl_seconds, 1)
        self.owner = secrets.token_hex(16)
        self._acquired_at: datetime | None = None
        self._expires_at = 0.0
        self._lost = False
        self._renewal: asyncio.Task[None] | None = None

    def check(self) -> None:
        """Raise unless this run can still write safely."""
        margin = self.ttl_seconds * SAFETY_MARGIN_FRACTION
        if self._lost or time.time() >= self._expires_at - margin:
            raise ArchiveLockLostError("archive lock was lost; this run stopped writing")

    async def acquire(self, wait_seconds: float = DEFAULT_LOCK_WAIT_SECONDS) -> None:
        deadline = time.monotonic() + max(wait_seconds, 0)
        delay = LOCK_POLL_SECONDS
        while not await self._try_acquire():
            if time.monotonic() >= deadline:
                raise ArchiveLockHeldError()
            await asyncio.sleep(delay)
            delay = min(delay * 2, LOCK_POLL_MAX_SECONDS)

    def start_renewal(self, interval_seconds: float | None = None) -> None:
        interval = self.ttl_seconds / 4 if interval_seconds is None else interval_seconds
        self._renewal = asyncio.create_task(self._renew_until_lost(interval), name="archive-lock-renewal")

    async def renew(self) -> None:
        stored, etag = await self._read()
        if not isinstance(stored, dict) or stored.get("owner") != self.owner:
            raise ArchiveLockLostError("archive lock now belongs to another writer")
        body, expires_at = self._payload()
        await self.adapter.upload_text(self.path, body, if_match=etag)
        self._expires_at = expires_at

    async def release(self) -> None:
        if self._renewal is not None:
            self._renewal.cancel()
            try:
                await self._renewal
            except asyncio.CancelledError:
                pass
            self._renewal = None
        try:
            # An expired lock may be taken over at any moment, so deleting it
            # here could remove the successor's lock. Leave it instead.
            self.check()
            stored, _ = await self._read()
            if isinstance(stored, dict) and stored.get("owner") == self.owner:
                await self.adapter.delete_item(self.path)
        except ArchiveLockLostError:
            return
        except (OneDriveError, httpx.RequestError) as exc:
            log.warning("archive lock was not released and will expire on its own: %s", type(exc).__name__)

    async def _try_acquire(self) -> bool:
        body, expires_at = self._payload()
        try:
            await self.adapter.upload_new_file(self.path, body, "application/json; charset=utf-8")
        except httpx.RequestError:
            # The write may still have landed; the owner check below decides.
            pass
        except OneDriveError as exc:
            if exc.status_code != 409 and exc.code != "nameAlreadyExists":
                raise
            stored, etag = await self._read()
            if etag is None or not lock_expired(stored, self.ttl_seconds):
                return False
            try:
                await self.adapter.upload_text(self.path, body, if_match=etag)
            except OneDriveError as takeover_exc:
                if takeover_exc.status_code in {404, 409, 412}:
                    return False
                raise
        stored, _ = await self._read()
        if not isinstance(stored, dict) or stored.get("owner") != self.owner:
            return False
        self._expires_at = expires_at
        return True

    async def _renew_until_lost(self, interval: float) -> None:
        delay = interval
        while True:
            await asyncio.sleep(delay)
            try:
                await self.renew()
                delay = interval
            except ArchiveLockLostError:
                self._lost = True
                log.error("archive lock was taken by another writer; stopping this run")
                return
            except (OneDriveError, httpx.RequestError) as exc:
                # Still ours until it expires; check() stops the run before then.
                log.warning("archive lock renewal failed, retrying: %s", type(exc).__name__)
                delay = min(interval, RENEW_RETRY_SECONDS)

    def _payload(self) -> tuple[bytes, float]:
        now = datetime.now(timezone.utc)
        self._acquired_at = self._acquired_at or now
        expires_at = now + timedelta(seconds=self.ttl_seconds)
        payload = {
            "schemaVersion": 1,
            "owner": self.owner,
            "acquiredAt": self._acquired_at.isoformat(),
            "renewedAt": now.isoformat(),
            "expiresAt": expires_at.isoformat(),
        }
        body = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        return body.encode("utf-8"), expires_at.timestamp()

    async def _read(self) -> tuple[Any, str | None]:
        try:
            # Metadata first: if the file changes in between, the older eTag
            # makes the following If-Match write fail instead of overwriting.
            item = await self.adapter.get_item_by_path(self.path)
            raw = await self.adapter.download_bytes(self.path)
        except OneDriveError as exc:
            if exc.status_code == 404:
                return None, None
            raise
        try:
            return json.loads(raw.decode("utf-8")), item.e_tag
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None, item.e_tag


class LeasedAdapter(OneDriveAdapter):
    """OneDrive adapter that only changes files while the lease is held."""

    def __init__(self, adapter: OneDriveAdapter, lease: ArchiveLease) -> None:
        super().__init__(adapter.auth, adapter.http)
        self._lease = lease

    async def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        if method != "GET":
            self._lease.check()
        return await super()._request(method, url, **kwargs)


def lock_expired(payload: Any, ttl_seconds: float) -> bool:
    if not isinstance(payload, dict):
        return True
    expires_at = _parse_time(payload.get("expiresAt"))
    if expires_at is not None:
        return datetime.now(timezone.utc) >= expires_at
    acquired_at = _parse_time(payload.get("acquiredAt"))
    if acquired_at is not None:
        return (datetime.now(timezone.utc) - acquired_at).total_seconds() >= max(ttl_seconds, 1)
    return True


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)
