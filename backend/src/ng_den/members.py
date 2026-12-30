"""Family members and credentials stored as OneDrive JSON."""

from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from ng_den.family_auth import (
    DUMMY_PASSWORD_HASH,
    AuthError,
    generate_initial_password,
    hash_password,
    validate_password,
    verify_password,
)
from ng_den.ids import new_id
from ng_den.json_store import load_json, load_json_record, read_json, save_json
from ng_den.onedrive import ConflictError, OneDriveAdapter

TAIPEI_TZ = timezone(timedelta(hours=8))
USERNAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
ROLES = ("owner", "admin", "member", "viewer")
HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

Role = Literal["owner", "admin", "member", "viewer"]


def _now_iso() -> str:
    return datetime.now(TAIPEI_TZ).isoformat()


def public_member(member: dict[str, Any]) -> dict[str, Any]:
    return {
        "userId": member["userId"],
        "displayName": member.get("displayName"),
        "avatarColor": member.get("avatarColor"),
    }


def me_payload(member: dict[str, Any], credential: dict[str, Any] | None) -> dict[str, Any]:
    return {
        "userId": member["userId"],
        "username": member.get("username"),
        "displayName": member.get("displayName"),
        "avatarColor": member.get("avatarColor"),
        "role": member.get("role"),
        "status": member.get("status"),
        "mustChangePassword": bool((credential or {}).get("mustChangePassword")),
    }


