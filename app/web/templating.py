"""Jinja2 templates and what every page gets (the name of the site, the menu, the links)."""

from typing import Any

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.modules.wow.constants import BRONZE_MEDAL, GOLD_MEDAL, SILVER_MEDAL
from app.modules.wow.raider_io_links import character_url
from app.modules.wow.specs import CLASS_NAMES
from app.web.config import WebSettings
from app.web.constants import (
    DISCORD_BOT_INVITE_URL,
    NAV_MAIN,
    NAV_WOW,
    SESSION_COOKIE,
    SILVER_MARKER,
    SITE_NAME,
    SITE_TAGLINE,
    SOURCE_CODE_URL,
    TELEGRAM_BOT_URL,
    TEMPLATES_DIR,
    TOP_MARKER,
)


def _common(request: Request) -> dict[str, Any]:
    settings: WebSettings = request.app.state.settings
    path = request.url.path
    chat_enabled = getattr(request.app.state, "orchestrator", None) is not None
    return {
        "chat_enabled": chat_enabled,
        "logged_in": chat_enabled and SESSION_COOKIE in request.cookies,
        "site_name": SITE_NAME,
        "site_tagline": SITE_TAGLINE,
        "nav_main": NAV_MAIN,
        "nav_wow": NAV_WOW,
        "current_path": path,
        "canonical_url": f"{settings.site_url}{path}" if settings.site_url else "",
        "top_marker": TOP_MARKER,
        "silver_marker": SILVER_MARKER,
        "medals_icons": (GOLD_MEDAL, SILVER_MEDAL, BRONZE_MEDAL),
        "footer_links": (
            ("Source code", SOURCE_CODE_URL),
            ("Telegram bot", TELEGRAM_BOT_URL),
            ("Discord bot", DISCORD_BOT_INVITE_URL),
        ),
    }


# The CSS class that gives a row the colour of its WoW class (site.css has one rule per class; a
# test keeps the two in step). An unknown or missing class gets no colour.
CLASS_CSS = {name: "c-" + name.lower().replace(" ", "-") for name in CLASS_NAMES}


def class_css(class_name: str | None) -> str:
    return CLASS_CSS.get(class_name or "", "")


templates = Jinja2Templates(directory=TEMPLATES_DIR, context_processors=[_common])
templates.env.filters["class_css"] = class_css
templates.env.globals["character_url"] = character_url


def render(
    request: Request, name: str, context: dict[str, Any] | None = None, status_code: int = 200
) -> HTMLResponse:
    return templates.TemplateResponse(request, name, context or {}, status_code=status_code)
