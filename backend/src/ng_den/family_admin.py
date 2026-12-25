"""Owner CLI for family member accounts.

Usage (from ``backend/``)::

    uv run family-admin create-user --username member --display-name Member --role member
    uv run family-admin reset-password --username member
    uv run family-admin set-role --username admin --role admin
    uv run family-admin disable --username guest
    uv run family-admin list
"""

from __future__ import annotations

import argparse
import asyncio
import sys

import httpx

from ng_den.config import Settings
from ng_den.family_auth import AuthError, RefreshSessionStore
from ng_den.main import build_token_store
from ng_den.members import MemberStore
from ng_den.onedrive import GRAPH_BASE_URL, MicrosoftAuthService, NotAuthorizedError, OneDriveAdapter


async def _with_store(callback):
    settings = Settings()
    if not settings.is_configured:
        print("Error: MS_CLIENT_ID / MS_CLIENT_SECRET not configured in .env", file=sys.stderr)
        return 1
    store = build_token_store(settings)
    if not store.has_token:
        print("Error: OneDrive is not connected. No refresh token is available.", file=sys.stderr)
        return 1
    async with httpx.AsyncClient(base_url=GRAPH_BASE_URL, timeout=60.0) as client:
        auth = MicrosoftAuthService(settings, store, client)
        adapter = OneDriveAdapter(auth, client)
        members = MemberStore(adapter, settings.normalized_root, cache_ttl=0)
        sessions = RefreshSessionStore(adapter, settings.normalized_root)
        try:
            return await callback(members, sessions)
        except AuthError as exc:
            print(f"Error: {exc.detail}", file=sys.stderr)
            return 1
        except NotAuthorizedError as exc:
            print(f"Error: {exc.message}", file=sys.stderr)
            return 1


async def run_command(args: argparse.Namespace) -> int:
    async def handle(members: MemberStore, sessions: RefreshSessionStore) -> int:
        if args.command == "list":
            rows = await members.list_members()
            if not rows:
                print("(no family members)")
                return 0
            for row in rows:
                print(
                    f"{row.get('userId')}  {row.get('status', ''):<8}  {row.get('role', ''):<6}  "
                    f"{row.get('username')}  {row.get('displayName')}"
                )
            return 0
        if args.command == "create-user":
            member, password = await members.create_user(
                username=args.username,
                display_name=args.display_name,
                role=args.role,
                avatar_color=args.avatar_color,
            )
            print("Member created.")
            print(f"  userId:      {member['userId']}")
            print(f"  username:    {member['username']}")
            print(f"  displayName: {member['displayName']}")
            print(f"  role:        {member['role']}")
            print("")
            print("Initial password (shown ONCE — give it only to this member):")
            print(f"  {password}")
            return 0
        if args.command == "reset-password":
            member = await members.find_by_username(args.username)
            password = await members.reset_password(args.username)
            if member:
                await sessions.revoke_user(member["userId"])
            print("Password reset.")
            print("Initial password (shown ONCE — give it only to this member):")
            print(f"  {password}")
            return 0
        if args.command == "set-role":
            member = await members.set_role(args.username, args.role)
            print(f"Role updated: {member['username']} -> {member['role']}")
            return 0
        if args.command == "disable":
            member = await members.disable(args.username)
            await sessions.revoke_user(member["userId"])
            print(f"Disabled {member['username']}.")
            return 0
        return 2

    return await _with_store(handle)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="family-admin", description="ng-den family member admin")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="List family members")

    create = sub.add_parser("create-user", help="Create a family member and print an initial password")
    create.add_argument("--username", required=True)
    create.add_argument("--display-name", required=True)
    create.add_argument("--role", choices=["owner", "admin", "member", "viewer"], default="member")
    create.add_argument("--avatar-color", default="#3b6ea5")

    reset = sub.add_parser("reset-password", help="Reset a member password and print the new initial password")
    reset.add_argument("--username", required=True)

    role = sub.add_parser("set-role", help="Change a member role")
    role.add_argument("--username", required=True)
    role.add_argument("--role", choices=["admin", "member", "viewer"], required=True)

    disable = sub.add_parser("disable", help="Disable a member account")
    disable.add_argument("--username", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return asyncio.run(run_command(args))


if __name__ == "__main__":
    raise SystemExit(main())
