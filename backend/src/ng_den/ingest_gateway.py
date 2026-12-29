"""Hardened Ingestion Gateway for external AI agents (e.g. family members' Meta Muse).

Security properties:
- Per-member, per-agent revocable bearer keys (constant-time SHA-256 verification).
- Server-derived paths only:
  ``{root}/Inbox/{yyyy-mm-dd}/{prefix}--{memberHandle}--{visibility}--{slug}.{ext}``.
  ``private`` content always belongs to the submitting member; agents cannot
  file private content for anyone else.
- Closed metadata schema, strict UTF-8 / control-char checks, image magic-byte +
  Pillow decode + re-encode (strips EXIF/GPS and polyglot trailing data).
- Hard raw-body byte cap before JSON parsing, per-agent sliding-window rate limits,
  409 on duplicate basename, structured audit logs that never include secrets.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import time
from collections import defaultdict, deque
from datetime import date as Date, datetime, timedelta, timezone
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, ValidationError

from ng_den.agents import (
    SOURCE_PREFIX,
    AgentRecord,
    CachedAgentRegistry,
    verify_agent_key,
)
from ng_den.archive_tasks import AcceptedUpload
from ng_den.config import Settings
from ng_den.ingest_validation import (
    ArticleMeta,
    ImageMeta,
    SubmissionError,
    sanitize_image,
    validate_article_body,
    validate_date,
    validate_slug,
)
from ng_den.onedrive import OneDriveAdapter, OneDriveError

audit_log = logging.getLogger("ng_den.ingest.audit")

TAIPEI_TZ = timezone(timedelta(hours=8))

# 20 MB image base64-encoded (~26.7 MB) + metadata JSON overhead.
MAX_REQUEST_BODY_BYTES = 28 * 1024 * 1024

_CONTENT_TYPE_FOR_EXT = {
    "md": "text/markdown; charset=utf-8",
    "png": "image/png",
    "jpg": "image/jpeg",
    "webp": "image/webp",
}


class IngestFilePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    contentBase64: str


class IngestItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["article", "image"]
    visibility: Literal["private", "family"] = "private"
    date: Date | None = None
    slug: str
    meta: dict[str, Any]
    file: IngestFilePayload


class SlidingWindowRateLimiter:
    """In-memory per-agent sliding-window limiter (minute + hour)."""

    def __init__(self, per_minute: int = 30, per_hour: int = 200) -> None:
        self.per_minute = per_minute
        self.per_hour = per_hour
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, now: float | None = None) -> int | None:
        """Record a hit; return Retry-After seconds if over limit, else None."""
        t = time.monotonic() if now is None else now
        q = self._hits[key]
        while q and t - q[0] >= 3600.0:
            q.popleft()
        if len(q) >= self.per_hour:
            return max(1, int(3600.0 - (t - q[0])))
        recent = sum(1 for ts in q if t - ts < 60.0)
        if recent >= self.per_minute:
            oldest_in_min = next(ts for ts in q if t - ts < 60.0)
            return max(1, int(60.0 - (t - oldest_in_min)))
        q.append(t)
        return None


def _extract_bearer(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    scheme, _, token = auth.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


async def _read_capped_body(request: Request, max_bytes: int) -> bytes:
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > max_bytes:
                raise SubmissionError("request body exceeds maximum allowed size", status=413)
        except ValueError:
            raise SubmissionError("invalid Content-Length header", status=400)
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > max_bytes:
            raise SubmissionError("request body exceeds maximum allowed size", status=413)
        chunks.append(chunk)
    return b"".join(chunks)


def _audit(event: str, **fields: Any) -> None:
    audit_log.info(json.dumps({"event": event, **fields}, ensure_ascii=False))


def build_ingest_router(
    adapter: OneDriveAdapter,
    registry: CachedAgentRegistry,
    settings: Settings,
    *,
    rate_limiter: SlidingWindowRateLimiter | None = None,
    on_accepted: Callable[[AcceptedUpload], Awaitable[None]] | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/ingest", tags=["ingest"])
    limiter = rate_limiter or SlidingWindowRateLimiter(
        per_minute=settings.ingest_rate_limit_per_min,
        per_hour=settings.ingest_rate_limit_per_hour,
    )
    root = settings.normalized_root

    async def authenticate(request: Request) -> AgentRecord:
        token = _extract_bearer(request)
        if not token:
            _audit("ingest_auth_failed", reason="missing_bearer")
            raise HTTPException(status_code=401, detail="Missing or invalid Authorization header")
        reg = await registry.get()
        agent = verify_agent_key(reg, token)
        if agent is None:
            _audit("ingest_auth_failed", reason="invalid_or_revoked_key")
            raise HTTPException(status_code=401, detail="Invalid or revoked agent key")
        return agent

    @router.get("/whoami")
    async def whoami(request: Request) -> dict[str, Any]:
        agent = await authenticate(request)
        return {
            "agentId": agent.agentId,
            "memberId": agent.memberId,
            "memberHandle": agent.memberHandle,
            "memberName": agent.memberName,
            "source": agent.source,
            "status": agent.status,
        }

    @router.post("/items", status_code=201)
    async def submit_item(request: Request) -> dict[str, Any]:
        agent = await authenticate(request)

        retry_after = limiter.check(agent.agentId)
        if retry_after is not None:
            _audit("ingest_rate_limited", agentId=agent.agentId, memberHandle=agent.memberHandle)
            raise HTTPException(
                status_code=429,
                detail="Rate limit exceeded",
                headers={"Retry-After": str(retry_after)},
            )

        try:
            raw = await _read_capped_body(request, MAX_REQUEST_BODY_BYTES)
        except SubmissionError as exc:
            _audit("ingest_rejected", agentId=agent.agentId, status=exc.status, reason=exc.message)
            raise HTTPException(status_code=exc.status, detail=exc.message)

        try:
            payload = IngestItemRequest.model_validate_json(raw)
        except ValidationError:
            _audit("ingest_rejected", agentId=agent.agentId, status=400, reason="invalid_envelope")
            raise HTTPException(status_code=400, detail="Invalid request payload")

        now = datetime.now(TAIPEI_TZ)
        try:
            slug = validate_slug(payload.slug)
            item_date = validate_date(payload.date or now.date(), today=now.date())

            if payload.kind == "article":
                meta_obj = ArticleMeta.model_validate(payload.meta)
            else:
                meta_obj = ImageMeta.model_validate(payload.meta)

            try:
                file_bytes = base64.b64decode(payload.file.contentBase64, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise SubmissionError("file.contentBase64 is not valid base64") from exc

            if payload.kind == "article":
                clean_bytes = validate_article_body(file_bytes)
                ext = "md"
            else:
                sanitized = sanitize_image(file_bytes)
                clean_bytes = sanitized.data
                ext = sanitized.extension
        except SubmissionError as exc:
            _audit("ingest_rejected", agentId=agent.agentId, status=exc.status, reason=exc.message)
            raise HTTPException(status_code=exc.status, detail=exc.message)
        except ValidationError as exc:
            first = exc.errors()[0]
            loc = ".".join(str(p) for p in first.get("loc", ()))
            msg = f"Invalid meta field '{loc}': {first.get('msg', 'invalid')}"
            _audit("ingest_rejected", agentId=agent.agentId, status=400, reason=msg)
            raise HTTPException(status_code=400, detail=msg)

        prefix = SOURCE_PREFIX[agent.source]
        date_str = item_date.isoformat()
        visibility = payload.visibility
        basename = f"{prefix}--{agent.memberHandle}--{visibility}--{slug}"
        inbox_root = f"{root}/Inbox"
        day_folder = f"{inbox_root}/{date_str}"
        body_path = f"{day_folder}/{basename}.{ext}"
        meta_path = f"{day_folder}/{basename}.meta.json"

        sha256_hex = hashlib.sha256(clean_bytes).hexdigest()
        submitted_by = {
            "memberId": agent.memberId,
            "memberHandle": agent.memberHandle,
            "memberName": agent.memberName,
            "agentId": agent.agentId,
            "channel": "ingestion-gateway",
            "submittedAt": now.isoformat(),
        }
        sidecar = meta_obj.model_dump(mode="json", exclude_none=True)
        sidecar["source"] = agent.source
        sidecar["visibility"] = visibility
        sidecar["ownerMemberId"] = agent.memberId
        sidecar["submittedBy"] = submitted_by
        sidecar["integrity"] = {"sha256": f"sha256:{sha256_hex}", "bytes": len(clean_bytes)}
        sidecar_bytes = json.dumps(sidecar, ensure_ascii=False, indent=2).encode("utf-8")

        try:
            await adapter.ensure_folder(inbox_root)
            await adapter.ensure_folder(day_folder)
            await adapter.upload_new_file(body_path, clean_bytes, _CONTENT_TYPE_FOR_EXT[ext])
            await adapter.upload_new_file(meta_path, sidecar_bytes, "application/json; charset=utf-8")
        except OneDriveError as exc:
            if exc.status_code == 409 or exc.code == "nameAlreadyExists":
                _audit("ingest_conflict", agentId=agent.agentId, path=body_path)
                raise HTTPException(
                    status_code=409,
                    detail="An item with this date and slug already exists; choose a new slug",
                )
            _audit("ingest_upstream_error", agentId=agent.agentId, status=exc.status_code)
            raise HTTPException(status_code=502, detail="Upstream storage error")

        _audit(
            "ingest_accepted",
            agentId=agent.agentId,
            memberHandle=agent.memberHandle,
            kind=payload.kind,
            visibility=visibility,
            path=body_path,
            bytes=len(clean_bytes),
        )
        if on_accepted is not None:
            try:
                await on_accepted(
                    AcceptedUpload(
                        day_folder=day_folder,
                        basename=basename,
                        owner_id=agent.memberId,
                        visibility=visibility,
                        group=meta_obj.group if isinstance(meta_obj, ImageMeta) else None,
                    )
                )
            except Exception:
                audit_log.exception("ingest archive follow-up failed")
        return {
            "status": "accepted",
            "kind": payload.kind,
            "visibility": visibility,
            "ownerMemberId": agent.memberId,
            "path": body_path,
            "metaPath": meta_path,
            "sha256": f"sha256:{sha256_hex}",
            "bytes": len(clean_bytes),
            "submittedBy": submitted_by,
        }

    return router
