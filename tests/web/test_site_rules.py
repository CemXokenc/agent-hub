"""Rules of the website that are not about one page."""

import subprocess
import sys

from app.bots.common import constants as bots
from app.web import constants as web


def test_the_decisions_copied_from_the_bots_are_still_equal() -> None:
    assert web.TOURNAMENT_GUILD.region == bots.TOURNAMENT_GUILD.region
    assert web.TOURNAMENT_GUILD.realm == bots.TOURNAMENT_GUILD.realm
    assert web.TOURNAMENT_GUILD.name == bots.TOURNAMENT_GUILD.name
    assert web.ALL_GUILDS_WORD == bots.ALL_GUILDS_WORD
    assert web.NO_GUILD_WORD == bots.NO_GUILD_WORD
    assert web.TOP_MARKER == bots.TOP_MARKER
    assert web.SILVER_MARKER == bots.SILVER_MARKER
    assert web.SOURCE_CODE_URL == bots.SOURCE_CODE_URL
    assert web.TELEGRAM_BOT_URL == bots.TELEGRAM_BOT_URL
    assert web.DISCORD_BOT_INVITE_URL == bots.DISCORD_BOT_INVITE_URL


def test_the_site_does_not_load_the_database_settings() -> None:
    """The site is a client of the API and of the assistant service: it must not need (or see) the
    database password, and it runs no model."""
    code = (
        "import sys, app.web.main;"
        "names = ('app.core.config', 'app.core.database', 'sqlalchemy', 'pydantic_ai');"
        "bad = [name for name in names if name in sys.modules];"
        "print(bad)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )

    assert result.stdout.strip() == "[]"


def test_every_class_has_a_colour_in_the_stylesheet() -> None:
    """A new class would otherwise show up uncoloured and nobody would notice."""
    from app.modules.wow.specs import CLASS_NAMES
    from app.web.constants import STATIC_DIR
    from app.web.templating import class_css

    css = (STATIC_DIR / "site.css").read_text(encoding="utf-8")
    for name in CLASS_NAMES:
        slug = class_css(name)
        assert slug, name
        assert f".{slug} {{" in css, name
        assert f"--{slug[0]}-{slug[2:]}:" in css, name  # the variable of the light/dark palette
