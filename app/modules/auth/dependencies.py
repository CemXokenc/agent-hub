"""FastAPI dependency that protects write endpoints."""

from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import APIKeyHeader

from app.core.database import DbSession
from app.modules.auth import service
from app.modules.auth.constants import API_KEY_HEADER
from app.modules.auth.models import User

# auto_error=False: we answer 401 ourselves, the same way for a missing and a wrong key.
api_key_header = APIKeyHeader(name=API_KEY_HEADER, auto_error=False)


async def require_user(db: DbSession, key: Annotated[str | None, Depends(api_key_header)]) -> User:
    user = await service.find_active_user(db, key) if key else None
    # End the read-only transaction: the endpoint may wait a long time for raider.io, and it
    # must not hold a database connection meanwhile.
    await db.commit()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid API key",
            headers={"WWW-Authenticate": "APIKey"},
        )
    return user


CurrentUser = Annotated[User, Depends(require_user)]
