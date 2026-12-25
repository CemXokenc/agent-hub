"""Shared test fixtures.

Tests run against a SEPARATE database named `<db_name>_test` on the same Postgres server,
so they never touch your real data. conftest creates that database itself.
"""

from collections.abc import AsyncIterator

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

import app.modules.assistant.models as assistant_models  # noqa: F401
import app.modules.auth.models as auth_models  # noqa: F401
import app.modules.wow.models as wow_models  # noqa: F401  (importing registers tables in Base.metadata)
from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app

TEST_DB_NAME = f"{settings.postgres_db}_test"


@pytest_asyncio.fixture(scope="session")
async def engine() -> AsyncIterator[AsyncEngine]:
    """Create the test database (if missing) and its tables. Once per test run."""
    # CREATE DATABASE cannot run inside a transaction, hence AUTOCOMMIT.
    admin = create_async_engine(settings.make_url("postgres"), isolation_level="AUTOCOMMIT")
    async with admin.connect() as connection:
        exists = await connection.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": TEST_DB_NAME}
        )
        if not exists:
            await connection.execute(text(f'CREATE DATABASE "{TEST_DB_NAME}"'))
    await admin.dispose()

    test_engine = create_async_engine(settings.make_url(TEST_DB_NAME))
    async with test_engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    yield test_engine
    await test_engine.dispose()


@pytest_asyncio.fixture
async def session_factory(engine: AsyncEngine) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """A session factory for code that opens its own sessions/transactions.

    After each test every table is truncated, so tests stay independent of each other.
    """
    yield async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        table_names = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
        await connection.execute(text(f"TRUNCATE {table_names} RESTART IDENTITY CASCADE"))


@pytest_asyncio.fixture
async def session(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    """A single session for one test (cleanup is done by the session_factory fixture)."""
    async with session_factory() as db_session:
        yield db_session


@pytest_asyncio.fixture
async def client(session: AsyncSession) -> AsyncIterator[AsyncClient]:
    """HTTP client that talks straight to the app (no network) but uses the test database."""

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        yield session

    # dependency_overrides swaps the get_db dependency for our test-database version.
    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client
    app.dependency_overrides.clear()
