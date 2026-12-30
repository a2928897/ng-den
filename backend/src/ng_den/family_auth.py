"""Family member password hashing, JWT issue/verify, and refresh sessions."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from ng_den.ids import new_id
from ng_den.json_store import load_json_record, read_json, save_json
from ng_den.onedrive import ConflictError, OneDriveAdapter

PASSWORD_HASHER = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
DUMMY_PASSWORD_HASH = PASSWORD_HASHER.hash("dummy-password-not-used")

COMMON_PASSWORDS = {
    "password",
    "password1",
    "password123",
    "12345678",
    "123456789",
    "1234567890",
    "qwertyui",
    "qwerty123",
    "abcdefgh",
    "iloveyou",
    "letmein1",
}

SESSIONS_PATH_SUFFIX = "/System/refresh-sessions.json"
GENERIC_LOGIN_ERROR = "帳號或密碼錯誤"


class AuthError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def hash_password(password: str) -> str:
    return PASSWORD_HASHER.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return PASSWORD_HASHER.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def validate_password(password: str, username: str) -> None:
    if len(password) < 8:
        raise AuthError(400, "密碼至少需要 8 個字元")
    if password.casefold() == username.casefold():
        raise AuthError(400, "密碼不可與帳號相同")
    if password.casefold() in COMMON_PASSWORDS:
        raise AuthError(400, "密碼過於常見")


def generate_initial_password() -> str:
    return secrets.token_urlsafe(12)


def hash_jti(jti: str) -> str:
    return hashlib.sha256(jti.encode("utf-8")).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def issue_token(
    secret: str,
    *,
    user_id: str,
    role: str,
    token_version: int,
    token_type: Literal["access", "refresh"],
    ttl_sec: int,
    jti: str | None = None,
) -> str:
    issued = _now()
    payload: dict[str, Any] = {
        "sub": user_id,
        "role": role,
        "tokenVersion": token_version,
        "typ": token_type,
        "iat": int(issued.timestamp()),
        "exp": int((issued + timedelta(seconds=ttl_sec)).timestamp()),
    }
    if jti:
        payload["jti"] = jti
    return jwt.encode(payload, secret, algorithm="HS256")


def decode_token(secret: str, token: str, expected_type: Literal["access", "refresh"]) -> dict[str, Any]:
    try:
        payload = jwt.decode(token, secret, algorithms=["HS256"])
    except jwt.ExpiredSignatureError as exc:
        raise AuthError(401, "登入已過期") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthError(401, "無效的登入狀態") from exc
    if payload.get("typ") != expected_type or not isinstance(payload.get("sub"), str):
        raise AuthError(401, "無效的登入狀態")
    return payload


class RefreshSessionStore:
    def __init__(self, adapter: OneDriveAdapter, root: str) -> None:
        self.adapter = adapter
        self.path = f"{root.rstrip('/')}{SESSIONS_PATH_SUFFIX}"
        self._item_id: str | None = None
        self._etag: str | None = None

    def _empty(self) -> dict[str, Any]:
        return {"schemaVersion": 1, "revision": 0, "sessions": {}}

    async def _load(self) -> tuple[Any, str | None]:
        data, etag, item_id = await load_json_record(
            self.adapter,
            self.path,
            self._empty(),
            item_id=self._item_id,
            etag=self._etag,
        )
        if item_id:
            self._item_id = item_id
        if etag is None and item_id:
            item = await self.adapter.get_item_by_id(item_id)
            etag = item.e_tag
        self._etag = etag
        return data, etag

    async def record(self, jti: str, user_id: str, expires_at: datetime) -> None:
        await self._mutate(lambda data: self._record(data, jti, user_id, expires_at))

    async def is_active(self, jti: str, user_id: str) -> bool:
        data = await read_json(self.adapter, self.path, self._empty())
        if not isinstance(data, dict):
            return False
        session = (data.get("sessions") or {}).get(hash_jti(jti))
        if not isinstance(session, dict):
            return False
        if session.get("userId") != user_id or session.get("revokedAt"):
            return False
        expires = session.get("expiresAt")
        if isinstance(expires, str):
            try:
                expiry = datetime.fromisoformat(expires)
            except ValueError:
                return False
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            if expiry <= _now():
                return False
        return True

    async def revoke(self, jti: str) -> None:
        await self._mutate(lambda data: self._revoke(data, jti))

    async def revoke_user(self, user_id: str) -> None:
        await self._mutate(lambda data: self._revoke_user(data, user_id))

    def _record(self, data: Any, jti: str, user_id: str, expires_at: datetime) -> tuple[dict[str, Any], None]:
        payload = data if isinstance(data, dict) else self._empty()
        sessions = dict(payload.get("sessions") or {})
        self._prune(sessions)
        sessions[hash_jti(jti)] = {
            "userId": user_id,
            "expiresAt": expires_at.isoformat(),
            "revokedAt": None,
        }
        payload["schemaVersion"] = 1
        payload["revision"] = int(payload.get("revision") or 0) + 1
        payload["sessions"] = sessions
        return payload, None

    def _revoke(self, data: Any, jti: str) -> tuple[dict[str, Any], None]:
        payload = data if isinstance(data, dict) else self._empty()
        sessions = dict(payload.get("sessions") or {})
        key = hash_jti(jti)
        if key in sessions and isinstance(sessions[key], dict):
            sessions[key] = {**sessions[key], "revokedAt": _now().isoformat()}
        payload["sessions"] = sessions
        payload["revision"] = int(payload.get("revision") or 0) + 1
        return payload, None

    def _revoke_user(self, data: Any, user_id: str) -> tuple[dict[str, Any], None]:
        payload = data if isinstance(data, dict) else self._empty()
        sessions = dict(payload.get("sessions") or {})
        now = _now().isoformat()
        for key, session in list(sessions.items()):
            if isinstance(session, dict) and session.get("userId") == user_id:
                sessions[key] = {**session, "revokedAt": now}
        payload["sessions"] = sessions
        payload["revision"] = int(payload.get("revision") or 0) + 1
        return payload, None

    def _prune(self, sessions: dict[str, Any]) -> None:
        now = _now()
        for key, session in list(sessions.items()):
            if not isinstance(session, dict):
                sessions.pop(key, None)
                continue
            expires = session.get("expiresAt")
            if not isinstance(expires, str):
                continue
            try:
                expiry = datetime.fromisoformat(expires)
            except ValueError:
                sessions.pop(key, None)
                continue
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            if expiry <= now:
                sessions.pop(key, None)

    async def _mutate(self, mutator) -> None:
        last: ConflictError | None = None
        for _ in range(6):
            data, etag = await self._load()
            payload, _ = mutator(data)
            try:
                saved = await save_json(
                    self.adapter, self.path, payload, if_match=etag, ensure_parent=False
                )
                if saved.id:
                    self._item_id = saved.id
                self._etag = saved.e_tag or etag
                return
            except ConflictError as exc:
                last = exc
                self._etag = None
        raise last or ConflictError(412, "eTag conflict while writing refresh sessions")


def new_refresh_jti() -> str:
    return new_id("op")
