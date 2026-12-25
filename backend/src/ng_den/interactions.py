"""Likes, comments, and yearly interaction summaries stored in OneDrive."""

from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from ng_den.json_store import load_json, save_json
from ng_den.library import LibraryService
from ng_den.onedrive import ConflictError, OneDriveAdapter

TAIPEI_TZ = timezone(timedelta(hours=8))
COMMENT_ID_RE = re.compile(r"^cmt_[0-9A-HJKMNP-TV-Z]{26}$")
OP_ID_RE = re.compile(r"^op_[0-9A-HJKMNP-TV-Z]{26}$")
TARGET_ID_RE = re.compile(r"^(img|art)_[0-9A-HJKMNP-TV-Z]{26}$")
MAX_COMMENT_CHARS = 1000
RECENT_OP_LIMIT = 200
WRITE_ROLES = {"owner", "admin", "member"}
MODERATE_ROLES = {"owner", "admin"}


class InteractionError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class InteractionService:
    def __init__(
        self,
        adapter: OneDriveAdapter,
        library: LibraryService,
        root: str,
        *,
        summary_cache_ttl: float = 10.0,
    ) -> None:
        self.adapter = adapter
        self.library = library
        self.root = root.rstrip("/") or "/ng-den"
        self.summary_cache_ttl = summary_cache_ttl
        self._summary_cache: dict[int, tuple[float, dict[str, Any], str | None]] = {}

    async def get_file(self, target_type: str, target_id: str, user_id: str) -> tuple[dict[str, Any], str | None]:
        item = await self._require_target(target_type, target_id, user_id)
        year = _year_of(item)
        path = self._file_path(year, target_id)
        data, etag = await load_json(self.adapter, path, None)
        if data is None:
            empty = _empty_file(target_type, target_id)
            return empty, '"0"'
        if not isinstance(data, dict):
            raise InteractionError(500, "interaction file is not readable")
        return data, etag

    async def get_summary(self, year: int, user_id: str) -> tuple[dict[str, Any], str | None]:
        cached = self._summary_cache.get(year)
        now = time.monotonic()
        if cached and now - cached[0] <= self.summary_cache_ttl:
            payload, etag = cached[1], cached[2]
        else:
            path = self._summary_path(year)
            data, etag = await load_json(self.adapter, path, _empty_summary(year))
            payload = data if isinstance(data, dict) else _empty_summary(year)
            self._summary_cache[year] = (now, payload, etag)
        visible = {}
        for content_id, summary in (payload.get("items") or {}).items():
            item = await self.library.locate(str(content_id), user_id)
            if item is not None:
                visible[content_id] = summary
        filtered = {
            "schemaVersion": 1,
            "year": year,
            "revision": int(payload.get("revision") or 0),
            "items": visible,
        }
        return filtered, etag or f'"{filtered["revision"]}"'

    async def like(
        self, target_type: str, target_id: str, user_id: str, role: str, op_id: str
    ) -> dict[str, Any]:
        self._require_write(role)
        self._require_op(op_id)
        return await self._mutate(target_type, target_id, user_id, op_id, lambda doc: _apply_like(doc, user_id, True))

    async def unlike(
        self, target_type: str, target_id: str, user_id: str, role: str, op_id: str
    ) -> dict[str, Any]:
        self._require_write(role)
        self._require_op(op_id)
        return await self._mutate(target_type, target_id, user_id, op_id, lambda doc: _apply_like(doc, user_id, False))

    async def add_comment(
        self,
        target_type: str,
        target_id: str,
        user_id: str,
        role: str,
        op_id: str,
        *,
        comment_id: str,
        body: str,
        parent_id: str | None,
    ) -> dict[str, Any]:
        self._require_write(role)
        self._require_op(op_id)
        if not COMMENT_ID_RE.match(comment_id):
            raise InteractionError(400, "comment id must be cmt_ULID")
        text = _clean_body(body)
        return await self._mutate(
            target_type,
            target_id,
            user_id,
            op_id,
            lambda doc: _apply_add_comment(doc, user_id, comment_id, text, parent_id),
        )

    async def edit_comment(
        self,
        target_type: str,
        target_id: str,
        user_id: str,
        role: str,
        op_id: str,
        comment_id: str,
        body: str,
    ) -> dict[str, Any]:
        self._require_write(role)
        self._require_op(op_id)
        text = _clean_body(body)
        return await self._mutate(
            target_type,
            target_id,
            user_id,
            op_id,
            lambda doc: _apply_edit_comment(doc, user_id, comment_id, text),
        )

    async def delete_comment(
        self,
        target_type: str,
        target_id: str,
        user_id: str,
        role: str,
        op_id: str,
        comment_id: str,
    ) -> dict[str, Any]:
        self._require_write(role)
        self._require_op(op_id)
        return await self._mutate(
            target_type,
            target_id,
            user_id,
            op_id,
            lambda doc: _apply_delete_comment(doc, user_id, role, comment_id),
        )

    async def _mutate(self, target_type: str, target_id: str, user_id: str, op_id: str, apply) -> dict[str, Any]:
        item = await self._require_target(target_type, target_id, user_id)
        year = _year_of(item)
        path = self._file_path(year, target_id)
        last: ConflictError | None = None
        for _ in range(6):
            data, etag = await load_json(self.adapter, path, None)
            doc = data if isinstance(data, dict) else _empty_file(target_type, target_id)
            if op_id in (doc.get("recentOpIds") or []):
                return doc
            apply(doc)
            doc["updatedAt"] = _now_iso()
            doc["revision"] = int(doc.get("revision") or 0) + 1
            recent = [value for value in (doc.get("recentOpIds") or []) if isinstance(value, str)]
            recent.append(op_id)
            doc["recentOpIds"] = recent[-RECENT_OP_LIMIT:]
            try:
                await save_json(self.adapter, path, doc, if_match=etag)
                await self._write_summary(year, target_id, doc)
                return doc
            except ConflictError as exc:
                last = exc
        raise last or ConflictError(412, "eTag conflict while writing interactions")

    async def _write_summary(self, year: int, target_id: str, doc: dict[str, Any]) -> None:
        path = self._summary_path(year)
        last: ConflictError | None = None
        for _ in range(6):
            data, etag = await load_json(self.adapter, path, _empty_summary(year))
            summary = data if isinstance(data, dict) else _empty_summary(year)
            items = dict(summary.get("items") or {})
            items[target_id] = _summary_entry(doc)
            summary["schemaVersion"] = 1
            summary["year"] = year
            summary["revision"] = int(summary.get("revision") or 0) + 1
            summary["items"] = items
            try:
                await save_json(self.adapter, path, summary, if_match=etag)
                self._summary_cache.pop(year, None)
                return
            except ConflictError as exc:
                last = exc
        raise last or ConflictError(412, "eTag conflict while writing interaction summary")

    async def _require_target(self, target_type: str, target_id: str, user_id: str) -> dict[str, Any]:
        if target_type not in {"image", "article"}:
            raise InteractionError(400, "targetType must be image or article")
        if not TARGET_ID_RE.match(target_id):
            raise InteractionError(400, "invalid target id")
        expected = "img" if target_type == "image" else "art"
        if not target_id.startswith(expected + "_"):
            raise InteractionError(400, "targetType does not match targetId")
        item = await self.library.locate(target_id, user_id)
        if item is None:
            raise InteractionError(404, "content not found")
        return item

    def _require_write(self, role: str) -> None:
        if role not in WRITE_ROLES:
            raise InteractionError(403, "permission denied")

    def _require_op(self, op_id: str) -> None:
        if not OP_ID_RE.match(op_id):
            raise InteractionError(400, "Idempotency-Key must be op_ULID")

    def _file_path(self, year: int, target_id: str) -> str:
        return f"{self.root}/UserData/Interactions/{year}/{target_id}.json"

    def _summary_path(self, year: int) -> str:
        return f"{self.root}/UserData/Interactions/interaction-summary-{year}.json"


