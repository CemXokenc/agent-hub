"""List, block and link the users of the assistant.

Usage (from the project root):
    uv run python -m scripts.users list
    uv run python -m scripts.users block telegram:123456
    uv run python -m scripts.users unblock telegram:123456
    uv run python -m scripts.users link telegram 123456 oleksandr
"""

import argparse
import asyncio
import sys

from app.core.database import SessionLocal, engine
from app.modules.auth import service
from app.modules.auth.constants import IdentityProvider


async def run(args: argparse.Namespace) -> int:
    try:
        async with SessionLocal.begin() as session:
            if args.command == "list":
                for user, identities in await service.list_users(session):
                    flags = ("admin " if user.is_admin else "") + (
                        "active" if user.is_active else "BLOCKED"
                    )
                    accounts = ", ".join(
                        f"{i.provider} {i.external_id} ({i.display_name})" for i in identities
                    )
                    print(f"{user.name}  {flags}  {accounts}".rstrip())
                return 0
            if args.command == "link":
                await service.link_identity(
                    session, IdentityProvider(args.provider), args.external_id, args.name
                )
                done = f"Linked {args.provider} {args.external_id} to {args.name}"
            else:
                await service.set_user_active(session, args.name, active=args.command == "unblock")
                done = f"{args.command.title()}ed {args.name}"
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    # Printed only after the commit succeeded.
    print(done)
    return 0


async def main() -> int:
    parser = argparse.ArgumentParser(description="Manage the users of the assistant")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="all users and their messenger accounts")
    for command in ("block", "unblock"):
        commands.add_parser(command, help=f"{command} a user").add_argument("name")
    link = commands.add_parser("link", help="give a messenger account to a user")
    link.add_argument("provider", choices=[provider.value for provider in IdentityProvider])
    link.add_argument("external_id")
    link.add_argument("name")
    args = parser.parse_args()
    try:
        return await run(args)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
