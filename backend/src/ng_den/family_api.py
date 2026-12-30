"""HTTP API for family login, catalog, articles, media, and interactions."""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel

from ng_den.config import Settings
from ng_den.family_auth import (
    GENERIC_LOGIN_ERROR,
    AuthError,
    RefreshSessionStore,
    decode_token,
    issue_token,
    new_refresh_jti,
)
from ng_den.interactions import InteractionError, InteractionService
from ng_den.library import LibraryError, LibraryService
from ng_den.members import MemberStore, me_payload, public_member
from ng_den.onedrive import NotAuthorizedError, OneDriveError
from ng_den.request_timing import elapsed_ms, record_auth

PASSWORD_CHANGE_ALLOWED = {
    ("GET", "/api/v1/me"),
    ("PUT", "/api/v1/me/password"),
    ("POST", "/api/v1/auth/logout"),
    ("POST", "/api/v1/auth/refresh"),
}


class LoginBody(BaseModel):
    username: str
    password: str


class RefreshBody(BaseModel):
    refreshToken: str


class LogoutBody(BaseModel):
    refreshToken: str


class PasswordBody(BaseModel):
    oldPassword: str
    newPassword: str


class ProfileBody(BaseModel):
    displayName: str | None = None
    avatarColor: str | None = None


class CommentBody(BaseModel):
    id: str
    body: str
    parentId: str | None = None
    authorId: str | None = None


class CommentEditBody(BaseModel):
    body: str


class IpRateLimiter:
    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> int | None:
        import time

        now = time.monotonic()
        hits = self._hits[key]
        while hits and now - hits[0] >= 60.0:
            hits.popleft()
        if len(hits) >= self.per_minute:
            return max(1, int(60.0 - (now - hits[0])))
        hits.append(now)
        return None


class WriteRateLimiter:
    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> int | None:
        import time

        now = time.monotonic()
        hits = self._hits[key]
        while hits and now - hits[0] >= 60.0:
            hits.popleft()
        if len(hits) >= self.per_minute:
            return max(1, int(60.0 - (now - hits[0])))
        hits.append(now)
        return None


