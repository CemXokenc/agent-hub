"""Application settings.

All values come from environment variables or from the `.env` file in the project root.
Pydantic validates them at startup: if something is missing, the app fails immediately
with a clear error instead of crashing halfway through a request.
"""

from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

from app.core.paths import BASE_DIR


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # BASE_DIR makes the path independent of the terminal's current directory.
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",  # unknown variables in .env are not an error
    )

    # Lowercase field names match POSTGRES_DB etc.: pydantic-settings is case-insensitive.
    postgres_db: str = "agent_hub"
    postgres_user: str = "postgres"
    # SecretStr hides the value in logs and in print(settings).
    # There is intentionally no default: the app must not start without a password.
    postgres_password: SecretStr
    postgres_host: str = "localhost"
    postgres_port: int = 5432

    # raider.io request budget: at most N requests per sliding window of S seconds.
    # Defaults come from the old bot (190 requests, then a 120 s pause); tune them in .env.
    raider_io_max_requests: int = Field(default=190, ge=1)
    raider_io_window_seconds: float = Field(default=120.0, gt=0)

    # Warcraft Logs API client (WoW Forever); empty = the logs are not read.
    wcl_client_id: str = ""
    wcl_client_secret: SecretStr = SecretStr("")

    # Background worker (app/worker.py).
    # An IP address, not "localhost": Windows tries IPv6 first, which outlasts arq's 1 s timeout.
    redis_url: str = "redis://127.0.0.1:6379/0"

    # Weekly audit of the assistant: where the reports go (the worker writes them).
    reports_dir: Path = BASE_DIR / "reports"

    def make_url(self, database: str | None = None) -> URL:
        """Build the Postgres connection URL.

        URL.create escapes special characters in the password correctly. Building the
        string by hand (f"...{password}@...") breaks as soon as the password contains
        characters such as `@` or `/`.
        """
        return URL.create(
            drivername="postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=database or self.postgres_db,
        )

    @property
    def database_url(self) -> URL:
        return self.make_url()


# Fields are read from the environment / .env, so no arguments are passed here.
settings = Settings()
