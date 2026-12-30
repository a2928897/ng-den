"""Write Secret Manager versions without letting old ones pile up.

Secret Manager bills every enabled or disabled version. Only destroyed
versions are free. Any code that stores a new version of a secret goes
through ``add_secret_version`` (see AGENTS.md).
"""

from __future__ import annotations

import json
import sys
from typing import Any

MAX_SECRET_VERSIONS = 3
SECRET_CLEANUP_CALL_TIMEOUT_SEC = 5.0


def add_secret_version(client: Any, parent: str, data: bytes) -> None:
    """Store ``data`` as the newest version, then destroy all but the newest few.

    A failed write raises and destroys nothing. A failed cleanup is logged
    and never fails the caller, because the new value is already stored.
    The caller needs ``secretmanager.versions.list`` and
    ``secretmanager.versions.destroy`` on this secret.
    """
    written = client.add_secret_version(request={"parent": parent, "payload": {"data": data}})
    try:
        destroyed = destroy_old_secret_versions(client, parent, _number(written.name))
        if destroyed:
            _log("INFO", "secret_versions_destroyed", count=destroyed)
    except Exception as exc:
        # Only the type: API error text can carry project and secret names.
        _log("WARNING", "secret_cleanup_failed", error=type(exc).__name__)


def destroy_old_secret_versions(client: Any, parent: str, written: int) -> int:
    """Keep the newest ``MAX_SECRET_VERSIONS`` enabled versions; destroy the rest.

    Safe across instances. Version numbers only grow and every instance runs
    this after its own write, so the last cleanup sees every version. A stale
    listing destroys fewer versions, never one of the newest. The version just
    written goes only when that many newer enabled versions already exist.
    """
    from google.api_core.exceptions import FailedPrecondition

    listed = client.list_secret_versions(
        request={"parent": parent, "filter": "state:ENABLED OR state:DISABLED"},
        timeout=SECRET_CLEANUP_CALL_TIMEOUT_SEC,
    )
    # Compare numbers only: returned names use the project number.
    active: dict[int, str] = {}
    enabled: set[int] = set()
    for version in listed:
        state = getattr(version.state, "name", version.state)
        if state not in ("ENABLED", "DISABLED"):
            continue
        number = _number(version.name)
        active[number] = version.name
        if state == "ENABLED":
            enabled.add(number)
    # Count the new version even if the listing does not show it yet.
    enabled.add(written)

    kept = set(sorted(enabled, reverse=True)[:MAX_SECRET_VERSIONS])
    destroyed = 0
    for number in sorted(active.keys() - kept):
        try:
            client.destroy_secret_version(
                request={"name": active[number]},
                timeout=SECRET_CLEANUP_CALL_TIMEOUT_SEC,
            )
        except FailedPrecondition:
            continue  # Another instance destroyed it first.
        destroyed += 1
    return destroyed


def _number(name: str) -> int:
    """``projects/{p}/secrets/{s}/versions/{n}`` -> ``n``. Higher is newer."""
    return int(name.rsplit("/versions/", 1)[1])


def _log(severity: str, event: str, **fields: Any) -> None:
    """One JSON line on stderr, so command-line output on stdout stays clean."""
    line = {"severity": severity, "message": event, "event": event, **fields}
    sys.stderr.write(json.dumps(line, separators=(",", ":")) + "\n")
    sys.stderr.flush()