class MemberStore:
    def __init__(self, adapter: OneDriveAdapter, root: str, *, cache_ttl: float = 60.0) -> None:
        self.adapter = adapter
        self.root = root.rstrip("/") or "/ng-den"
        self.members_path = f"{self.root}/UserData/members.json"
        self.credentials_path = f"{self.root}/System/credentials.json"
        self.cache_ttl = cache_ttl
        self._members: dict[str, Any] | None = None
        self._credentials: dict[str, Any] | None = None
        self._credentials_etag: str | None = None
        self._credentials_item_id: str | None = None
        self._loaded_at = 0.0
        self._loading: asyncio.Task[tuple[dict[str, Any], dict[str, Any]]] | None = None

    def invalidate(self) -> None:
        self._members = None
        self._credentials = None
        self._loaded_at = 0.0
        # A load that began before this may hold old data.
        self._loading = None

    def cache_is_fresh(self) -> bool:
        return (
            self._members is not None
            and self._credentials is not None
            and (self.cache_ttl <= 0 or time.monotonic() - self._loaded_at <= self.cache_ttl)
        )

    async def members_doc(self) -> dict[str, Any]:
        members, _ = await self._ensure_cache()
        return members

    async def credentials_doc(self) -> dict[str, Any]:
        _, credentials = await self._ensure_cache()
        return credentials

    async def list_members(self) -> list[dict[str, Any]]:
        doc = await self.members_doc()
        return [row for row in doc.get("members", []) if isinstance(row, dict)]

    async def find_by_id(self, user_id: str) -> dict[str, Any] | None:
        for member in await self.list_members():
            if member.get("userId") == user_id:
                return member
        return None

    async def find_by_username(self, username: str) -> dict[str, Any] | None:
        needle = username.strip().lower()
        for member in await self.list_members():
            if str(member.get("username") or "").lower() == needle:
                return member
        return None

    async def credential_for(self, user_id: str) -> dict[str, Any] | None:
        doc = await self.credentials_doc()
        row = (doc.get("credentials") or {}).get(user_id)
        return row if isinstance(row, dict) else None

    async def create_user(
        self,
        *,
        username: str,
        display_name: str,
        role: Role,
        avatar_color: str = "#3b6ea5",
        password: str | None = None,
    ) -> tuple[dict[str, Any], str]:
        username = username.strip().lower()
        if not USERNAME_RE.match(username) or len(username) > 32:
            raise AuthError(400, "username must be lowercase kebab-case")
        if role not in ROLES:
            raise AuthError(400, "invalid role")
        if not display_name.strip():
            raise AuthError(400, "display name is required")
        if not HEX_COLOR_RE.match(avatar_color):
            raise AuthError(400, "avatar color must be #RRGGBB")
        initial = password or generate_initial_password()
        validate_password(initial, username)
        members = await self._load_members_fresh()
        if any(str(row.get("username") or "").lower() == username for row in members["members"]):
            raise AuthError(409, "username already exists")
        if role == "owner" and any(row.get("role") == "owner" for row in members["members"]):
            raise AuthError(409, "owner already exists")
        user_id = new_id("usr")
        now = _now_iso()
        member = {
            "userId": user_id,
            "displayName": display_name.strip(),
            "avatarColor": avatar_color,
            "username": username,
            "role": role,
            "status": "active",
            "createdAt": now,
        }
        members["members"].append(member)
        members["revision"] = int(members.get("revision") or 0) + 1
        await self._write_members(members)
        credentials = await self._load_credentials_fresh()
        credentials["credentials"][user_id] = {
            "passwordHash": hash_password(initial),
            "mustChangePassword": True,
            "passwordChangedAt": now,
            "tokenVersion": 1,
            "failedLoginCount": 0,
            "lockedUntil": None,
        }
        credentials["revision"] = int(credentials.get("revision") or 0) + 1
        await self._write_credentials(credentials)
        return member, initial

    async def reset_password(self, username: str) -> str:
        member = await self._require_username(username)
        initial = generate_initial_password()
        await self._update_credential(
            member["userId"],
            lambda row: {
                **row,
                "passwordHash": hash_password(initial),
                "mustChangePassword": True,
                "passwordChangedAt": _now_iso(),
                "tokenVersion": int(row.get("tokenVersion") or 1) + 1,
                "failedLoginCount": 0,
                "lockedUntil": None,
            },
        )
        return initial

    async def set_role(self, username: str, role: Role, *, actor_role: Role = "owner") -> dict[str, Any]:
        if role not in ROLES or role == "owner":
            raise AuthError(400, "role must be admin, member, or viewer")
        member = await self._require_username(username)
        if member.get("role") == "owner":
            raise AuthError(403, "cannot change the owner role")
        if actor_role == "admin" and member.get("role") == "owner":
            raise AuthError(403, "admin cannot change the owner")
        members = await self._load_members_fresh()
        for row in members["members"]:
            if row.get("userId") == member["userId"]:
                row["role"] = role
        members["revision"] = int(members.get("revision") or 0) + 1
        await self._write_members(members)
        updated = await self.find_by_id(member["userId"])
        assert updated is not None
        return updated

    async def disable(self, username: str) -> dict[str, Any]:
        member = await self._require_username(username)
        if member.get("role") == "owner":
            raise AuthError(403, "cannot disable the owner")
        members = await self._load_members_fresh()
        for row in members["members"]:
            if row.get("userId") == member["userId"]:
                row["status"] = "disabled"
        members["revision"] = int(members.get("revision") or 0) + 1
        await self._write_members(members)
        await self._update_credential(
            member["userId"],
            lambda row: {**row, "tokenVersion": int(row.get("tokenVersion") or 1) + 1},
        )
        updated = await self.find_by_id(member["userId"])
        assert updated is not None
        return updated

    async def change_password(self, user_id: str, old_password: str, new_password: str) -> dict[str, Any]:
        member = await self.find_by_id(user_id)
        if member is None:
            raise AuthError(401, "無效的登入狀態")
        credential = await self.credential_for(user_id)
        if credential is None or not verify_password(str(credential.get("passwordHash") or ""), old_password):
            raise AuthError(401, GENERIC_PASSWORD_ERROR)
        validate_password(new_password, str(member.get("username") or ""))
        await self._update_credential(
            user_id,
            lambda row: {
                **row,
                "passwordHash": hash_password(new_password),
                "mustChangePassword": False,
                "passwordChangedAt": _now_iso(),
                "tokenVersion": int(row.get("tokenVersion") or 1) + 1,
                "failedLoginCount": 0,
                "lockedUntil": None,
            },
        )
        updated = await self.credential_for(user_id)
        assert updated is not None
        return updated

    async def update_profile(
        self, user_id: str, *, display_name: str | None = None, avatar_color: str | None = None
    ) -> dict[str, Any]:
        if display_name is not None and not display_name.strip():
            raise AuthError(400, "display name is required")
        if avatar_color is not None and not HEX_COLOR_RE.match(avatar_color):
            raise AuthError(400, "avatar color must be #RRGGBB")
        members = await self._load_members_fresh()
        found = False
        for row in members["members"]:
            if row.get("userId") == user_id:
                if display_name is not None:
                    row["displayName"] = display_name.strip()
                if avatar_color is not None:
                    row["avatarColor"] = avatar_color
                found = True
        if not found:
            raise AuthError(404, "member not found")
        members["revision"] = int(members.get("revision") or 0) + 1
        await self._write_members(members)
        updated = await self.find_by_id(user_id)
        assert updated is not None
        return updated

    async def record_login_failure(self, user_id: str, *, max_failures: int, lock_sec: int) -> None:
        def mutate(row: dict[str, Any]) -> dict[str, Any]:
            count = int(row.get("failedLoginCount") or 0) + 1
            locked_until = row.get("lockedUntil")
            if count >= max_failures:
                locked_until = (datetime.now(timezone.utc) + timedelta(seconds=lock_sec)).isoformat()
                count = 0
            return {**row, "failedLoginCount": count, "lockedUntil": locked_until}

        if await self.credential_for(user_id) is None:
            return
        await self._update_credential(user_id, mutate)

    async def record_login_success(self, user_id: str) -> None:
        credential = await self.credential_for(user_id)
        if credential is None:
            return
        if int(credential.get("failedLoginCount") or 0) == 0 and not credential.get("lockedUntil"):
            return
        await self._update_credential(
            user_id,
            lambda row: {**row, "failedLoginCount": 0, "lockedUntil": None},
        )

    def password_matches(self, credential: dict[str, Any] | None, password: str) -> bool:
        password_hash = str((credential or {}).get("passwordHash") or DUMMY_PASSWORD_HASH)
        return verify_password(password_hash, password) and credential is not None

    def is_locked(self, credential: dict[str, Any] | None) -> bool:
        locked_until = (credential or {}).get("lockedUntil")
        if not isinstance(locked_until, str) or not locked_until:
            return False
        try:
            until = datetime.fromisoformat(locked_until)
        except ValueError:
            return False
        if until.tzinfo is None:
            until = until.replace(tzinfo=timezone.utc)
        return until > datetime.now(timezone.utc)

    async def _require_username(self, username: str) -> dict[str, Any]:
        self.invalidate()
        member = await self.find_by_username(username)
        if member is None:
            raise AuthError(404, "member not found")
        return member

    async def _ensure_cache(self) -> tuple[dict[str, Any], dict[str, Any]]:
        if self._members is not None and self._credentials is not None and self.cache_is_fresh():
            return self._members, self._credentials
        loop = asyncio.get_running_loop()
        task = self._loading
        # Concurrent callers share one load.
        if task is None or task.done() or task.get_loop() is not loop:
            task = loop.create_task(self._load_cache())
            task.add_done_callback(self._load_done)
            self._loading = task
        return await asyncio.shield(task)

    def _load_done(self, task: asyncio.Task[tuple[dict[str, Any], dict[str, Any]]]) -> None:
        if self._loading is task:
            self._loading = None
        if not task.cancelled():
            task.exception()  # Mark retrieved even if every caller left.

    async def _load_cache(self) -> tuple[dict[str, Any], dict[str, Any]]:
        # Read-only: writes look up their own eTag first.
        members_raw, credentials_raw = await asyncio.gather(
            read_json(self.adapter, self.members_path, _empty_members()),
            read_json(self.adapter, self.credentials_path, _empty_credentials()),
        )
        members = _normalize_members(members_raw)
        credentials = _normalize_credentials(credentials_raw)
        if self._loading is asyncio.current_task():
            self._members = members
            self._credentials = credentials
            self._loaded_at = time.monotonic()
        return members, credentials

    async def _load_members_fresh(self) -> dict[str, Any]:
        self.invalidate()
        return dict(await self.members_doc()) | {"members": list((await self.members_doc())["members"])}

    async def _load_credentials_fresh(self) -> dict[str, Any]:
        self.invalidate()
        doc = await self.credentials_doc()
        return {
            "schemaVersion": 1,
            "revision": int(doc.get("revision") or 0),
            "credentials": dict(doc.get("credentials") or {}),
        }

    async def _write_members(self, payload: dict[str, Any]) -> None:
        payload = _normalize_members(payload)
        await self._write_with_retry(self.members_path, payload, _empty_members())
        self.invalidate()

    async def _write_credentials(self, payload: dict[str, Any]) -> None:
        payload = _normalize_credentials(payload)
        await self._write_with_retry(self.credentials_path, payload, _empty_credentials())
        self.invalidate()

    async def _update_credential(self, user_id: str, mutator) -> None:
        last: ConflictError | None = None
        for _ in range(6):
            doc, etag, item_id = await load_json_record(
                self.adapter,
                self.credentials_path,
                _empty_credentials(),
                item_id=self._credentials_item_id,
                etag=self._credentials_etag,
            )
            if item_id:
                self._credentials_item_id = item_id
            if etag is None and item_id:
                item = await self.adapter.get_item_by_id(item_id)
                etag = item.e_tag
            doc = _normalize_credentials(doc)
            current = doc["credentials"].get(user_id)
            if not isinstance(current, dict):
                raise AuthError(404, "member not found")
            doc["credentials"][user_id] = mutator(dict(current))
            doc["revision"] = int(doc.get("revision") or 0) + 1
            try:
                saved = await save_json(
                    self.adapter,
                    self.credentials_path,
                    doc,
                    if_match=etag,
                    ensure_parent=False,
                )
                self._loading = None
                self._credentials = doc
                self._credentials_etag = saved.e_tag or etag
                if saved.id:
                    self._credentials_item_id = saved.id
                if self._members is not None:
                    self._loaded_at = time.monotonic()
                else:
                    self.invalidate()
                return
            except ConflictError as exc:
                last = exc
                self._credentials_etag = None
        raise last or ConflictError(412, "eTag conflict while writing credentials")

    async def _write_with_retry(self, path: str, payload: dict[str, Any], default: dict[str, Any]) -> None:
        last: ConflictError | None = None
        for _ in range(6):
            _, etag = await load_json(self.adapter, path, default)
            try:
                await save_json(self.adapter, path, payload, if_match=etag, ensure_parent=False)
                return
            except ConflictError as exc:
                last = exc
                payload = dict(payload)
                payload["revision"] = int(payload.get("revision") or 0)
        raise last or ConflictError(412, f"eTag conflict while writing {path}")