def _empty_file(target_type: str, target_id: str) -> dict[str, Any]:
    return {
        "schemaVersion": 1,
        "targetType": target_type,
        "targetId": target_id,
        "revision": 0,
        "updatedAt": None,
        "likes": [],
        "comments": [],
        "recentOpIds": [],
    }


def _empty_summary(year: int) -> dict[str, Any]:
    return {"schemaVersion": 1, "year": year, "revision": 0, "items": {}}


def _apply_like(doc: dict[str, Any], user_id: str, liked: bool) -> None:
    likes = [row for row in (doc.get("likes") or []) if isinstance(row, dict)]
    exists = any(row.get("userId") == user_id for row in likes)
    if liked and not exists:
        likes.append({"userId": user_id, "createdAt": _now_iso()})
    if not liked:
        likes = [row for row in likes if row.get("userId") != user_id]
    doc["likes"] = likes


def _apply_add_comment(
    doc: dict[str, Any], user_id: str, comment_id: str, body: str, parent_id: str | None
) -> None:
    comments = [row for row in (doc.get("comments") or []) if isinstance(row, dict)]
    if any(row.get("id") == comment_id for row in comments):
        return
    if parent_id is not None:
        parent = next((row for row in comments if row.get("id") == parent_id), None)
        if parent is None:
            raise InteractionError(400, "parent comment not found")
        if parent.get("parentId"):
            raise InteractionError(400, "only one reply level is allowed")
    now = _now_iso()
    comments.append(
        {
            "id": comment_id,
            "parentId": parent_id,
            "authorId": user_id,
            "body": body,
            "createdAt": now,
            "updatedAt": now,
            "deletedAt": None,
            "deletedBy": None,
        }
    )
    doc["comments"] = comments


