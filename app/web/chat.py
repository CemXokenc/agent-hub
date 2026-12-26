"""The login and the chat with the agent. The site keeps the session token in a cookie and passes
it to the assistant service; it never checks or stores anything itself."""

import logging
from typing import Annotated, cast
from urllib.parse import parse_qs, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse

from app.clients.orchestrator import OrchestratorClient, OrchestratorError
from app.modules.wow.constants import RANKING_MAX_LIMIT, TOURNAMENT_DEFAULT_TOP
from app.orchestrator.constants import (
    DAY_LIMIT,
    HISTORY_TURNS,
    LOGIN_CODE_MAX_LENGTH,
    MAX_PROMPT_CHARS,
    MINUTE_LIMIT,
)
from app.web.answers import Answer, build_answer
from app.web.config import WebSettings
from app.web.constants import (
    CHAT_MAX_ROWS,
    FORM_MAX_BYTES,
    MAX_CONVERSATION_ID,
    SESSION_COOKIE,
    SESSION_COOKIE_MAX_AGE,
)
from app.web.templating import render

logger = logging.getLogger(__name__)

WRONG_CODE = "The code is wrong, used or expired."
ASSISTANT_UNAVAILABLE = "The assistant is unavailable right now. Try again later."
EMPTY_MESSAGE = "Write a message first."
LONG_MESSAGE = f"A message is at most {MAX_PROMPT_CHARS} characters long."

# What a visitor's browser or a proxy must not keep.
_NO_STORE = {"Cache-Control": "no-store"}

router = APIRouter()


def get_orchestrator(request: Request) -> OrchestratorClient:
    """404 while the site runs without the assistant."""
    client = getattr(request.app.state, "orchestrator", None)
    if client is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    return cast(OrchestratorClient, client)


Orchestrator = Annotated[OrchestratorClient, Depends(get_orchestrator)]


def _check_origin(request: Request) -> None:
    """A POST must come from a page of this site (CSRF; the cookie is SameSite=Strict too)."""
    settings: WebSettings = request.app.state.settings
    origin = request.headers.get("origin", "")
    if settings.site_host:
        same = origin.lower() == settings.site_url.lower()
    else:  # a local run: the site does not know its address
        same = bool(origin) and urlsplit(origin).netloc == request.headers.get("host")
    if not same:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN)


