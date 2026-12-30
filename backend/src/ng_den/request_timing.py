"""Per-request stage timing for reader open paths.

Emits one structured stdout line per timed request. Timers record duration
only; they do not change reads, caching, or response bodies. Secrets, tokens,
passwords, and file contents are never logged.
"""

from __future__ import annotations

import json
import sys
import time
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

TAIPEI_TZ = timezone(timedelta(hours=8))
PROCESS_STARTED_AT = datetime.now(TAIPEI_TZ).isoformat()

_TIMING: ContextVar[RequestTiming | None] = ContextVar("ng_den_request_timing", default=None)


def _ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000.0, 3)


@dataclass
class RequestTiming:
    method: str
    path: str
    content_id: str | None = None
    variant: str | None = None
    order: int | None = None
    status: int | None = None
    total_ms: float = 0.0
    auth_ms: float = 0.0
    member_cache_hit: bool | None = None
    catalog_locate_ms: float = 0.0
    catalog_files_read: int = 0
    load_json_ms: float = 0.0
    graph_metadata_ms: float = 0.0
    graph_download_ms: float = 0.0
    graph_download_bytes: int = 0
    transcode_ms: float = 0.0
    # Waiting for a Microsoft access token. The stages are filled in only on
    # the request that started the refresh; concurrent requests share it.
    onedrive_token_ms: float = 0.0
    onedrive_token_load_ms: float = 0.0
    onedrive_token_exchange_ms: float = 0.0
    onedrive_token_save_ms: float = 0.0
    onedrive_token_saved: bool = False
    process_started_at: str = field(default_factory=lambda: PROCESS_STARTED_AT)

    def add_auth(self, elapsed_ms: float, cache_hit: bool | None) -> None:
        self.auth_ms = round(self.auth_ms + elapsed_ms, 3)
        if cache_hit is not None:
            self.member_cache_hit = cache_hit if self.member_cache_hit is None else (self.member_cache_hit and cache_hit)

    def add_locate(self, elapsed_ms: float, files_read: int = 0) -> None:
        self.catalog_locate_ms = round(self.catalog_locate_ms + elapsed_ms, 3)
        # File counts come from catalog reads themselves so locate does not double-count.
        if files_read:
            self.catalog_files_read += files_read

    def add_catalog_files(self, files_read: int) -> None:
        self.catalog_files_read += files_read

    def add_load_json(self, elapsed_ms: float) -> None:
        self.load_json_ms = round(self.load_json_ms + elapsed_ms, 3)

    def add_graph_metadata(self, elapsed_ms: float) -> None:
        self.graph_metadata_ms = round(self.graph_metadata_ms + elapsed_ms, 3)

    def add_graph_download(self, elapsed_ms: float, byte_count: int) -> None:
        self.graph_download_ms = round(self.graph_download_ms + elapsed_ms, 3)
        self.graph_download_bytes += byte_count

    def to_log(self) -> dict[str, Any]:
        return {
            "event": "request_timing",
            "method": self.method,
            "path": self.path,
            "status": self.status,
            "total_ms": self.total_ms,
            "auth_ms": self.auth_ms,
            "member_cache_hit": self.member_cache_hit,
            "catalog_locate_ms": self.catalog_locate_ms,
            "catalog_files_read": self.catalog_files_read,
            "load_json_ms": self.load_json_ms,
            "graph_metadata_ms": self.graph_metadata_ms,
            "graph_download_ms": self.graph_download_ms,
            "graph_download_bytes": self.graph_download_bytes,
            "transcode_ms": self.transcode_ms,
            "onedrive_token_ms": self.onedrive_token_ms,
            "onedrive_token_load_ms": self.onedrive_token_load_ms,
            "onedrive_token_exchange_ms": self.onedrive_token_exchange_ms,
            "onedrive_token_save_ms": self.onedrive_token_save_ms,
            "onedrive_token_saved": self.onedrive_token_saved,
            "content_id": self.content_id,
            "variant": self.variant,
            "order": self.order,
            "process_started_at": self.process_started_at,
        }


def current_timing() -> RequestTiming | None:
    return _TIMING.get()


def bind_timing(timing: RequestTiming) -> Token[RequestTiming | None]:
    return _TIMING.set(timing)


def reset_timing(token: Token[RequestTiming | None]) -> None:
    _TIMING.reset(token)


def should_time_request(method: str, path: str) -> bool:
    if method == "POST" and path in ("/api/v1/auth/login", "/api/v1/auth/refresh"):
        return True
    if method != "GET":
        return False
    if path.startswith("/api/v1/images/") and path.count("/") == 4:
        return True
    if path.startswith("/api/v1/media/") and path.count("/") == 5:
        return True
    if path.startswith("/api/v1/catalog/"):
        parts = path.split("/")
        return len(parts) == 6 and parts[4] in {"family", "private"} and bool(parts[5])
    return False


def extract_request_fields(method: str, path: str, query_order: str | None) -> dict[str, Any]:
    fields: dict[str, Any] = {"content_id": None, "variant": None, "order": None}
    parts = path.split("/")
    if method == "GET" and path.startswith("/api/v1/images/") and len(parts) == 5:
        fields["content_id"] = parts[4]
    elif method == "GET" and path.startswith("/api/v1/media/") and len(parts) == 6:
        fields["content_id"] = parts[4]
        fields["variant"] = parts[5]
        if query_order is not None and query_order != "":
            try:
                fields["order"] = int(query_order)
            except ValueError:
                fields["order"] = None
    return fields


def emit_timing_line(timing: RequestTiming) -> None:
    sys.stdout.write(json.dumps(timing.to_log(), ensure_ascii=False, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def record_auth(elapsed_ms: float, cache_hit: bool | None) -> None:
    timing = current_timing()
    if timing is not None:
        timing.add_auth(elapsed_ms, cache_hit)


def record_locate(locate_ms: float, files_read: int = 0) -> None:
    timing = current_timing()
    if timing is not None:
        timing.add_locate(locate_ms, files_read)


def record_catalog_files(files_read: int) -> None:
    timing = current_timing()
    if timing is not None:
        timing.add_catalog_files(files_read)


def record_load_json(elapsed_ms: float) -> None:
    timing = current_timing()
    if timing is not None:
        timing.add_load_json(elapsed_ms)


def record_graph_metadata(elapsed_ms: float) -> None:
    timing = current_timing()
    if timing is not None:
        timing.add_graph_metadata(elapsed_ms)


def record_graph_download(elapsed_ms: float, byte_count: int) -> None:
    timing = current_timing()
    if timing is not None:
        timing.add_graph_download(elapsed_ms, byte_count)


def record_onedrive_token_wait(waited_ms: float) -> None:
    timing = current_timing()
    if timing is not None:
        # Parallel reads in one request wait on the same refresh.
        timing.onedrive_token_ms = max(timing.onedrive_token_ms, round(waited_ms, 3))


def record_onedrive_token_stage(stage: Literal["load", "exchange", "save"], stage_ms: float) -> None:
    timing = current_timing()
    if timing is None:
        return
    if stage == "load":
        timing.onedrive_token_load_ms = round(stage_ms, 3)
    elif stage == "exchange":
        timing.onedrive_token_exchange_ms = round(stage_ms, 3)
    else:
        timing.onedrive_token_save_ms = round(stage_ms, 3)
        timing.onedrive_token_saved = True


def elapsed_ms(started: float) -> float:
    return _ms(started)