def _apply_edit_comment(doc: dict[str, Any], user_id: str, comment_id: str, body: str) -> None:
    comments = [row for row in (doc.get("comments") or []) if isinstance(row, dict)]
    comment = next((row for row in comments if row.get("id") == comment_id), None)
    if comment is None or comment.get("deletedAt"):
        raise InteractionError(404, "comment not found")
    if comment.get("authorId") != user_id:
        raise InteractionError(403, "permission denied")
    comment["body"] = body
    comment["updatedAt"] = _now_iso()
    doc["comments"] = comments


def _apply_delete_comment(doc: dict[str, Any], user_id: str, role: str, comment_id: str) -> None:
    comments = [row for row in (doc.get("comments") or []) if isinstance(row, dict)]
    comment = next((row for row in comments if row.get("id") == comment_id), None)
    if comment is None:
        raise InteractionError(404, "comment not found")
    if comment.get("authorId") != user_id and role not in MODERATE_ROLES:
        raise InteractionError(403, "permission denied")
    if not comment.get("deletedAt"):
        comment["deletedAt"] = _now_iso()
        comment["deletedBy"] = user_id
        comment["updatedAt"] = comment["deletedAt"]
    doc["comments"] = comments


def _summary_entry(doc: dict[str, Any]) -> dict[str, Any]:
    comments = [row for row in (doc.get("comments") or []) if isinstance(row, dict) and not row.get("deletedAt")]
    last_comment = None
    for row in comments:
        created = row.get("createdAt")
        if isinstance(created, str) and (last_comment is None or created > last_comment):
            last_comment = created
    return {
        "likedBy": [row.get("userId") for row in (doc.get("likes") or []) if isinstance(row, dict)],
        "commentCount": len(comments),
        "lastCommentAt": last_comment,
        "revision": int(doc.get("revision") or 0),
    }


def _clean_body(body: str) -> str:
    text = body.strip()
    if not text:
        raise InteractionError(400, "comment body is required")
    if len(text) > MAX_COMMENT_CHARS:
        raise InteractionError(400, "comment body exceeds 1000 characters")
    return text


def _year_of(item: dict[str, Any]) -> int:
    created = datetime.fromisoformat(str(item["createdAt"]))
    if created.tzinfo is None:
        created = created.replace(tzinfo=TAIPEI_TZ)
    return created.astimezone(TAIPEI_TZ).year


def _now_iso() -> str:
    return datetime.now(TAIPEI_TZ).isoformat()