def build_family_router(
    settings: Settings,
    members: MemberStore,
    library: LibraryService,
    interactions: InteractionService,
    sessions: RefreshSessionStore,
    *,
    login_ip_limiter: IpRateLimiter | None = None,
    write_limiter: WriteRateLimiter | None = None,
) -> APIRouter:
    router = APIRouter()
    ip_limiter = login_ip_limiter or IpRateLimiter(settings.login_ip_limit_per_min)
    writes = write_limiter or WriteRateLimiter(settings.interaction_write_limit_per_min)

    def require_secret() -> str:
        if not settings.jwt_secret:
            raise HTTPException(status_code=503, detail="JWT_SECRET is not set")
        return settings.jwt_secret

    def tokens_for(member: dict[str, Any], credential: dict[str, Any]) -> dict[str, Any]:
        secret = require_secret()
        jti = new_refresh_jti()
        access = issue_token(
            secret,
            user_id=member["userId"],
            role=str(member.get("role") or "member"),
            token_version=int(credential.get("tokenVersion") or 1),
            token_type="access",
            ttl_sec=settings.jwt_access_ttl_sec,
        )
        refresh = issue_token(
            secret,
            user_id=member["userId"],
            role=str(member.get("role") or "member"),
            token_version=int(credential.get("tokenVersion") or 1),
            token_type="refresh",
            ttl_sec=settings.jwt_refresh_ttl_sec,
            jti=jti,
        )
        return {
            "accessToken": access,
            "refreshToken": refresh,
            "tokenType": "Bearer",
            "expiresIn": settings.jwt_access_ttl_sec,
            "mustChangePassword": bool(credential.get("mustChangePassword")),
            "member": me_payload(member, credential),
            "_jti": jti,
        }

    async def current_member(
        request: Request,
        authorization: str | None,
        *,
        allow_password_change: bool = False,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        started = time.perf_counter()
        cache_hit: bool | None = None
        try:
            secret = require_secret()
            token = _bearer(authorization)
            if token is None:
                raise HTTPException(status_code=401, detail="需要登入")
            try:
                payload = decode_token(secret, token, "access")
            except AuthError as exc:
                raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
            cache_hit = members.cache_is_fresh()
            member = await members.find_by_id(str(payload["sub"]))
            credential = await members.credential_for(str(payload["sub"]))
            if (
                member is None
                or credential is None
                or member.get("status") != "active"
                or int(credential.get("tokenVersion") or 0) != int(payload.get("tokenVersion") or -1)
            ):
                raise HTTPException(status_code=401, detail="無效的登入狀態")
            path = request.url.path
            if credential.get("mustChangePassword") and not allow_password_change:
                if (request.method, path) not in PASSWORD_CHANGE_ALLOWED:
                    raise HTTPException(status_code=403, detail="mustChangePassword")
            return member, credential
        finally:
            record_auth(elapsed_ms(started), cache_hit)

    def etag_response(payload: dict[str, Any], etag: str | None, if_none_match: str | None) -> Response:
        tag = etag or _payload_etag(payload)
        if if_none_match and _etag_matches(if_none_match, tag):
            return Response(status_code=304, headers={"ETag": tag})
        import json

        return Response(
            content=json.dumps(payload, ensure_ascii=False),
            media_type="application/json",
            headers={"ETag": tag},
        )

    @router.post("/api/v1/auth/login")
    async def login(body: LoginBody, request: Request) -> dict:
        require_secret()
        retry = ip_limiter.check(_client_ip(request))
        if retry is not None:
            raise HTTPException(status_code=429, detail="登入嘗試過於頻繁", headers={"Retry-After": str(retry)})
        username = body.username.strip()
        auth_started = time.perf_counter()
        cache_hit = members.cache_is_fresh()
        try:
            member = await members.find_by_username(username)
            credential = await members.credential_for(member["userId"]) if member else None
            if member is None or members.is_locked(credential) or member.get("status") != "active":
                members.password_matches(credential, body.password)
                raise HTTPException(status_code=401, detail=GENERIC_LOGIN_ERROR)
            if not members.password_matches(credential, body.password):
                await members.record_login_failure(
                    member["userId"],
                    max_failures=settings.login_max_failures,
                    lock_sec=settings.login_lock_sec,
                )
                raise HTTPException(status_code=401, detail=GENERIC_LOGIN_ERROR)
            await members.record_login_success(member["userId"])
            credential = await members.credential_for(member["userId"]) or credential or {}
            issued = tokens_for(member, credential)
            expires = datetime.now(timezone.utc) + timedelta(seconds=settings.jwt_refresh_ttl_sec)
            await sessions.record(issued["_jti"], member["userId"], expires)
            issued.pop("_jti")
            return issued
        finally:
            record_auth(elapsed_ms(auth_started), cache_hit)

    @router.post("/api/v1/auth/refresh")
    async def refresh(body: RefreshBody) -> dict:
        started = time.perf_counter()
        cache_hit: bool | None = None
        try:
            secret = require_secret()
            try:
                payload = decode_token(secret, body.refreshToken, "refresh")
            except AuthError as exc:
                raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
            jti = payload.get("jti")
            user_id = str(payload["sub"])
            if not isinstance(jti, str):
                raise HTTPException(status_code=401, detail="無效的登入狀態")
            cache_hit = members.cache_is_fresh()

            async def member_and_credential() -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
                return await members.find_by_id(user_id), await members.credential_for(user_id)

            # The token signature is already verified, so read everything at once.
            active, found = await asyncio.gather(
                sessions.is_active(jti, user_id), member_and_credential(), return_exceptions=True
            )
            # An ended session is still a 401 even if the member lookup failed.
            if isinstance(active, BaseException):
                raise active
            if not active:
                raise HTTPException(status_code=401, detail="無效的登入狀態")
            if isinstance(found, BaseException):
                raise found
            member, credential = found
            if (
                member is None
                or credential is None
                or member.get("status") != "active"
                or int(credential.get("tokenVersion") or 0) != int(payload.get("tokenVersion") or -1)
            ):
                raise HTTPException(status_code=401, detail="無效的登入狀態")
            access = issue_token(
                secret,
                user_id=user_id,
                role=str(member.get("role") or "member"),
                token_version=int(credential.get("tokenVersion") or 1),
                token_type="access",
                ttl_sec=settings.jwt_access_ttl_sec,
            )
            return {
                "accessToken": access,
                "refreshToken": body.refreshToken,
                "tokenType": "Bearer",
                "expiresIn": settings.jwt_access_ttl_sec,
                "mustChangePassword": bool(credential.get("mustChangePassword")),
                "member": me_payload(member, credential),
            }
        finally:
            record_auth(elapsed_ms(started), cache_hit)

    @router.post("/api/v1/auth/logout")
    async def logout(
        body: LogoutBody,
        request: Request,
        authorization: str | None = Header(default=None),
    ) -> dict:
        await current_member(request, authorization, allow_password_change=True)
        secret = require_secret()
        try:
            payload = decode_token(secret, body.refreshToken, "refresh")
        except AuthError:
            return {"ok": True}
        jti = payload.get("jti")
        if isinstance(jti, str):
            await sessions.revoke(jti)
        return {"ok": True}

    @router.get("/api/v1/me")
    async def get_me(request: Request, authorization: str | None = Header(default=None)) -> dict:
        member, credential = await current_member(request, authorization, allow_password_change=True)
        return me_payload(member, credential)

    @router.patch("/api/v1/me")
    async def patch_me(
        body: ProfileBody,
        request: Request,
        authorization: str | None = Header(default=None),
    ) -> dict:
        member, credential = await current_member(request, authorization)
        try:
            updated = await members.update_profile(
                member["userId"], display_name=body.displayName, avatar_color=body.avatarColor
            )
        except AuthError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
        return me_payload(updated, credential)

    @router.put("/api/v1/me/password")
    async def change_password(
        body: PasswordBody,
        request: Request,
        authorization: str | None = Header(default=None),
    ) -> dict:
        member, _ = await current_member(request, authorization, allow_password_change=True)
        try:
            credential = await members.change_password(member["userId"], body.oldPassword, body.newPassword)
        except AuthError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
        await sessions.revoke_user(member["userId"])
        issued = tokens_for(member, credential)
        expires = datetime.now(timezone.utc) + timedelta(seconds=settings.jwt_refresh_ttl_sec)
        await sessions.record(issued["_jti"], member["userId"], expires)
        issued.pop("_jti")
        return issued

    @router.get("/api/v1/members")
    async def list_members(request: Request, authorization: str | None = Header(default=None)) -> dict:
        await current_member(request, authorization)
        rows = [public_member(row) for row in await members.list_members()]
        return {"members": rows}

    @router.get("/api/v1/catalog/{partition}/manifest")
    async def catalog_manifest(
        partition: Literal["family", "private"],
        request: Request,
        authorization: str | None = Header(default=None),
        if_none_match: str | None = Header(default=None, alias="If-None-Match"),
    ) -> Response:
        member, _ = await current_member(request, authorization)
        try:
            payload, etag = await library.manifest(member["userId"], partition)
        except (LibraryError, OneDriveError, NotAuthorizedError) as exc:
            raise _library_http(exc) from exc
        return etag_response(payload, etag, if_none_match)

    @router.get("/api/v1/catalog/{partition}/{filename}")
    async def catalog_partition(
        partition: Literal["family", "private"],
        filename: str,
        request: Request,
        authorization: str | None = Header(default=None),
        if_none_match: str | None = Header(default=None, alias="If-None-Match"),
        since_version: int | None = Query(default=None, alias="sinceVersion"),
    ) -> Response:
        member, _ = await current_member(request, authorization)
        try:
            payload, etag, unchanged = await library.catalog_file(
                member["userId"], partition, filename, since_version=since_version
            )
        except (LibraryError, OneDriveError, NotAuthorizedError) as exc:
            raise _library_http(exc) from exc
        if unchanged:
            return Response(status_code=304, headers={"ETag": etag or _payload_etag(payload or {})})
        assert payload is not None
        return etag_response(payload, etag, if_none_match)

    @router.get("/api/v1/articles/{content_id}")
    async def get_article(
        content_id: str,
        request: Request,
        authorization: str | None = Header(default=None),
    ) -> dict:
        member, _ = await current_member(request, authorization)
        try:
            return await library.article(content_id, member["userId"])
        except (LibraryError, OneDriveError, NotAuthorizedError) as exc:
            raise _library_http(exc) from exc

    @router.get("/api/v1/images/{content_id}")
    async def get_image(
        content_id: str,
        request: Request,
        authorization: str | None = Header(default=None),
    ) -> dict:
        member, _ = await current_member(request, authorization)
        try:
            return await library.image(content_id, member["userId"])
        except (LibraryError, OneDriveError, NotAuthorizedError) as exc:
            raise _library_http(exc) from exc

    @router.get("/api/v1/media/{content_id}/{variant}")
    async def get_media(
        content_id: str,
        variant: str,
        request: Request,
        authorization: str | None = Header(default=None),
        order: int | None = Query(default=None),
        if_none_match: str | None = Header(default=None, alias="If-None-Match"),
    ) -> Response:
        member, _ = await current_member(request, authorization)
        try:
            data, content_type, etag = await library.media(
                content_id, variant, member["userId"], order=order
            )
        except (LibraryError, OneDriveError, NotAuthorizedError) as exc:
            raise _library_http(exc) from exc
        tag = etag or '"media"'
        headers = {
            "ETag": tag,
            "Cache-Control": "private, max-age=31536000, immutable",
        }
        if if_none_match and _etag_matches(if_none_match, tag):
            return Response(status_code=304, headers=headers)
        return Response(content=data, media_type=content_type, headers=headers)

    @router.get("/api/v1/interactions/summary")
    async def interaction_summary(
        request: Request,
        year: int = Query(...),
        authorization: str | None = Header(default=None),
        if_none_match: str | None = Header(default=None, alias="If-None-Match"),
    ) -> Response:
        member, _ = await current_member(request, authorization)
        try:
            payload, etag = await interactions.get_summary(year, member["userId"])
        except (InteractionError, LibraryError, OneDriveError, NotAuthorizedError) as exc:
            raise _library_http(exc) from exc
        return etag_response(payload, etag, if_none_match)

    @router.get("/api/v1/interactions/{target_type}/{target_id}")
    async def get_interactions(
        target_type: str,
        target_id: str,
        request: Request,
        authorization: str | None = Header(default=None),
        if_none_match: str | None = Header(default=None, alias="If-None-Match"),
    ) -> Response:
        member, _ = await current_member(request, authorization)
        try:
            payload, etag = await interactions.get_file(target_type, target_id, member["userId"])
        except (InteractionError, LibraryError, OneDriveError, NotAuthorizedError) as exc:
            raise _library_http(exc) from exc
        return etag_response(payload, etag, if_none_match)

    async def _write_guard(request: Request, authorization: str | None, member_id: str) -> None:
        retry = writes.check(member_id)
        if retry is not None:
            raise HTTPException(status_code=429, detail="寫入過於頻繁", headers={"Retry-After": str(retry)})

    def _op_id(idempotency_key: str | None) -> str:
        if not idempotency_key:
            raise HTTPException(status_code=400, detail="Idempotency-Key is required")
        return idempotency_key

    @router.put("/api/v1/interactions/{target_type}/{target_id}/like")
    async def like(
        target_type: str,
        target_id: str,
        request: Request,
        authorization: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> dict:
        member, _ = await current_member(request, authorization)
        await _write_guard(request, authorization, member["userId"])
        try:
            return await interactions.like(
                target_type, target_id, member["userId"], str(member.get("role")), _op_id(idempotency_key)
            )
        except (InteractionError, LibraryError, OneDriveError, NotAuthorizedError) as exc:
            raise _library_http(exc) from exc

    @router.delete("/api/v1/interactions/{target_type}/{target_id}/like")
    async def unlike(
        target_type: str,
        target_id: str,
        request: Request,
        authorization: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> dict:
        member, _ = await current_member(request, authorization)
        await _write_guard(request, authorization, member["userId"])
        try:
            return await interactions.unlike(
                target_type, target_id, member["userId"], str(member.get("role")), _op_id(idempotency_key)
            )
        except (InteractionError, LibraryError, OneDriveError, NotAuthorizedError) as exc:
            raise _library_http(exc) from exc

    @router.post("/api/v1/interactions/{target_type}/{target_id}/comments")
    async def add_comment(
        target_type: str,
        target_id: str,
        body: CommentBody,
        request: Request,
        authorization: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> dict:
        member, _ = await current_member(request, authorization)
        await _write_guard(request, authorization, member["userId"])
        try:
            return await interactions.add_comment(
                target_type,
                target_id,
                member["userId"],
                str(member.get("role")),
                _op_id(idempotency_key),
                comment_id=body.id,
                body=body.body,
                parent_id=body.parentId,
            )
        except (InteractionError, LibraryError, OneDriveError, NotAuthorizedError) as exc:
            raise _library_http(exc) from exc

    @router.patch("/api/v1/interactions/{target_type}/{target_id}/comments/{comment_id}")
    async def edit_comment(
        target_type: str,
        target_id: str,
        comment_id: str,
        body: CommentEditBody,
        request: Request,
        authorization: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> dict:
        member, _ = await current_member(request, authorization)
        await _write_guard(request, authorization, member["userId"])
        try:
            return await interactions.edit_comment(
                target_type,
                target_id,
                member["userId"],
                str(member.get("role")),
                _op_id(idempotency_key),
                comment_id,
                body.body,
            )
        except (InteractionError, LibraryError, OneDriveError, NotAuthorizedError) as exc:
            raise _library_http(exc) from exc

    @router.delete("/api/v1/interactions/{target_type}/{target_id}/comments/{comment_id}")
    async def delete_comment(
        target_type: str,
        target_id: str,
        comment_id: str,
        request: Request,
        authorization: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> dict:
        member, _ = await current_member(request, authorization)
        await _write_guard(request, authorization, member["userId"])
        try:
            return await interactions.delete_comment(
                target_type,
                target_id,
                member["userId"],
                str(member.get("role")),
                _op_id(idempotency_key),
                comment_id,
            )
        except (InteractionError, LibraryError, OneDriveError, NotAuthorizedError) as exc:
            raise _library_http(exc) from exc

    return router


def _bearer(authorization: str | None) -> str | None:
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",", 1)[0].strip()
    if request.client:
        return request.client.host
    return "unknown"


def _payload_etag(payload: dict[str, Any]) -> str:
    raw = str(payload.get("revision") or payload.get("catalogVersion") or 0)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return f'"{digest}"'


def _etag_matches(header: str, etag: str) -> bool:
    candidates = [part.strip() for part in header.split(",")]
    normalized = etag.strip()
    return any(part == normalized or part.strip('"') == normalized.strip('"') for part in candidates)


def _library_http(exc: Exception) -> HTTPException:
    if isinstance(exc, (LibraryError, InteractionError, AuthError)):
        return HTTPException(status_code=exc.status_code, detail=exc.detail)
    if isinstance(exc, NotAuthorizedError):
        return HTTPException(status_code=503, detail="OneDrive is not connected")
    if isinstance(exc, OneDriveError):
        return HTTPException(status_code=502, detail=exc.message)
    return HTTPException(status_code=500, detail="internal error")
