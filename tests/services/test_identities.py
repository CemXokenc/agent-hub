import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth import service as auth
from app.modules.auth.constants import IdentityProvider

TELEGRAM = IdentityProvider.TELEGRAM


async def test_link_moves_an_account_to_another_user(session: AsyncSession) -> None:
    await auth.create_login_code(session, "owner", admin=True)
    await auth.get_or_create_identity_user(session, TELEGRAM, "1", "Sam")

    await auth.link_identity(session, TELEGRAM, "1", "owner")

    user = await auth.get_or_create_identity_user(session, TELEGRAM, "1", "Sam")
    assert (user.name, user.is_admin) == ("owner", True)


async def test_link_refuses_unknown_and_blocked(session: AsyncSession) -> None:
    await auth.create_login_code(session, "owner")
    with pytest.raises(ValueError, match="has written"):
        await auth.link_identity(session, TELEGRAM, "404", "owner")

    await auth.get_or_create_identity_user(session, TELEGRAM, "1", "Sam")
    with pytest.raises(ValueError, match="no user"):
        await auth.link_identity(session, TELEGRAM, "1", "nobody")

    await auth.set_user_active(session, "telegram:1", active=False)
    with pytest.raises(ValueError, match="blocked"):
        await auth.link_identity(session, TELEGRAM, "1", "owner")


async def test_people_cannot_take_the_name_of_a_bot_user(session: AsyncSession) -> None:
    with pytest.raises(ValueError, match="reserved"):
        await auth.create_login_code(session, "telegram:1")
    with pytest.raises(ValueError, match="reserved"):
        await auth.create_api_key(session, "discord:1")
