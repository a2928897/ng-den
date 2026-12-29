"""Inbox → Content / Catalog archive job.

Reads paired Inbox bodies and sidecars, validates them, assigns or reuses a
Content ID, writes the visibility partition, updates the yearly catalog and
manifest, and only then deletes the Inbox copies. Failed items stay in Inbox
and are recorded in ``/System/ingestion-state.json``.

Images that share the same date folder, owner, visibility, and ``group.slug``
are archived as one grouped post once every ``order`` from 1 to ``total`` is
present. Incomplete groups stay in Inbox until the remaining images arrive.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

import httpx
from pydantic import ConfigDict, ValidationError

from ng_den.archive_lock import (
    DEFAULT_LOCK_TTL_SECONDS,
    DEFAULT_LOCK_WAIT_SECONDS,
    ArchiveLease,
    LeasedAdapter,
)
from ng_den.catalog_ids import record_catalog_file_ids
from ng_den.ids import new_id
from ng_den.tag_stats import rebuild_partition_tag_stats
from ng_den.ingest_validation import (
    ArticleMeta,
    GroupInfo,
    ImageMeta,
    SubmissionError,
    validate_article_body,
    validate_slug,
)
from ng_den.media import ImageDerivatives, build_image_derivatives
from ng_den.onedrive import (
    ConflictError,
    DriveItem,
    OneDriveAdapter,
    OneDriveError,
    is_retryable_error,
)

log = logging.getLogger("ng_den.archive")

TAIPEI_TZ = timezone(timedelta(hours=8))
DATE_FOLDER_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
FILENAME_RE = re.compile(
    r"^(?P<prefix>muse|grok|manual)--"
    r"(?P<handle>[a-z0-9]+(?:-[a-z0-9]+)*)--"
    r"(?P<visibility>private|family)--"
    r"(?P<slug>[a-z0-9]+(?:-[a-z0-9]+)*)"
    r"\.(?P<ext>md|png|jpg|jpeg|webp)$"
)
PREFIX_SOURCE = {
    "muse": "meta-muse",
    "grok": "grok-bot",
    "manual": "owner-upload",
}
IMAGE_EXTS = {"png", "jpg", "jpeg", "webp"}
MEMBER_ID_RE = re.compile(r"^usr_[0-9A-HJKMNP-TV-Z]{26}$")
STATE_PATH_SUFFIX = "/System/ingestion-state.json"
INBOX_DELETE_ATTEMPTS = 3
INBOX_DELETE_BACKOFF_SECONDS = 1.0

# Anything here fails one Inbox item or group and lets the run continue.
ITEM_ERRORS = (SubmissionError, OneDriveError, httpx.RequestError)


class ArchiveArticleMeta(ArticleMeta):
    model_config = ConfigDict(extra="allow")

    visibility: Literal["private", "family"] | None = None
    ownerMemberId: str | None = None
    submittedBy: dict[str, Any] | None = None
    integrity: dict[str, Any] | None = None


class ArchiveImageMeta(ImageMeta):
    model_config = ConfigDict(extra="allow")

    visibility: Literal["private", "family"] | None = None
    ownerMemberId: str | None = None
    submittedBy: dict[str, Any] | None = None
    integrity: dict[str, Any] | None = None


@dataclass
class ArchiveResult:
    archived: list[dict[str, str]] = field(default_factory=list)
    reused: list[dict[str, str]] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    # The time budget ran out with Inbox items still waiting.
    deferred: bool = False

    @property
    def needs_retry(self) -> bool:
        return self.deferred or any(error.get("retryable") for error in self.errors)

    def to_dict(self) -> dict[str, Any]:
        return {
            "archived": self.archived,
            "reused": self.reused,
            "skipped": self.skipped,
            "errors": self.errors,
            "deferred": self.deferred,
        }


@dataclass
class _ParsedName:
    prefix: str
    handle: str
    visibility: str
    slug: str
    ext: str
    basename: str
    filename: str


@dataclass
class _PreparedPair:
    day: str
    folder: str
    parsed: _ParsedName
    raw_meta: dict[str, Any]
    meta: ArticleMeta | ImageMeta
    source: str
    visibility: str
    owner_id: str
    body_hash: str
    key: str
    created_at: datetime
    kind: Literal["article", "image"]
    article_text: str | None
    derivatives: ImageDerivatives | None
    body_path: str
    meta_path: str

    @property
    def group(self) -> GroupInfo | None:
        if isinstance(self.meta, ImageMeta):
            return self.meta.group
        return None


class ArchiveJob:
    def __init__(
        self,
        adapter: OneDriveAdapter,
        root: str,
        *,
        min_age_seconds: float = 0,
        lock_ttl_seconds: float = DEFAULT_LOCK_TTL_SECONDS,
        lock_wait_seconds: float = DEFAULT_LOCK_WAIT_SECONDS,
        lock_renew_seconds: float | None = None,
        budget_seconds: float | None = None,
    ) -> None:
        self._base_adapter = adapter
        self.adapter = adapter
        self.root = root.rstrip("/") or "/ng-den"
        self.min_age_seconds = min_age_seconds
        self.lock_ttl_seconds = lock_ttl_seconds
        self.lock_wait_seconds = lock_wait_seconds
        self.lock_renew_seconds = lock_renew_seconds
        self.budget_seconds = budget_seconds
        self._deadline: float | None = None
        self._state_etag: str | None = None
        self._drive_id: str | None = None
        self._members_by_handle: dict[str, str] | None = None
        self._article_files_by_size: dict[int | None, list[str]] | None = None

    async def run(self) -> ArchiveResult:
        result = ArchiveResult()
        if self.budget_seconds is not None:
            self._deadline = time.monotonic() + self.budget_seconds
        self.adapter = self._base_adapter
        await self._ensure_roots()
        lease = ArchiveLease(self._base_adapter, self.root, self.lock_ttl_seconds)
        await lease.acquire(self.lock_wait_seconds)
        self.adapter = LeasedAdapter(self._base_adapter, lease)
        try:
            lease.start_renewal(self.lock_renew_seconds)
            # Reload after the cross-process lock so a writer that just
            # finished is visible before this run assigns Content IDs.
            state, self._state_etag = await self._load_state()
            inbox = f"{self.root}/Inbox"
            try:
                children = await self.adapter.list_children(inbox)
            except OneDriveError as exc:
                if exc.status_code == 404:
                    return result
                raise

            for child in sorted(children, key=lambda item: item.name):
                if not child.is_folder or not DATE_FOLDER_RE.match(child.name):
                    continue
                try:
                    await self._archive_day(child.name, state, result)
                except ITEM_ERRORS as exc:
                    self._record_error(state, result, f"{inbox}/{child.name}", exc)
                if result.deferred:
                    break

            await self._save_state(state)
            return result
        finally:
            await lease.release()

    def _out_of_time(self, result: ArchiveResult) -> bool:
        if self._deadline is not None and time.monotonic() >= self._deadline:
            result.deferred = True
        return result.deferred

    async def _archive_day(self, day: str, state: dict[str, Any], result: ArchiveResult) -> None:
        folder = f"{self.root}/Inbox/{day}"
        files = [item for item in await self.adapter.list_children(folder) if not item.is_folder]
        by_name = {item.name: item for item in files}
        bodies: dict[str, DriveItem] = {}
        sidecars: dict[str, DriveItem] = {}
        for item in files:
            if item.name.endswith(".meta.json"):
                sidecars[item.name[: -len(".meta.json")]] = item
            else:
                parsed = parse_inbox_filename(item.name)
                if parsed is None:
                    result.skipped.append({"path": f"{folder}/{item.name}", "reason": "unrecognized filename"})
                    continue
                bodies[parsed.basename] = item

        groups: dict[tuple[str, str, str, str], list[_PreparedPair]] = {}
        for basename, body in sorted(bodies.items()):
            if self._out_of_time(result):
                return
            sidecar = sidecars.pop(basename, None)
            inbox_path = f"{folder}/{body.name}"
            if sidecar is None:
                self._record_error(state, result, inbox_path, SubmissionError("missing sidecar"))
                continue
            if self._too_fresh(body) or self._too_fresh(sidecar):
                result.skipped.append({"path": inbox_path, "reason": "upload still settling"})
                continue
            try:
                prepared = await self._prepare_pair(day, folder, body, sidecar, by_name)
            except ITEM_ERRORS as exc:
                self._record_error(state, result, inbox_path, exc)
                continue
            group = prepared.group
            if group is not None:
                key = (day, prepared.owner_id, prepared.visibility, group.slug)
                groups.setdefault(key, []).append(prepared)
                continue
            try:
                outcome = await self._commit_prepared(prepared, state)
            except ITEM_ERRORS as exc:
                self._record_error(state, result, inbox_path, exc)
            else:
                bucket = result.reused if outcome["reused"] else result.archived
                bucket.append(outcome)
            await self._checkpoint_state(state)

        for key in sorted(groups):
            members = groups[key]
            if not _group_complete(members):
                for member in members:
                    result.skipped.append({"path": member.body_path, "reason": "incomplete image group"})
                continue
            if self._out_of_time(result):
                return
            try:
                outcome = await self._archive_group(members, state)
            except ITEM_ERRORS as exc:
                for member in members:
                    self._record_error(state, result, member.body_path, exc)
            else:
                bucket = result.reused if outcome["reused"] else result.archived
                bucket.append(outcome)
            await self._checkpoint_state(state)

        for basename, sidecar in sorted(sidecars.items()):
            path = f"{folder}/{sidecar.name}"
            self._record_error(state, result, path, SubmissionError("sidecar has no matching body"))

    async def _prepare_pair(
        self,
        day: str,
        folder: str,
        body: DriveItem,
        sidecar: DriveItem,
        listed: dict[str, DriveItem],
    ) -> _PreparedPair:
        parsed = parse_inbox_filename(body.name)
        if parsed is None:
            raise SubmissionError("filename does not match the Inbox naming rule")
        validate_slug(parsed.slug)

        body_path = f"{folder}/{body.name}"
        meta_path = f"{folder}/{sidecar.name}"
        body_bytes = await self._download_stable(body_path, listed.get(body.name))
        meta_bytes = await self._download_stable(meta_path, listed.get(sidecar.name))
        if not body_bytes:
            raise SubmissionError("body is empty")

        try:
            raw_meta = json.loads(meta_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SubmissionError("sidecar is not valid UTF-8 JSON") from exc
        if not isinstance(raw_meta, dict):
            raise SubmissionError("sidecar must be a JSON object")

        kind: Literal["article", "image"] = "article" if parsed.ext == "md" else "image"
        meta = _validate_meta(kind, raw_meta)
        source = PREFIX_SOURCE[parsed.prefix]
        if meta_source(raw_meta, meta) != source:
            raise SubmissionError("filename prefix and source do not match")
        visibility = raw_meta.get("visibility") or "private"
        if visibility not in ("private", "family"):
            raise SubmissionError("visibility must be private or family")
        if parsed.visibility != visibility:
            raise SubmissionError("filename visibility and sidecar visibility do not match")
        owner_id = raw_meta.get("ownerMemberId")
        if not isinstance(owner_id, str) or not MEMBER_ID_RE.match(owner_id):
            raise SubmissionError("ownerMemberId is missing or invalid")
        await self._check_owner(parsed.handle, owner_id, raw_meta.get("submittedBy"))

        body_hash = hashlib.sha256(body_bytes).hexdigest()
        _check_integrity(raw_meta.get("integrity"), body_hash, len(body_bytes))
        created_at = _created_at(meta.createdAt, day)
        key = f"{source}|{parsed.filename}|{body_hash}"

        derivatives: ImageDerivatives | None = None
        article_text: str | None = None
        if kind == "article":
            article_text = validate_article_body(body_bytes).decode("utf-8")
        else:
            # Off the event loop: readers share this process, and the lock
            # renewal must keep running during a large image.
            derivatives = await asyncio.to_thread(build_image_derivatives, body_bytes)

        return _PreparedPair(
            day=day,
            folder=folder,
            parsed=parsed,
            raw_meta=raw_meta,
            meta=meta,
            source=source,
            visibility=visibility,
            owner_id=owner_id,
            body_hash=body_hash,
            key=key,
            created_at=created_at,
            kind=kind,
            article_text=article_text,
            derivatives=derivatives,
            body_path=body_path,
            meta_path=meta_path,
        )

    async def _commit_prepared(self, prepared: _PreparedPair, state: dict[str, Any]) -> dict[str, Any]:
        existing_id = _recorded_content_id([prepared], state)
        if existing_id is None:
            existing_id = (
                await self._reuse_archived_article(prepared, state)
                if prepared.kind == "article"
                else await self._reuse_archived_image(prepared)
            )
        content_id = existing_id or new_id("art" if prepared.kind == "article" else "img")
        reused = existing_id is not None
        now = datetime.now(TAIPEI_TZ).isoformat()
        revision = _revision_for(state, prepared.key, content_id)
        if not reused:
            await self._reserve_content_id([prepared], content_id, now, state)

        if prepared.kind == "article":
            assert prepared.article_text is not None
            storage = await self._write_article(
                content_id,
                prepared.visibility,
                prepared.owner_id,
                prepared.created_at,
                prepared.article_text,
                prepared.raw_meta,
                revision,
                now,
            )
            catalog_item = _article_catalog_item(
                content_id,
                prepared.raw_meta,
                prepared.meta,
                prepared.source,
                prepared.visibility,
                prepared.owner_id,
                prepared.created_at,
                now,
                revision,
                storage,
            )
        else:
            assert prepared.derivatives is not None
            storage = await self._write_image(
                content_id,
                prepared.visibility,
                prepared.owner_id,
                prepared.created_at,
                prepared.derivatives,
                prepared.raw_meta,
                revision,
                now,
            )
            catalog_item = _image_catalog_item(
                content_id,
                prepared.raw_meta,
                prepared.meta,
                prepared.source,
                prepared.visibility,
                prepared.owner_id,
                prepared.created_at,
                now,
                revision,
                prepared.derivatives,
                storage,
            )

        # Inbox copies stay until the catalog update below succeeds.
        _record_item(state, prepared, content_id, now, revision)
        await self._upsert_catalog(
            prepared.kind, prepared.visibility, prepared.owner_id, prepared.created_at.year, catalog_item
        )
        _clear_errors(state, {prepared.body_path, prepared.meta_path})
        await self._delete_inbox(prepared.body_path, prepared.meta_path)
        return {
            "contentId": content_id,
            "kind": prepared.kind,
            "visibility": prepared.visibility,
            "inboxPath": prepared.body_path,
            "reused": reused,
        }

    async def _archive_group(self, members: list[_PreparedPair], state: dict[str, Any]) -> dict[str, Any]:
        ordered = sorted(members, key=lambda member: member.group.order if member.group else 0)
        cover = ordered[0]
        existing_id = _recorded_content_id(ordered, state)
        if existing_id is None:
            existing_id = await self._reuse_archived_group(ordered)
        content_id = existing_id or new_id("img")
        reused = existing_id is not None
        now = datetime.now(TAIPEI_TZ).isoformat()
        revision = 1
        for member in ordered:
            revision = max(revision, _revision_for(state, member.key, content_id))
        if not reused:
            await self._reserve_content_id(ordered, content_id, now, state)

        storage = await self._write_group(content_id, ordered, revision, now)
        catalog_item = _group_catalog_item(content_id, ordered, now, revision, storage)
        for member in ordered:
            _record_item(state, member, content_id, now, revision)
        await self._upsert_catalog("image", cover.visibility, cover.owner_id, cover.created_at.year, catalog_item)
        inbox_paths = {path for member in ordered for path in (member.body_path, member.meta_path)}
        _clear_errors(state, inbox_paths)
        for member in ordered:
            await self._delete_inbox(member.body_path, member.meta_path)
        return {
            "contentId": content_id,
            "kind": "image",
            "visibility": cover.visibility,
            "inboxPath": cover.body_path,
            "reused": reused,
        }

    async def _write_article(
        self,
        content_id: str,
        visibility: str,
        owner_id: str,
        created_at: datetime,
        body: str,
        raw_meta: dict[str, Any],
        revision: int,
        updated_at: str,
    ) -> dict[str, Any]:
        folder = _content_folder(self.root, visibility, owner_id, "Articles", created_at)
        await self.adapter.ensure_folder_path(folder)
        body_path = f"{folder}/{content_id}.md"
        meta_path = f"{folder}/{content_id}.meta.json"
        archived_meta = _archived_meta(raw_meta, content_id, revision, updated_at, created_at)
        body_item = await self._put_text(body_path, body)
        meta_item = await self._put_json(meta_path, archived_meta)
        return {
            "provider": "onedrive",
            "driveId": await self._drive(),
            "itemId": body_item.id,
            "eTag": body_item.e_tag,
            "metaItemId": meta_item.id,
            "metaETag": meta_item.e_tag,
        }

    async def _write_image(
        self,
        content_id: str,
        visibility: str,
        owner_id: str,
        created_at: datetime,
        derivatives: ImageDerivatives,
        raw_meta: dict[str, Any],
        revision: int,
        updated_at: str,
    ) -> dict[str, Any]:
        parent = _content_folder(self.root, visibility, owner_id, "Images", created_at)
        folder = f"{parent}/{content_id}"
        folder_item = await self.adapter.ensure_folder_path(folder)
        original_name = f"original.{derivatives.original_ext}"
        original = await self._put_bytes(
            f"{folder}/{original_name}",
            derivatives.original,
            _image_content_type(derivatives.original_ext),
        )
        display = await self._put_bytes(f"{folder}/display.webp", derivatives.display, "image/webp")
        thumb = await self._put_bytes(f"{folder}/thumb.webp", derivatives.thumb, "image/webp")
        archived_meta = _archived_meta(raw_meta, content_id, revision, updated_at, created_at)
        meta_item = await self._put_json(f"{folder}/meta.json", archived_meta)
        return {
            "provider": "onedrive",
            "driveId": await self._drive(),
            "folderItemId": folder_item.id,
            "meta": {"itemId": meta_item.id, "eTag": meta_item.e_tag},
            "variants": {
                "thumb": {
                    "itemId": thumb.id,
                    "eTag": thumb.e_tag,
                    "width": derivatives.thumb_width,
                    "height": derivatives.thumb_height,
                    "bytes": len(derivatives.thumb),
                },
                "display": {
                    "itemId": display.id,
                    "eTag": display.e_tag,
                    "width": derivatives.display_width,
                    "height": derivatives.display_height,
                    "bytes": len(derivatives.display),
                },
                "original": {
                    "itemId": original.id,
                    "eTag": original.e_tag,
                    "width": derivatives.width,
                    "height": derivatives.height,
                    "bytes": len(derivatives.original),
                },
            },
        }

    async def _write_group(
        self,
        content_id: str,
        members: list[_PreparedPair],
        revision: int,
        updated_at: str,
    ) -> dict[str, Any]:
        cover = members[0]
        parent = _content_folder(self.root, cover.visibility, cover.owner_id, "Images", cover.created_at)
        folder = f"{parent}/{content_id}"
        folder_item = await self.adapter.ensure_folder_path(folder)
        image_entries: list[dict[str, Any]] = []
        cover_variants: dict[str, Any] | None = None

        for member in members:
            assert member.group is not None
            assert member.derivatives is not None
            sub = f"{folder}/{member.group.order:02d}"
            await self.adapter.ensure_folder_path(sub)
            derivatives = member.derivatives
            original_name = f"original.{derivatives.original_ext}"
            original = await self._put_bytes(
                f"{sub}/{original_name}",
                derivatives.original,
                _image_content_type(derivatives.original_ext),
            )
            display = await self._put_bytes(f"{sub}/display.webp", derivatives.display, "image/webp")
            thumb = await self._put_bytes(f"{sub}/thumb.webp", derivatives.thumb, "image/webp")
            variants = {
                "thumb": {
                    "itemId": thumb.id,
                    "eTag": thumb.e_tag,
                    "width": derivatives.thumb_width,
                    "height": derivatives.thumb_height,
                    "bytes": len(derivatives.thumb),
                },
                "display": {
                    "itemId": display.id,
                    "eTag": display.e_tag,
                    "width": derivatives.display_width,
                    "height": derivatives.display_height,
                    "bytes": len(derivatives.display),
                },
                "original": {
                    "itemId": original.id,
                    "eTag": original.e_tag,
                    "width": derivatives.width,
                    "height": derivatives.height,
                    "bytes": len(derivatives.original),
                },
            }
            if cover_variants is None:
                cover_variants = variants
            image_entries.append(
                {
                    "order": member.group.order,
                    "title": member.meta.title,
                    "caption": getattr(member.meta, "caption", member.raw_meta.get("caption")),
                    "alt": getattr(member.meta, "alt", member.raw_meta.get("alt")),
                    "width": derivatives.width,
                    "height": derivatives.height,
                    "dominantColor": derivatives.dominant_color,
                    "blurhash": derivatives.blurhash,
                    "variants": variants,
                }
            )

        archived_meta = _group_archived_meta(members, content_id, revision, updated_at)
        meta_item = await self._put_json(f"{folder}/meta.json", archived_meta)
        assert cover_variants is not None
        return {
            "provider": "onedrive",
            "driveId": await self._drive(),
            "folderItemId": folder_item.id,
            "meta": {"itemId": meta_item.id, "eTag": meta_item.e_tag},
            "variants": cover_variants,
            "images": image_entries,
        }

    async def _upsert_catalog(
        self,
        kind: str,
        visibility: str,
        owner_id: str,
        year: int,
        item: dict[str, Any],
    ) -> None:
        catalog_root = _catalog_root(self.root, visibility, owner_id)
        await self.adapter.ensure_folder_path(catalog_root)
        filename = f"{'articles' if kind == 'article' else 'images'}-{year}.json"
        path = f"{catalog_root}/{filename}"
        revision, items, etag = await self._load_catalog_file(path)
        replaced = False
        for index, existing in enumerate(items):
            if existing.get("id") == item["id"]:
                items[index] = item
                replaced = True
                break
        if not replaced:
            items.append(item)
        revision += 1
        payload = {"schemaVersion": 1, "revision": revision, "items": items}
        catalog_item = await self._put_json(path, payload, if_match=etag)
        await record_catalog_file_ids(self.adapter, self.root, {path: catalog_item})
        await self._update_manifest(catalog_root, kind, year, filename, revision)
        await rebuild_partition_tag_stats(self.adapter, self.root, catalog_root)

    async def _update_manifest(
        self, catalog_root: str, kind: str, year: int, filename: str, partition_revision: int
    ) -> None:
        path = f"{catalog_root}/manifest.json"
        manifest, etag = await self._load_json(path, default=None)
        if not isinstance(manifest, dict):
            manifest = {"schemaVersion": 1, "catalogVersion": 0, "latestYear": year, "partitions": []}
        partitions = list(manifest.get("partitions") or [])
        updated = False
        for partition in partitions:
            if partition.get("type") == kind and partition.get("year") == year:
                partition["file"] = filename
                partition["revision"] = partition_revision
                updated = True
                break
        if not updated:
            partitions.append(
                {"type": kind, "year": year, "file": filename, "revision": partition_revision}
            )
        manifest["schemaVersion"] = 1
        manifest["catalogVersion"] = int(manifest.get("catalogVersion") or 0) + 1
        manifest["latestYear"] = max(int(manifest.get("latestYear") or year), year)
        manifest["partitions"] = partitions
        manifest_item = await self._put_json(path, manifest, if_match=etag)
        await record_catalog_file_ids(self.adapter, self.root, {path: manifest_item})

    async def _reserve_content_id(
        self, members: list[_PreparedPair], content_id: str, now: str, state: dict[str, Any]
    ) -> None:
        """Save a new Content ID before writing anything under it.

        A run that dies during Content or before Catalog then retries with the
        same ID, so it neither duplicates the post nor leaves an orphan folder.
        """
        for member in members:
            state.setdefault("items", {})[member.key] = {
                "contentId": content_id,
                "inboxPath": member.body_path,
                "startedAt": now,
                "revision": 1,
                "bodySha256": member.body_hash,
            }
        await self._save_state(state)

    async def _reuse_archived_article(self, prepared: _PreparedPair, state: dict[str, Any]) -> str | None:
        """Find the same article body under another filename."""
        for record in state.get("items", {}).values():
            content_id = record.get("contentId") if isinstance(record, dict) else None
            if (
                isinstance(content_id, str)
                and content_id.startswith("art_")
                and record.get("bodySha256") == prepared.body_hash
            ):
                return content_id

        # Content that state does not know about. Folder listings give the
        # size, so only a file of exactly this length is worth downloading.
        assert prepared.article_text is not None
        body = prepared.article_text.encode("utf-8")
        files = await self._article_files()
        matches: list[str] = []
        for path in files.get(len(body), []) + files.get(None, []):
            try:
                archived = await self.adapter.download_bytes(path)
            except OneDriveError as exc:
                if exc.status_code == 404:
                    continue
                raise
            if archived == body:
                matches.append(path.rsplit("/", 1)[-1].removesuffix(".md"))
        if len(matches) > 1:
            listed = await self._cataloged_article_ids()
            matches.sort(key=lambda content_id: content_id not in listed)
        return matches[0] if matches else None

    async def _article_files(self) -> dict[int | None, list[str]]:
        """Every archived article path by size, listed once per run."""
        if self._article_files_by_size is None:
            files: dict[int | None, list[str]] = {}
            roots = [f"{self.root}/Content/Family/Articles"]
            private = f"{self.root}/Content/Private"
            roots += [f"{private}/{item.name}/Articles" for item in await self._children(private) if item.is_folder]
            for articles_root in roots:
                await self._list_article_files(articles_root, files)
            self._article_files_by_size = files
        return self._article_files_by_size

    async def _list_article_files(self, path: str, files: dict[int | None, list[str]]) -> None:
        for child in await self._children(path):
            child_path = f"{path}/{child.name}"
            if child.is_folder:
                await self._list_article_files(child_path, files)
            elif child.name.startswith("art_") and child.name.endswith(".md"):
                files.setdefault(child.size, []).append(child_path)

    async def _cataloged_article_ids(self) -> set[str]:
        ids: set[str] = set()
        for catalog_root in await self._catalog_roots():
            for child in await self._children(catalog_root):
                if not child.is_folder and child.name.startswith("articles-") and child.name.endswith(".json"):
                    _, items, _ = await self._load_catalog_file(f"{catalog_root}/{child.name}")
                    ids.update(str(item.get("id")) for item in items)
        return ids

    async def _children(self, path: str) -> list[DriveItem]:
        try:
            return await self.adapter.list_children(path)
        except OneDriveError as exc:
            if exc.status_code == 404:
                return []
            raise

    async def _catalog_roots(self) -> list[str]:
        roots = [f"{self.root}/Catalog/family"]
        private = f"{self.root}/Catalog/private"
        try:
            children = await self.adapter.list_children(private)
        except OneDriveError as exc:
            if exc.status_code == 404:
                return roots
            raise
        for child in children:
            if child.is_folder:
                roots.append(f"{private}/{child.name}")
        return roots

    async def _check_owner(self, handle: str, owner_id: str, submitted_by: Any) -> None:
        if isinstance(submitted_by, dict):
            submitted_handle = submitted_by.get("memberHandle")
            submitted_id = submitted_by.get("memberId")
            if isinstance(submitted_handle, str) and submitted_handle != handle:
                raise SubmissionError("filename member handle and submittedBy do not match")
            if isinstance(submitted_id, str) and submitted_id != owner_id:
                raise SubmissionError("ownerMemberId and submittedBy memberId do not match")
        members = await self._members()
        if handle in members and members[handle] != owner_id:
            raise SubmissionError("ownerMemberId does not match the member handle")

    async def _members(self) -> dict[str, str]:
        if self._members_by_handle is not None:
            return self._members_by_handle
        data, _ = await self._load_json(f"{self.root}/UserData/members.json", default=None)
        mapping: dict[str, str] = {}
        rows: list[Any]
        if isinstance(data, dict):
            rows = data.get("members") or data.get("items") or []
        elif isinstance(data, list):
            rows = data
        else:
            rows = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            handle = row.get("username") or row.get("handle") or row.get("memberHandle")
            member_id = row.get("userId") or row.get("id") or row.get("memberId")
            if isinstance(handle, str) and isinstance(member_id, str):
                mapping[handle] = member_id
        self._members_by_handle = mapping
        return mapping

    def _too_fresh(self, item: DriveItem) -> bool:
        if self.min_age_seconds <= 0 or not item.modified_at:
            return False
        try:
            modified = datetime.fromisoformat(item.modified_at.replace("Z", "+00:00"))
        except ValueError:
            return False
        if modified.tzinfo is None:
            modified = modified.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - modified.astimezone(timezone.utc)).total_seconds()
        return age < self.min_age_seconds

    async def _download_stable(self, path: str, listed: DriveItem | None) -> bytes:
        data = await self.adapter.download_bytes(path)
        if listed is not None and listed.size is not None and listed.size != len(data):
            raise OneDriveError(409, "file size changed during archive; retry later")
        return data

    async def _delete_inbox(self, body_path: str, meta_path: str) -> None:
        for path in (body_path, meta_path):
            await self._delete_inbox_file(path)

    async def _delete_inbox_file(self, path: str) -> None:
        # Retried here because a half-cleaned group looks incomplete to every
        # later run and would stay in Inbox.
        for attempt in range(1, INBOX_DELETE_ATTEMPTS + 1):
            try:
                await self.adapter.delete_item(path)
                return
            except (OneDriveError, httpx.RequestError) as exc:
                if isinstance(exc, OneDriveError) and exc.status_code == 404:
                    return
                if attempt == INBOX_DELETE_ATTEMPTS or not is_retryable_error(exc):
                    raise
                await asyncio.sleep(INBOX_DELETE_BACKOFF_SECONDS * attempt)

    def _record_error(
        self, state: dict[str, Any], result: ArchiveResult, path: str, exc: Exception
    ) -> None:
        # httpx messages can carry a pre-authenticated download URL.
        reason = getattr(exc, "message", None) or f"network error: {type(exc).__name__}"
        entry = {
            "inboxPath": path,
            "reason": reason,
            "at": datetime.now(TAIPEI_TZ).isoformat(),
        }
        result.errors.append({"path": path, "reason": reason, "retryable": is_retryable_error(exc)})
        errors = [err for err in state.get("errors", []) if err.get("inboxPath") != path]
        errors.append(entry)
        state["errors"] = errors

    async def _ensure_roots(self) -> None:
        for name in ("Content", "Catalog", "System"):
            await self.adapter.ensure_folder(f"{self.root}/{name}")

    async def _reuse_archived_group(self, members: list[_PreparedPair]) -> str | None:
        cover = members[0]
        if cover.group is None:
            return None
        expected = {member.group.order: member.body_hash for member in members if member.group is not None}
        if len(expected) != len(members):
            return None
        matches: list[tuple[str, str]] = []
        catalog_root = _catalog_root(self.root, cover.visibility, cover.owner_id)
        catalog_path = f"{catalog_root}/images-{cover.created_at.astimezone(TAIPEI_TZ).year}.json"
        try:
            _, items, _ = await self._load_catalog_file(catalog_path)
        except SubmissionError:
            items = []
        for item in items:
            content_id = item.get("id")
            if not isinstance(content_id, str) or not _catalog_group_matches(item, cover):
                continue
            folder = _group_folder(self.root, cover, content_id)
            if await self._group_hashes_match(folder, expected):
                matches.append((str(item.get("updatedAt") or ""), content_id))
        if not matches:
            for content_id, meta in await self._images_missing_from_catalog(cover, items):
                if not _archived_group_meta_matches(meta, cover):
                    continue
                folder = _group_folder(self.root, cover, content_id)
                if await self._group_hashes_match(folder, expected):
                    matches.append((str(meta.get("updatedAt") or ""), content_id))
        if not matches:
            return None
        matches.sort()
        return matches[0][1]

    async def _images_missing_from_catalog(
        self, prepared: _PreparedPair, items: list[dict[str, Any]]
    ) -> list[tuple[str, dict[str, Any]]]:
        """Image posts of the month that reached Content but not Catalog.

        Catalog already describes every other folder, so one listing replaces
        reading ``meta.json`` in all of them.
        """
        listed = {item.get("id") for item in items}
        parent = _content_folder(
            self.root, prepared.visibility, prepared.owner_id, "Images", prepared.created_at
        )
        found: list[tuple[str, dict[str, Any]]] = []
        for child in await self._children(parent):
            if not child.is_folder or not child.name.startswith("img_") or child.name in listed:
                continue
            try:
                meta = json.loads(await self.adapter.download_bytes(f"{parent}/{child.name}/meta.json"))
            except OneDriveError as exc:
                if exc.status_code == 404:
                    continue
                raise
            except ValueError:
                continue
            if isinstance(meta, dict):
                found.append((child.name, meta))
        return found

    async def _reuse_archived_image(self, prepared: _PreparedPair) -> str | None:
        assert prepared.derivatives is not None
        size = len(prepared.derivatives.original)
        month = _taipei_month(prepared.created_at.isoformat())
        parent = _content_folder(
            self.root, prepared.visibility, prepared.owner_id, "Images", prepared.created_at
        )
        catalog_root = _catalog_root(self.root, prepared.visibility, prepared.owner_id)
        catalog_path = f"{catalog_root}/images-{prepared.created_at.astimezone(TAIPEI_TZ).year}.json"
        try:
            _, items, _ = await self._load_catalog_file(catalog_path)
        except SubmissionError:
            items = []
        matches: list[tuple[str, str]] = []
        for item in items:
            content_id = item.get("id")
            if not isinstance(content_id, str) or item.get("type") != "image":
                continue
            if item.get("ownerMemberId") != prepared.owner_id:
                continue
            if (item.get("visibility") or "private") != prepared.visibility:
                continue
            if int(item.get("imageCount") or 1) > 1:
                continue
            if _taipei_month(item.get("createdAt")) not in (None, month):
                continue
            # Different sizes cannot be the same file, so no download is needed.
            if _original_size(item) not in (None, size):
                continue
            if await self._original_hash(f"{parent}/{content_id}") == prepared.body_hash:
                matches.append((str(item.get("updatedAt") or ""), content_id))
        if not matches:
            for content_id, meta in await self._images_missing_from_catalog(prepared, items):
                if not _archived_image_meta_matches(meta, prepared):
                    continue
                if await self._original_hash(f"{parent}/{content_id}") == prepared.body_hash:
                    matches.append((str(meta.get("updatedAt") or ""), content_id))
        if not matches:
            return None
        matches.sort()
        return matches[0][1]

    async def _group_hashes_match(self, folder: str, expected: dict[int, str]) -> bool:
        for order, digest in expected.items():
            archived = await self._original_hash(f"{folder}/{order:02d}")
            if archived != digest:
                return False
        return True

    async def _original_hash(self, folder: str) -> str | None:
        for ext in ("jpg", "png", "webp"):
            try:
                data = await self.adapter.download_bytes(f"{folder}/original.{ext}")
            except OneDriveError as exc:
                if exc.status_code == 404:
                    continue
                raise
            return hashlib.sha256(data).hexdigest()
        return None

    async def _drive(self) -> str:
        if self._drive_id is None:
            drive = await self.adapter.get_drive()
            self._drive_id = str(drive.get("id") or "")
        return self._drive_id

    async def _load_state(self) -> tuple[dict[str, Any], str | None]:
        path = f"{self.root}{STATE_PATH_SUFFIX}"
        data, etag = await self._load_json(path, default=None)
        if not isinstance(data, dict):
            return {"schemaVersion": 1, "items": {}, "errors": []}, etag
        data.setdefault("schemaVersion", 1)
        data.setdefault("items", {})
        data.setdefault("errors", [])
        return data, etag

    async def _save_state(self, state: dict[str, Any]) -> None:
        path = f"{self.root}{STATE_PATH_SUFFIX}"
        try:
            item = await self._put_json(path, state, if_match=self._state_etag)
        except ConflictError:
            # This run holds the archive lock, so the newer copy is normally our
            # own save whose response was lost. Keep any entry only it has.
            stored, self._state_etag = await self._load_state()
            state["items"] = {**stored["items"], **state.get("items", {})}
            item = await self._put_json(path, state, if_match=self._state_etag)
        self._state_etag = item.e_tag

    async def _checkpoint_state(self, state: dict[str, Any]) -> None:
        """Save progress after one post, so a run cut off later keeps it."""
        try:
            await self._save_state(state)
        except (OneDriveError, httpx.RequestError) as exc:
            log.warning("ingestion state was not saved after a post: %s", type(exc).__name__)

    async def _load_catalog_file(self, path: str) -> tuple[int, list[dict[str, Any]], str | None]:
        data, etag = await self._load_json(path, default=None)
        if data is None:
            return 0, [], etag
        if isinstance(data, list):
            return 1, [item for item in data if isinstance(item, dict)], etag
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            revision = int(data.get("revision") or 1)
            return revision, [item for item in data["items"] if isinstance(item, dict)], etag
        if isinstance(data, dict) and isinstance(data.get("id"), str):
            return 1, [data], etag
        raise SubmissionError(f"catalog file is not readable: {path}")

    async def _load_json(self, path: str, default: Any) -> tuple[Any, str | None]:
        try:
            item = await self.adapter.get_item_by_path(path)
        except OneDriveError as exc:
            if exc.status_code == 404:
                return default, None
            raise
        raw = await self.adapter.download_bytes(path)
        try:
            return json.loads(raw.decode("utf-8")), item.e_tag
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SubmissionError(f"JSON file is not readable: {path}") from exc

    async def _put_json(self, path: str, payload: Any, if_match: str | None = None) -> DriveItem:
        body = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        return await self._put_text(path, body, if_match=if_match)

    async def _put_text(self, path: str, body: str, if_match: str | None = None) -> DriveItem:
        try:
            return await self.adapter.upload_text(path, body, if_match=if_match)
        except ConflictError:
            item = await self.adapter.get_item_by_path(path)
            return await self.adapter.upload_text(path, body, if_match=item.e_tag)

    async def _put_bytes(self, path: str, data: bytes, content_type: str) -> DriveItem:
        try:
            return await self.adapter.upload_new_file(path, data, content_type)
        except OneDriveError as exc:
            if exc.status_code == 409 or exc.code == "nameAlreadyExists":
                return await self.adapter.upload_text(path, data)
            raise


def parse_inbox_filename(name: str) -> _ParsedName | None:
    match = FILENAME_RE.match(name)
    if match is None:
        return None
    ext = match.group("ext")
    basename = name[: -(len(ext) + 1)]
    return _ParsedName(
        prefix=match.group("prefix"),
        handle=match.group("handle"),
        visibility=match.group("visibility"),
        slug=match.group("slug"),
        ext="jpg" if ext == "jpeg" else ext,
        basename=basename,
        filename=name,
    )


def _validate_meta(kind: str, raw: dict[str, Any]) -> ArticleMeta | ImageMeta:
    try:
        if kind == "article":
            return ArchiveArticleMeta.model_validate(raw)
        return ArchiveImageMeta.model_validate(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        loc = ".".join(str(part) for part in first.get("loc", ()))
        raise SubmissionError(f"invalid sidecar field '{loc}': {first.get('msg', 'invalid')}") from exc


def meta_source(raw: dict[str, Any], meta: ArticleMeta | ImageMeta) -> str | None:
    source = raw.get("source", meta.source)
    return source if isinstance(source, str) else None


def _check_integrity(integrity: Any, body_hash: str, size: int) -> None:
    if integrity is None:
        return
    if not isinstance(integrity, dict):
        raise SubmissionError("integrity must be an object")
    expected = integrity.get("sha256")
    if isinstance(expected, str):
        digest = expected.removeprefix("sha256:")
        if digest != body_hash:
            raise SubmissionError("integrity sha256 does not match the body")
    bytes_value = integrity.get("bytes")
    if isinstance(bytes_value, int) and bytes_value != size:
        raise SubmissionError("integrity bytes does not match the body")


def _created_at(value: datetime | None, day: str) -> datetime:
    if value is None:
        return datetime.fromisoformat(f"{day}T00:00:00+08:00")
    if value.tzinfo is None:
        return value.replace(tzinfo=TAIPEI_TZ)
    return value


def _content_folder(root: str, visibility: str, owner_id: str, kind: str, created_at: datetime) -> str:
    local = created_at.astimezone(TAIPEI_TZ)
    year = f"{local.year:04d}"
    month = f"{local.month:02d}"
    if visibility == "family":
        return f"{root}/Content/Family/{kind}/{year}/{month}"
    return f"{root}/Content/Private/{owner_id}/{kind}/{year}/{month}"


def _catalog_root(root: str, visibility: str, owner_id: str) -> str:
    if visibility == "family":
        return f"{root}/Catalog/family"
    return f"{root}/Catalog/private/{owner_id}"


def _archived_meta(
    raw: dict[str, Any], content_id: str, revision: int, updated_at: str, created_at: datetime
) -> dict[str, Any]:
    archived = dict(raw)
    archived["id"] = content_id
    archived["revision"] = revision
    archived["updatedAt"] = updated_at
    archived.setdefault("createdAt", created_at.isoformat())
    return archived


def _article_catalog_item(
    content_id: str,
    raw: dict[str, Any],
    meta: ArticleMeta | ImageMeta,
    source: str,
    visibility: str,
    owner_id: str,
    created_at: datetime,
    updated_at: str,
    revision: int,
    storage: dict[str, Any],
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": content_id,
        "type": "article",
        "title": meta.title,
        "createdAt": created_at.isoformat(),
        "updatedAt": updated_at,
        "tags": list(meta.tags),
        "source": source,
        "visibility": visibility,
        "ownerMemberId": owner_id,
        "metaRevision": revision,
        "storage": {
            "provider": storage["provider"],
            "driveId": storage["driveId"],
            "itemId": storage["itemId"],
            "eTag": storage["eTag"],
        },
    }
    summary = getattr(meta, "summary", None)
    if isinstance(summary, str) and summary:
        item["summary"] = summary
    if isinstance(raw.get("submittedBy"), dict):
        item["submittedBy"] = raw["submittedBy"]
    return item


def _image_catalog_item(
    content_id: str,
    raw: dict[str, Any],
    meta: ArticleMeta | ImageMeta,
    source: str,
    visibility: str,
    owner_id: str,
    created_at: datetime,
    updated_at: str,
    revision: int,
    derivatives: ImageDerivatives,
    storage: dict[str, Any],
) -> dict[str, Any]:
    image_meta = meta if isinstance(meta, ImageMeta) else None
    item: dict[str, Any] = {
        "id": content_id,
        "type": "image",
        "title": meta.title,
        "caption": getattr(image_meta, "caption", raw.get("caption")),
        "alt": getattr(image_meta, "alt", raw.get("alt")),
        "createdAt": created_at.isoformat(),
        "updatedAt": updated_at,
        "tags": list(meta.tags),
        "source": source,
        "visibility": visibility,
        "ownerMemberId": owner_id,
        "width": derivatives.width,
        "height": derivatives.height,
        "dominantColor": derivatives.dominant_color,
        "blurhash": derivatives.blurhash,
        "metaRevision": revision,
        "storage": storage,
    }
    if isinstance(raw.get("submittedBy"), dict):
        item["submittedBy"] = raw["submittedBy"]
    if isinstance(raw.get("group"), dict):
        item["group"] = raw["group"]
    return item


def _group_catalog_item(
    content_id: str,
    members: list[_PreparedPair],
    updated_at: str,
    revision: int,
    storage: dict[str, Any],
) -> dict[str, Any]:
    cover = members[0]
    assert cover.derivatives is not None
    assert cover.group is not None
    item = _image_catalog_item(
        content_id,
        cover.raw_meta,
        cover.meta,
        cover.source,
        cover.visibility,
        cover.owner_id,
        cover.created_at,
        updated_at,
        revision,
        cover.derivatives,
        storage,
    )
    item["imageCount"] = len(members)
    item["groupSlug"] = cover.group.slug
    item["tags"] = _merged_tags(members)
    item["group"] = {"slug": cover.group.slug, "order": 1, "total": cover.group.total}
    return item


def _group_archived_meta(
    members: list[_PreparedPair], content_id: str, revision: int, updated_at: str
) -> dict[str, Any]:
    cover = members[0]
    assert cover.group is not None
    archived = _archived_meta(cover.raw_meta, content_id, revision, updated_at, cover.created_at)
    archived["tags"] = _merged_tags(members)
    archived["imageCount"] = len(members)
    archived["group"] = {"slug": cover.group.slug, "order": 1, "total": cover.group.total}
    images: list[dict[str, Any]] = []
    for member in members:
        assert member.group is not None
        assert member.derivatives is not None
        entry: dict[str, Any] = {
            "order": member.group.order,
            "title": member.meta.title,
            "caption": getattr(member.meta, "caption", member.raw_meta.get("caption")),
            "alt": getattr(member.meta, "alt", member.raw_meta.get("alt")),
            "tags": list(member.meta.tags),
            "width": member.derivatives.width,
            "height": member.derivatives.height,
            "dominantColor": member.derivatives.dominant_color,
            "blurhash": member.derivatives.blurhash,
        }
        description = getattr(member.meta, "description", None)
        if isinstance(description, str) and description:
            entry["description"] = description
        images.append(entry)
    archived["images"] = images
    return archived


def _merged_tags(members: list[_PreparedPair]) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for member in members:
        for tag in member.meta.tags:
            key = tag.casefold()
            if key not in seen:
                seen.add(key)
                merged.append(tag)
    return merged


def _group_complete(members: list[_PreparedPair]) -> bool:
    groups = [member.group for member in members if member.group is not None]
    if len(groups) != len(members) or not groups:
        return False
    totals = {group.total for group in groups}
    if len(totals) != 1:
        return False
    total = next(iter(totals))
    orders = [group.order for group in groups]
    return len(orders) == total and set(orders) == set(range(1, total + 1))


def _recorded_content_id(members: list[_PreparedPair], state: dict[str, Any]) -> str | None:
    items = state.get("items", {})
    for member in members:
        recorded = items.get(member.key)
        if isinstance(recorded, dict) and isinstance(recorded.get("contentId"), str):
            return recorded["contentId"]
    return None


def _revision_for(state: dict[str, Any], key: str, content_id: str) -> int:
    previous = state.get("items", {}).get(key)
    if isinstance(previous, dict) and previous.get("contentId") == content_id:
        return int(previous.get("revision") or 1)
    return 1


def _record_item(
    state: dict[str, Any], prepared: _PreparedPair, content_id: str, archived_at: str, revision: int
) -> None:
    state.setdefault("items", {})[prepared.key] = {
        "contentId": content_id,
        "inboxPath": prepared.body_path,
        "archivedAt": archived_at,
        "revision": revision,
        "bodySha256": prepared.body_hash,
    }


def _clear_errors(state: dict[str, Any], inbox_paths: set[str]) -> None:
    state["errors"] = [err for err in state.get("errors", []) if err.get("inboxPath") not in inbox_paths]


def _image_content_type(ext: str) -> str:
    return {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}[ext]


def _item_group_slug(item: dict[str, Any]) -> str | None:
    slug = item.get("groupSlug")
    if isinstance(slug, str) and slug:
        return slug
    group = item.get("group")
    if isinstance(group, dict) and isinstance(group.get("slug"), str):
        return group["slug"]
    return None


def _taipei_day(value: Any) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        created = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if created.tzinfo is None:
        created = created.replace(tzinfo=TAIPEI_TZ)
    return created.astimezone(TAIPEI_TZ).date().isoformat()


def _taipei_month(value: Any) -> str | None:
    day = _taipei_day(value)
    return day[:7] if day else None


def _original_size(item: dict[str, Any]) -> int | None:
    """Byte size of the original that Catalog recorded, if any."""
    value: Any = item
    for key in ("storage", "variants", "original", "bytes"):
        value = value.get(key) if isinstance(value, dict) else None
    return value if isinstance(value, int) else None


def _catalog_group_matches(item: dict[str, Any], cover: _PreparedPair) -> bool:
    if item.get("type") != "image" or cover.group is None:
        return False
    if item.get("ownerMemberId") != cover.owner_id:
        return False
    if (item.get("visibility") or "private") != cover.visibility:
        return False
    if _item_group_slug(item) != cover.group.slug:
        return False
    if _taipei_day(item.get("createdAt")) != cover.day:
        return False
    count = item.get("imageCount")
    return count in (None, cover.group.total) or int(count or 0) == cover.group.total


def _archived_group_meta_matches(meta: dict[str, Any], cover: _PreparedPair) -> bool:
    if cover.group is None:
        return False
    if meta.get("ownerMemberId") != cover.owner_id:
        return False
    if (meta.get("visibility") or "private") != cover.visibility:
        return False
    if _taipei_day(meta.get("createdAt")) not in (None, cover.day):
        return False
    group = meta.get("group")
    slug = group.get("slug") if isinstance(group, dict) else None
    if slug != cover.group.slug:
        return False
    count = meta.get("imageCount")
    return count in (None, cover.group.total) or int(count or 0) == cover.group.total


def _archived_image_meta_matches(meta: dict[str, Any], prepared: _PreparedPair) -> bool:
    return (
        meta.get("ownerMemberId") == prepared.owner_id
        and (meta.get("visibility") or "private") == prepared.visibility
        and int(meta.get("imageCount") or 1) <= 1
    )


def _group_folder(root: str, cover: _PreparedPair, content_id: str) -> str:
    parent = _content_folder(root, cover.visibility, cover.owner_id, "Images", cover.created_at)
    return f"{parent}/{content_id}"