async def _read_form(request: Request) -> dict[str, str]:
    """An urlencoded form. The body is bounded: anybody can send a POST."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > FORM_MAX_BYTES:
            raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE)
    fields = parse_qs(body.decode(errors="replace"))
    return {name: values[0].strip() for name, values in fields.items()}


def _set_session(request: Request, response: Response, token: str) -> None:
    settings: WebSettings = request.app.state.settings
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_COOKIE_MAX_AGE,
        httponly=True,
        samesite="strict",
        secure=bool(settings.site_host),  # a public address is HTTPS (Caddy)
    )


def _to_login(request: Request) -> Response:
    """The session is gone. htmx would follow a 303 itself and swap the login page into the chat,
    so it gets a header that makes the browser load the page."""
    response: Response
    if request.headers.get("hx-request"):
        response = Response(status_code=status.HTTP_204_NO_CONTENT)
        response.headers["HX-Redirect"] = "/login"
    else:
        response = RedirectResponse("/login", status_code=status.HTTP_303_SEE_OTHER)
    response.delete_cookie(SESSION_COOKIE)
    return response


def _chat_page(
    request: Request,
    *,
    message: str = "",
    conversation_id: int | None = None,
    turn: tuple[str, Answer] | None = None,
) -> HTMLResponse:
    response = render(
        request,
        "chat.html",
        {
            "message": message,
            "conversation_id": conversation_id,
            "turn": turn,
            "default_rows": CHAT_MAX_ROWS,
            "max_rows": RANKING_MAX_LIMIT,
            "tournament_rows": TOURNAMENT_DEFAULT_TOP,
            "history_turns": HISTORY_TURNS,
            "minute_limit": MINUTE_LIMIT[1],
            "day_limit": DAY_LIMIT[1],
            "max_chars": MAX_PROMPT_CHARS,
        },
    )
    response.headers.update(_NO_STORE)
    return response


def home_page(request: Request) -> Response:
    """`/`: the chat for a visitor with a session cookie, else the page about the platform."""
    chat_enabled = getattr(request.app.state, "orchestrator", None) is not None
    if chat_enabled and SESSION_COOKIE in request.cookies:
        # `?q=` fills the field: the example phrases work without JavaScript. Nothing is sent.
        return _chat_page(request, message=request.query_params.get("q", "")[:MAX_PROMPT_CHARS])
    response = render(request, "home.html")
    if chat_enabled:
        response.headers.update(_NO_STORE)  # the same address shows the chat after a login
    return response


def _login_page(request: Request, error: str = "", status_code: int = 200) -> HTMLResponse:
    response = render(
        request,
        "login.html",
        {"error": error, "max_length": LOGIN_CODE_MAX_LENGTH},
        status_code,
    )
    response.headers.update(_NO_STORE)
    return response


@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, orchestrator: Orchestrator) -> HTMLResponse:
    return _login_page(request)


@router.post("/login")
async def log_in(request: Request, orchestrator: Orchestrator) -> Response:
    _check_origin(request)
    code = (await _read_form(request)).get("code", "")
    if not code or len(code) > LOGIN_CODE_MAX_LENGTH:
        return _login_page(request, WRONG_CODE, status.HTTP_401_UNAUTHORIZED)
    try:
        token = await orchestrator.login(code)
    except OrchestratorError as error:
        if error.status_code == status.HTTP_401_UNAUTHORIZED:
            return _login_page(request, WRONG_CODE, status.HTTP_401_UNAUTHORIZED)
        logger.warning("Login failed: %s", error)
        return _login_page(request, ASSISTANT_UNAVAILABLE, status.HTTP_502_BAD_GATEWAY)
    response = RedirectResponse("/", status_code=status.HTTP_303_SEE_OTHER)
    _set_session(request, response, token)
    return response


@router.post("/logout")
async def log_out(request: Request, orchestrator: Orchestrator) -> Response:
    _check_origin(request)
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        try:
            await orchestrator.logout(token)
        except OrchestratorError as error:
            # The browser forgets the token anyway; the session stays until it expires.
            logger.warning("Logout failed: %s", error)
    response = RedirectResponse("/", status_code=status.HTTP_303_SEE_OTHER)
    response.delete_cookie(SESSION_COOKIE)
    return response


def _conversation_id(text: str) -> int | None:
    """The hidden field of the form; a wrong value starts a new conversation."""
    if not text.isdecimal() or len(text) > len(str(MAX_CONVERSATION_ID)):
        return None
    number = int(text)
    return number if 0 < number <= MAX_CONVERSATION_ID else None


@router.post("/chat", response_class=HTMLResponse)
async def chat_turn(request: Request, orchestrator: Orchestrator) -> Response:
    """The whole page with the new turn; htmx appends the turn to the ones on the screen.

    A turn that failed is a normal page too (htmx does not swap error statuses).
    """
    _check_origin(request)
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return _to_login(request)
    form = await _read_form(request)
    message = form.get("message", "")
    conversation_id = _conversation_id(form.get("conversation_id", ""))

    def page(answer: Answer) -> HTMLResponse:
        return _chat_page(request, conversation_id=conversation_id, turn=(message, answer))

    if not message:
        return page(Answer(text=EMPTY_MESSAGE, failed=True))
    if len(message) > MAX_PROMPT_CHARS:
        return page(Answer(text=LONG_MESSAGE, failed=True))
    try:
        reply = await orchestrator.chat(token, message, conversation_id)
    except OrchestratorError as error:
        if error.status_code == status.HTTP_401_UNAUTHORIZED:
            return _to_login(request)
        logger.warning("The chat turn failed: %s", error)
        if error.status_code == status.HTTP_404_NOT_FOUND:
            conversation_id = None  # not ours (another user logged in in this browser)
        return page(Answer(text=error.detail or ASSISTANT_UNAVAILABLE, failed=True))
    conversation_id = reply.conversation_id
    return page(build_answer(reply))
