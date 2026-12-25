"""Ingestion agent registry: one revocable push key per family member's agent.

Keys look like ``aieb_agt_<ULID>_<secret>``. Only a SHA-256 hash of the
secret part is stored (the secret is 256 bits of randomness, so a fast hash
is sufficient). The registry lives at ``{ONEDRIVE_ROOT}/System/ingestion-agents.json``
and is only written by the owner's admin CLI.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
from datetime import datetime
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from ng_den.ids import new_id
from ng_den.onedrive import OneDriveAdapter, OneDriveError

Source = Literal["meta-muse", "grok-bot"]

SOURCE_PREFIX: dict[str, str] = {"meta-muse": "muse", "grok-bot": "grok"}

HANDLE_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_KEY_RE = re.compile(r"^(?:ngden|aieb)_(agt_[0-9A-HJKMNP-TV-Z]{26})_([A-Za-z0-9_-]{43})$")

REGISTRY_FILENAME = "ingestion-agents.json"


class AgentRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agentId: str
    memberId: str
    memberHandle: str = Field(pattern=HANDLE_RE.pattern, max_length=20)
    memberName: str = Field(min_length=1, max_length=40)
    source: Source
    keyHash: str
    keyHint: str
    status: Literal["active", "revoked"] = "active"
    createdAt: datetime
    revokedAt: datetime | None = None
    note: str | None = Field(default=None, max_length=200)


class AgentRegistry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schemaVersion: Literal[1] = 1
    revision: int = 0
    agents: list[AgentRecord] = Field(default_factory=list)

    def find(self, agent_id: str) -> AgentRecord | None:
        return next((a for a in self.agents if a.agentId == agent_id), None)


def hash_secret(secret: str) -> str:
    return "sha256:" + hashlib.sha256(secret.encode("utf-8")).hexdigest()


def generate_agent_key(agent_id: str) -> tuple[str, str, str]:
    """Return ``(plaintext_key, key_hash, key_hint)``. Show the key once only."""
    secret = secrets.token_urlsafe(32)
    return f"ngden_{agent_id}_{secret}", hash_secret(secret), secret[-4:]


def parse_agent_key(token: str) -> tuple[str, str] | None:
    match = _KEY_RE.match(token)
    if not match:
        return None
    return match.group(1), match.group(2)


def verify_agent_key(registry: AgentRegistry, token: str) -> AgentRecord | None:
    """Return the active agent for ``token``, or ``None``. Constant-time compare."""
    parsed = parse_agent_key(token)
    if parsed is None:
        return None
    agent_id, secret = parsed
    record = registry.find(agent_id)
    expected = record.keyHash if record else hash_secret(secrets.token_urlsafe(32))
    ok = hmac.compare_digest(expected, hash_secret(secret))
    if record is None or not ok or record.status != "active":
        return None
    return record


def new_agent_record(
    *, member_id: str | None, member_handle: str, member_name: str, source: str, note: str | None
) -> tuple[AgentRecord, str]:
    agent_id = new_id("agt")
    key, key_hash, hint = generate_agent_key(agent_id)
    record = AgentRecord(
        agentId=agent_id,
        memberId=member_id or new_id("usr"),
        memberHandle=member_handle,
        memberName=member_name,
        source=source,  # type: ignore[arg-type]
        keyHash=key_hash,
        keyHint=hint,
        createdAt=datetime.now().astimezone(),
        note=note,
    )
    return record, key


class AgentRegistrySource(Protocol):
    async def load(self) -> tuple[AgentRegistry, str | None]: ...


class OneDriveAgentRegistryStore:
    def __init__(self, adapter: OneDriveAdapter, root: str) -> None:
        self.adapter = adapter
        self.path = f"{root}/System/{REGISTRY_FILENAME}"

    async def load(self) -> tuple[AgentRegistry, str | None]:
        try:
            item = await self.adapter.get_item_by_path(self.path)
        except OneDriveError as exc:
            if exc.status_code == 404:
                return AgentRegistry(), None
            raise
        text = await self.adapter.download_text(self.path)
        return AgentRegistry.model_validate_json(text), item.e_tag

    async def save(self, registry: AgentRegistry, e_tag: str | None) -> None:
        registry.revision += 1
        body = json.dumps(registry.model_dump(mode="json"), ensure_ascii=False, indent=2)
        await self.adapter.upload_text(self.path, body, if_match=e_tag)


class CachedAgentRegistry:
    """Serves the registry from memory; revocations apply within ``ttl`` seconds."""

    def __init__(self, source: AgentRegistrySource, ttl: float = 60.0) -> None:
        self.source = source
        self.ttl = ttl
        self._registry: AgentRegistry | None = None
        self._loaded_at = 0.0

    async def get(self) -> AgentRegistry:
        if self._registry is None or time.monotonic() - self._loaded_at > self.ttl:
            self._registry, _ = await self.source.load()
            self._loaded_at = time.monotonic()
        return self._registry
