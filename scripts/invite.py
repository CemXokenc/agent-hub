"""Print a one-time login code for the web chat.

Usage (from the project root):
    uv run python -m scripts.invite oleksandr --admin
    uv run python -m scripts.invite friend
"""

import argparse
import asyncio
import sys

from app.core.database import SessionLocal, engine
from app.modules.auth import service
from app.modules.auth.constants import LOGIN_CODE_TTL_MINUTES


async def run(args: argparse.Namespace) -> int:
    try:
        async with SessionLocal.begin() as session:
            code = await service.create_login_code(session, args.name, admin=args.admin)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    # Printed only after the commit succeeded.
    print(
        f"Login code for {args.name.strip()} (one use, {LOGIN_CODE_TTL_MINUTES} minutes):\n{code}"
    )
    return 0


async def main() -> int:
    parser = argparse.ArgumentParser(description="Invite a user to the web chat")
    parser.add_argument("name", help="user name (the user is created if needed)")
    parser.add_argument("--admin", action="store_true", help="no request limits")
    args = parser.parse_args()
    try:
        return await run(args)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
