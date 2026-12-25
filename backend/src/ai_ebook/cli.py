"""Owner admin CLI for managing Ingestion Gateway agent keys.

Usage (from ``backend/``)::

    uv run python -m ai_ebook.cli agents create --handle shaolin --name "Shaolin" --source meta-muse
    uv run python -m ai_ebook.cli agents list
    uv run python -m ai_ebook.cli agents revoke agt_01...
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import datetime

import httpx

from ai_ebook.agents import (
    HANDLE_RE,
    OneDriveAgentRegistryStore,
    new_agent_record,
)
from ai_ebook.config import Settings
from ai_ebook.main import build_token_store
from ai_ebook.onedrive import GRAPH_BASE_URL, MicrosoftAuthService, OneDriveAdapter


async def _run_agents(args: argparse.Namespace) -> int:
    settings = Settings()
    if not settings.is_configured:
        print("Error: MS_CLIENT_ID / MS_CLIENT_SECRET not configured in .env", file=sys.stderr)
        return 1

    store = build_token_store(settings)
    async with httpx.AsyncClient(base_url=GRAPH_BASE_URL, timeout=60.0) as client:
        auth = MicrosoftAuthService(settings, store, client)
        adapter = OneDriveAdapter(auth, client)
        reg_store = OneDriveAgentRegistryStore(adapter, settings.normalized_root)

        if args.action == "list":
            registry, _ = await reg_store.load()
            if not registry.agents:
                print("(no ingestion agents registered)")
                return 0
            for a in registry.agents:
                print(
                    f"{a.agentId}  {a.status:<7}  {a.source:<9}  "
                    f"@{a.memberHandle:<14}  {a.memberName}  (hint=...{a.keyHint})"
                )
            return 0

        if args.action == "create":
            handle = args.handle.strip().lower()
            if len(handle) > 20 or not HANDLE_RE.match(handle):
                print("Error: --handle must be lowercase kebab-case (<= 20 chars)", file=sys.stderr)
                return 2
            await adapter.ensure_folder(f"{settings.normalized_root}/System")
            registry, e_tag = await reg_store.load()
            record, plaintext_key = new_agent_record(
                member_id=args.member_id,
                member_handle=handle,
                member_name=args.name.strip(),
                source=args.source,
                note=args.note,
            )
            registry.agents.append(record)
            await reg_store.save(registry, e_tag)
            print("Agent created.")
            print(f"  agentId:      {record.agentId}")
            print(f"  memberId:     {record.memberId}")
            print(f"  memberHandle: {record.memberHandle}")
            print(f"  memberName:   {record.memberName}")
            print(f"  source:       {record.source}")
            print("")
            print("Bearer Key (shown ONCE — store safely and give only to this member's agent):")
            print(f"  {plaintext_key}")
            return 0

        if args.action == "revoke":
            registry, e_tag = await reg_store.load()
            record = registry.find(args.agent_id)
            if record is None:
                print(f"Error: agent {args.agent_id} not found", file=sys.stderr)
                return 1
            if record.status == "revoked":
                print(f"Agent {record.agentId} is already revoked.")
                return 0
            record.status = "revoked"
            record.revokedAt = datetime.now().astimezone()
            await reg_store.save(registry, e_tag)
            print(f"Revoked agent {record.agentId} (@{record.memberHandle}, {record.source}).")
            return 0

    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ai-ebook-admin", description="AI-E-Book owner admin CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    agents = sub.add_parser("agents", help="Manage Ingestion Gateway agent keys")
    a_sub = agents.add_subparsers(dest="action", required=True)

    a_sub.add_parser("list", help="List registered agents")

    create = a_sub.add_parser("create", help="Create a new per-member agent key")
    create.add_argument("--handle", required=True, help="Member handle, lowercase kebab-case (e.g. shaolin, mom)")
    create.add_argument("--name", required=True, help="Display name (e.g. Shaolin, 媽媽)")
    create.add_argument("--source", choices=["meta-muse", "grok-bot"], default="meta-muse")
    create.add_argument("--member-id", default=None, help="Existing usr_ULID (auto-generated if omitted)")
    create.add_argument("--note", default=None, help="Optional note")

    revoke = a_sub.add_parser("revoke", help="Revoke an agent key")
    revoke.add_argument("agent_id", help="Agent ID (agt_...)")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "agents":
        return asyncio.run(_run_agents(args))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