GENERIC_PASSWORD_ERROR = "帳號或密碼錯誤"


def _empty_members() -> dict[str, Any]:
    return {"schemaVersion": 1, "revision": 0, "members": []}


def _empty_credentials() -> dict[str, Any]:
    return {"schemaVersion": 1, "revision": 0, "credentials": {}}


def _normalize_members(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        return _empty_members()
    members = []
    for row in data.get("members") or data.get("items") or []:
        if not isinstance(row, dict):
            continue
        user_id = row.get("userId") or row.get("id") or row.get("memberId")
        username = row.get("username") or row.get("handle") or row.get("memberHandle")
        if not isinstance(user_id, str) or not isinstance(username, str):
            continue
        members.append(
            {
                **row,
                "userId": user_id,
                "username": username,
                "displayName": row.get("displayName") or row.get("memberName") or username,
                "avatarColor": row.get("avatarColor") or "#3b6ea5",
                "role": row.get("role") or "member",
                "status": row.get("status") or "active",
            }
        )
    return {"schemaVersion": 1, "revision": int(data.get("revision") or 0), "members": members}


def _normalize_credentials(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        return _empty_credentials()
    credentials = data.get("credentials") if isinstance(data.get("credentials"), dict) else {}
    return {
        "schemaVersion": 1,
        "revision": int(data.get("revision") or 0),
        "credentials": {key: value for key, value in credentials.items() if isinstance(value, dict)},
    }
