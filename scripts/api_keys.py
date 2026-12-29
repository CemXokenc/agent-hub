"""Manage API keys.

Usage (from the project root):
    uv run python -m scripts.api_keys create oleksandr
    uv run python -m scripts.api_keys list
    uv run python -m scripts.api_keys revoke ah_AbCd1234
"""

import argparse
import asyncio
import sys

from app.core.database import SessionLocal, engine
from app.modules.auth import service


async def run(args: argparse.Namespace) -> int:
    async with SessionLocal.begin() as session:
        if args.command == "create":
            try:
                key = await service.create_api_key(session, args.user)
            except ValueError as error:
                print(error, file=sys.stderr)
                return 1
        elif args.command == "list":
            for name, stored in await service.list_api_keys(session):
                state = "revoked" if stored.revoked_at else "active"
                print(f"{stored.prefix}  {name}  {state}  {stored.created_at:%Y-%m-%d}")
            return 0
        else:
            revoked = await service.revoke_api_key(session, args.prefix)
            print(f"Revoked {revoked} key(s)")
            return 0 if revoked else 1
    # Printed only after the commit succeeded.
    print(f"API key for {args.user} (shown once, store it safely):\n{key}")
    return 0


async def main() -> int:
    parser = argparse.ArgumentParser(description="Manage API keys")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("create", help="issue a key (creates the user if needed)").add_argument(
        "user"
    )
    commands.add_parser("list", help="show all keys")
    commands.add_parser("revoke", help="disable a key").add_argument("prefix")
    args = parser.parse_args()
    try:
        return await run(args)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
