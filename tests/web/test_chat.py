"""Login and chat of the website: over a faked assistant service, and once over the real one."""

import html
import json
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

import httpx
import pytest
from pydantic_ai import models
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.api import ApiClient
from app.clients.orchestrator import OrchestratorClient
from app.core.database import get_db
from app.modules.auth import service as auth
from app.orchestrator.agent import build_agent
from app.orchestrator.main import app as orchestrator_app
from app.orchestrator.router import get_agent, get_api
from app.web.cache import CachedApi
from app.web.chat import ASSISTANT_UNAVAILABLE, WRONG_CODE
from app.web.config import WebSettings
from app.web.constants import FORM_MAX_BYTES, SESSION_COOKIE
from app.web.main import create_app
from tests.web.helpers import kill, progress, progress_row, ranked, routes, site_for

ORIGIN = {"Origin": "http://site"}


class Assistant:
    """A faked assistant service: what it answers and what it was asked."""

    def __init__(self) -> None:
        self.answers: dict[str, httpx.Response] = {
            "/login": httpx.Response(200, json={"token": "session-token"}),
            "/logout": httpx.Response(204),
        }
        self.requests: list[httpx.Request] = []

    def reply(self, **fields: Any) -> None:
        body = {"conversation_id": 5, "kind": "text", **fields}
        self.answers["/chat"] = httpx.Response(200, json=body)

    def tool(self, name: str, args: dict[str, Any], data: Any) -> None:
        self.reply(kind="tool", tool=name, args=args, data=data)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.answers[request.url.path]


def site_with(
    service: httpx.AsyncClient, *, site_host: str = "", api: httpx.AsyncClient | None = None
) -> httpx.AsyncClient:
    api = api or httpx.AsyncClient(transport=httpx.MockTransport(routes({})), base_url="http://api")
    app = create_app(
        settings=WebSettings(_env_file=None, SITE_HOST=site_host, ORCHESTRATOR_URL=""),
        api=CachedApi(ApiClient(api), ttl_seconds=0, max_entries=8),
        orchestrator=OrchestratorClient(service),
    )
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://site")


@pytest.fixture
def assistant() -> Assistant:
    return Assistant()


@pytest.fixture
async def site(assistant: Assistant) -> AsyncIterator[httpx.AsyncClient]:
    service = httpx.AsyncClient(
        transport=httpx.MockTransport(assistant.handle), base_url="http://assistant"
    )
    async with service, site_with(service) as client:
        yield client


async def ask(site: httpx.AsyncClient, message: str = "hi", **fields: str) -> httpx.Response:
    site.cookies.set(SESSION_COOKIE, "session-token")
    return await site.post("/chat", data={"message": message, **fields}, headers=ORIGIN)


async def test_without_the_assistant_there_is_no_login_and_no_chat() -> None:
    async with site_for(routes({})) as site:
        site.cookies.set(SESSION_COOKIE, "left-over")
        home = await site.get("/")
        login = await site.get("/login")
        post = await site.post("/chat", data={"message": "hi"}, headers=ORIGIN)

    assert 'href="/login"' not in home.text
    assert 'action="/chat"' not in home.text
    assert login.status_code == post.status_code == 404


async def test_login_sets_a_protected_cookie_and_opens_the_chat(
    site: httpx.AsyncClient, assistant: Assistant
) -> None:
    before = await site.get("/")
    response = await site.post("/login", data={"code": " abc "}, headers=ORIGIN)
    after = await site.get("/")

    assert 'href="/login"' in before.text
    assert 'action="/chat"' not in before.text
    assert response.status_code == 303
    assert response.headers["location"] == "/"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    assert "secure" not in cookie  # a local run is plain HTTP
    assert json.loads(assistant.requests[0].content) == {"code": "abc"}
    assert 'action="/chat"' in after.text
    assert 'action="/logout"' in after.text
    assert after.headers["cache-control"] == "no-store"


async def test_on_a_public_address_the_cookie_is_secure_and_the_origin_is_exact(
    assistant: Assistant,
) -> None:
    service = httpx.AsyncClient(
        transport=httpx.MockTransport(assistant.handle), base_url="http://assistant"
    )
    async with service, site_with(service, site_host="hub.example") as site:
        good = await site.post(
            "/login", data={"code": "abc"}, headers={"Origin": "https://hub.example"}
        )
        plain = await site.post(
            "/login", data={"code": "abc"}, headers={"Origin": "http://hub.example"}
        )

    assert good.status_code == 303
    assert "secure" in good.headers["set-cookie"].lower()
    assert plain.status_code == 403


@pytest.mark.parametrize("path", ["/login", "/logout", "/chat"])
@pytest.mark.parametrize("headers", [{}, {"Origin": "http://evil.example"}, {"Origin": "null"}])
async def test_a_post_from_elsewhere_is_refused(
    site: httpx.AsyncClient, assistant: Assistant, path: str, headers: dict[str, str]
) -> None:
    site.cookies.set(SESSION_COOKIE, "session-token")

    response = await site.post(path, data={"code": "abc", "message": "hi"}, headers=headers)

    assert response.status_code == 403
    assert assistant.requests == []


async def test_a_wrong_code_and_a_broken_service_are_explained(
    site: httpx.AsyncClient, assistant: Assistant
) -> None:
    assistant.answers["/login"] = httpx.Response(401, json={"detail": "no"})
    wrong = await site.post("/login", data={"code": "abc"}, headers=ORIGIN)
    assistant.answers["/login"] = httpx.Response(500)
    broken = await site.post("/login", data={"code": "abc"}, headers=ORIGIN)

    assert wrong.status_code == 401
    assert WRONG_CODE in html.unescape(wrong.text)
    assert "set-cookie" not in wrong.headers
    assert broken.status_code == 502
    assert ASSISTANT_UNAVAILABLE in broken.text


async def test_a_huge_body_is_refused(site: httpx.AsyncClient, assistant: Assistant) -> None:
    response = await site.post("/login", data={"code": "x" * FORM_MAX_BYTES}, headers=ORIGIN)

    assert response.status_code == 413
    assert assistant.requests == []


async def test_logout_ends_the_session_and_forgets_the_cookie(
    site: httpx.AsyncClient, assistant: Assistant
) -> None:
    site.cookies.set(SESSION_COOKIE, "session-token")

    response = await site.post("/logout", headers=ORIGIN)

    assert response.status_code == 303
    assert "max-age=0" in response.headers["set-cookie"].lower()
    assert assistant.requests[0].headers["Authorization"] == "Bearer session-token"


@pytest.mark.parametrize("htmx", [True, False])
async def test_a_dead_session_leads_to_the_login(
    site: httpx.AsyncClient, assistant: Assistant, htmx: bool
) -> None:
    assistant.answers["/chat"] = httpx.Response(401, json={"detail": "Log in again."})
    site.cookies.set(SESSION_COOKIE, "old")
    headers = {**ORIGIN, **({"HX-Request": "true"} if htmx else {})}

    response = await site.post("/chat", data={"message": "hi"}, headers=headers)

    if htmx:
        assert (response.status_code, response.headers["HX-Redirect"]) == (204, "/login")
    else:
        assert (response.status_code, response.headers["location"]) == (303, "/login")
    assert "max-age=0" in response.headers["set-cookie"].lower()


async def test_a_text_answer_is_escaped_and_the_conversation_goes_on(
    site: httpx.AsyncClient, assistant: Assistant
) -> None:
    assistant.reply(text="<b>bold</b>")

    first = await ask(site, "<script>x</script>")
    await ask(site, "again", conversation_id="5")

    assert "<script>x" not in first.text
    assert "&lt;b&gt;bold&lt;/b&gt;" in first.text
    assert 'name="conversation_id" value="5"' in first.text
    sent = [json.loads(request.content)["conversation_id"] for request in assistant.requests]
    assert sent == [None, 5]


@pytest.mark.parametrize("value", ["abc", "0", "-1", "99999999999", "²"])
async def test_a_wrong_conversation_id_starts_a_new_one(
    site: httpx.AsyncClient, assistant: Assistant, value: str
) -> None:
    assistant.reply(text="ok")

    await ask(site, conversation_id=value)

    assert json.loads(assistant.requests[0].content)["conversation_id"] is None


@pytest.mark.parametrize("message", ["", "   ", "x" * 501])
async def test_a_bad_message_is_not_sent(
    site: httpx.AsyncClient, assistant: Assistant, message: str
) -> None:
    response = await ask(site, message)

    assert response.status_code == 200
    assert 'class="errors-line"' in response.text
    assert assistant.requests == []


@pytest.mark.parametrize(
    ("answer", "sentence", "kept"),
    [
        (httpx.Response(429, json={"detail": "Too many."}), "Too many.", 'value="5"'),
        (httpx.Response(500), ASSISTANT_UNAVAILABLE, 'value="5"'),
        (httpx.Response(404, json={"detail": "Gone."}), "Gone.", 'value=""'),
    ],
)
async def test_a_failed_turn_is_a_page_with_the_sentence(
    site: httpx.AsyncClient,
    assistant: Assistant,
    answer: httpx.Response,
    sentence: str,
    kept: str,
) -> None:
    assistant.answers["/chat"] = answer

    response = await ask(site, conversation_id="5")

    assert response.status_code == 200
    assert sentence in response.text
    assert f'name="conversation_id" {kept}' in response.text


async def test_guilds_say_the_raid_and_are_cut(
    site: httpx.AsyncClient, assistant: Assistant
) -> None:
    rows = [progress_row(guild_name=f"Guild {number}") for number in range(1, 26)]
    assistant.tool("wow_guilds", {"raid": None}, progress(*rows))

    page = (await ask(site)).text

    assert "Guild raid progress: The Raid" in page
    assert "Guild 20<" in page
    assert "Guild 21<" not in page
    assert "The first 20 of 25 guilds." in page
    assert 'href="/wow/guilds?raid=raid"' in page


async def test_rank_says_the_filters_and_links_to_the_same_query(
    site: httpx.AsyncClient, assistant: Assistant
) -> None:
    data = {
        "season": "Season 1",
        "total": 1,
        "cutoffs": {"eu": 3450},
        "entries": [ranked("Frosty")],
    }
    args = {
        "guilds": ["Фортеця"],
        "guildless": True,
        "class_names": ["Mage"],
        "specs": ["Mage:Frost"],
        "roles": [],
    }
    assistant.tool("wow_rank", args, data)

    page = html.unescape((await ask(site)).text)

    assert "classes: Mage; specs: Frost Mage; guilds: Фортеця, no guild" in page
    assert "Frosty" in page
    assert "top 0.1%: EU 3450." in page
    assert f"class=Mage&spec=Mage%3AFrost&guilds={quote('Фортеця')}%2Cnone" in page


async def test_the_tournament_names_the_format(
    site: httpx.AsyncClient, assistant: Assistant
) -> None:
    data = {
        "season": "Season 1",
        "guild_name": "Фортеця",
        "categories": [{"key": "melee", "entries": [ranked("Blade")]}],
    }
    assistant.tool("wow_tournament", {"tournament_format": "four_roles"}, data)

    page = (await ask(site)).text

    assert "Melee DPS" in page
    assert "Blade" in page
    assert 'href="/wow/tournament?format=four_roles"' in page


@pytest.mark.parametrize(
    ("view", "expected"), [("results", "Season 2"), ("champions", "1st"), ("stats", "Best place")]
)
async def test_uwf_applies_the_view_and_the_filters(
    site: httpx.AsyncClient, assistant: Assistant, view: str, expected: str
) -> None:
    kills = [kill("Alpha", 1, season=1), kill("Beta", 2, season=2)]
    assistant.tool("wow_uwf", {"view": view, "expansion": "midnight", "season": 2}, kills)

    page = (await ask(site)).text

    assert expected in page
    assert "Beta" in page
    assert "Alpha" not in page
    assert f"view={view}&amp;expansion=midnight&amp;season=2" in page


@pytest.mark.parametrize("tool", ["wow_unknown", "wow_rank"])
async def test_an_answer_the_page_cannot_show_is_an_error_not_a_crash(
    site: httpx.AsyncClient, assistant: Assistant, tool: str
) -> None:
    assistant.tool(tool, {}, {"strange": True})

    response = await ask(site)

    assert response.status_code == 200
    assert "cannot show" in response.text


async def test_an_example_link_only_fills_the_field(
    site: httpx.AsyncClient, assistant: Assistant
) -> None:
    site.cookies.set(SESSION_COOKIE, "session-token")

    response = await site.get("/", params={"q": '"><script>'})

    assert 'value="&#34;&gt;&lt;script&gt;"' in response.text
    assert assistant.requests == []


# ---- the site over the real assistant service and database --------------------------------


async def test_login_chat_and_logout_over_the_real_service(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The contract between the site and the service; only the model and the REST API are fake."""
    monkeypatch.setattr(models, "ALLOW_MODEL_REQUESTS", False)

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(parts=[ToolCallPart("wow_guilds", {})])

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        yield session

    code = await auth.create_login_code(session, "friend")
    await session.commit()
    api = httpx.AsyncClient(
        transport=httpx.MockTransport(
            routes({"/raids/progress": progress(progress_row(guild_name="Real"))})
        ),
        base_url="http://api",
    )
    agent = build_agent(FunctionModel(model))
    orchestrator_app.dependency_overrides = {
        get_db: override_get_db,
        get_agent: lambda: agent,
        get_api: lambda: ApiClient(api),
    }
    try:
        service = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=orchestrator_app), base_url="http://assistant"
        )
        async with api, service, site_with(service) as site:
            logged_in = await site.post("/login", data={"code": code}, headers=ORIGIN)
            token = site.cookies[SESSION_COOKIE]
            turn = await site.post("/chat", data={"message": "гільдії"}, headers=ORIGIN)
            await site.post("/logout", headers=ORIGIN)
            site.cookies.set(SESSION_COOKIE, token)
            after = await site.post("/chat", data={"message": "ще"}, headers=ORIGIN)
    finally:
        orchestrator_app.dependency_overrides.clear()

    assert logged_in.status_code == 303
    assert "Real" in turn.text
    assert after.headers["location"] == "/login"


async def test_guild_filters_keep_the_place_in_the_ranking(
    site: httpx.AsyncClient, assistant: Assistant
) -> None:
    rows = [progress_row(guild_name="Grim"), progress_row(guild_name="Dusk")]
    assistant.tool("wow_guilds", {"raid": None, "guilds": ["dusk"]}, progress(*rows))

    page = (await ask(site)).text

    assert "guilds: dusk" in page
    assert "Dusk<" in page and "Grim<" not in page
    assert '<td class="num">2</td>' in page
    assert "1 of 1 matching guilds." in page


async def test_no_guild_with_cutting_edge_is_said(
    site: httpx.AsyncClient, assistant: Assistant
) -> None:
    args = {"raid": None, "cutting_edge": True}
    assistant.tool("wow_guilds", args, progress(progress_row()))

    page = (await ask(site)).text

    assert "with Cutting Edge" in page
    assert "No guild matches." in page


@pytest.mark.parametrize(
    ("filters", "shown"),
    [({}, 20), ({"cutting_edge": True}, 50), ({"max_world_rank": 1000}, 50)],
)
async def test_a_filtered_guild_list_is_longer_than_the_ranking(
    site: httpx.AsyncClient, assistant: Assistant, filters: dict[str, object], shown: int
) -> None:
    rows = [
        progress_row(
            guild_name=f"Guild{number}",
            difficulty="mythic",
            bosses_killed=8,
            bosses_total=8,
            world_rank=number,
        )
        for number in range(1, 56)
    ]
    assistant.tool("wow_guilds", {"raid": None, **filters}, progress(*rows))

    page = (await ask(site)).text

    assert f"Guild{shown}<" in page
    assert f"Guild{shown + 1}<" not in page


@pytest.mark.parametrize(("limit", "shown", "capped"), [(2, 2, False), (100, 50, True)])
async def test_rank_shows_as_many_rows_as_asked_up_to_the_maximum(
    site: httpx.AsyncClient, assistant: Assistant, limit: int, shown: int, capped: bool
) -> None:
    entries = [ranked(f"Player{number}") for number in range(1, 51)]
    data = {"season": "Season 1", "total": 80, "entries": entries}
    assistant.tool("wow_rank", {"limit": limit}, data)

    page = (await ask(site)).text

    assert f"Player{shown}<" in page
    assert f"Player{shown + 1}<" not in page
    assert f"{shown} of 80 characters" in page
    assert ("At most 50 can be shown here." in page) is capped


async def test_one_character_has_no_row_number_and_no_full_page(
    site: httpx.AsyncClient, assistant: Assistant
) -> None:
    data = {"season": "Season 1", "total": 1, "entries": [ranked("Skemy")]}
    assistant.tool("wow_rank", {"character_names": ["Скемі", "Skemy"]}, data)

    page = (await ask(site)).text

    assert "character: Скемі / Skemy" in page
    assert "Skemy<" in page
    assert '<th class="num">#</th>' not in page
    assert "Open the full page" not in page


async def test_the_tournament_is_cut_to_the_asked_number(
    site: httpx.AsyncClient, assistant: Assistant
) -> None:
    category = {"key": "tank", "entries": [ranked("One"), ranked("Two")]}
    data = {"season": "Season 1", "guild_name": "Фортеця", "categories": [category]}
    assistant.tool("wow_tournament", {"limit": 1}, data)

    page = (await ask(site)).text

    assert "One" in page and "Two<" not in page
    assert "top 1" in page


async def test_uwf_of_one_guild_keeps_its_place_among_all(
    site: httpx.AsyncClient, assistant: Assistant
) -> None:
    kills = [kill("Alpha", 1), kill("Beta", 2)]
    assistant.tool("wow_uwf", {"view": "stats", "guild": "beta"}, kills)

    page = (await ask(site)).text

    assert "Beta" in page and "Alpha" not in page
    assert '<td class="num">2</td>' in page


async def test_how_to_use_lists_the_limits(site: httpx.AsyncClient) -> None:
    site.cookies.set(SESSION_COOKIE, "session-token")

    page = (await site.get("/")).text

    assert "How to use" in page
    assert "5 messages a minute and 15 in 24 hours" in " ".join(page.split())


async def test_cutoffs_are_a_sentence(site: httpx.AsyncClient, assistant: Assistant) -> None:
    data = {"season": "Season 1", "total": 0, "cutoffs": {"eu": 3450}, "entries": []}
    assistant.tool("wow_cutoffs", {}, data)

    page = (await ask(site)).text

    assert "Top 0.1%: EU 3450." in page
    assert "Season 1" in page


async def test_the_best_of_every_class_has_no_full_page(
    site: httpx.AsyncClient, assistant: Assistant
) -> None:
    data = {"season": "Season 1", "total": 1, "entries": [ranked("Frosty")]}
    assistant.tool("wow_rank", {"best_per_class": True}, data)

    page = (await ask(site)).text

    assert "the best of every class" in page
    assert "Open the full page" not in page


@pytest.mark.parametrize(("asked", "similar"), [("Скемі", False), ("Скема", True)])
async def test_a_similar_name_is_said_to_be_one(
    site: httpx.AsyncClient, assistant: Assistant, asked: str, similar: bool
) -> None:
    data = {"season": "Season 1", "total": 1, "entries": [ranked("Skemy")]}
    assistant.tool("wow_rank", {"character_names": [asked]}, data)

    page = (await ask(site)).text

    assert ("Similar name, not exact" in page) is similar


async def test_a_role_the_class_does_not_have_is_said(
    site: httpx.AsyncClient, assistant: Assistant
) -> None:
    data = {"season": "Season 1", "total": 0, "entries": []}
    assistant.tool("wow_rank", {"class_names": ["Mage"], "roles": ["tank"]}, data)

    assert "No spec of these classes has this role." in (await ask(site)).text


async def test_a_realm_is_said_and_has_no_full_page(
    site: httpx.AsyncClient, assistant: Assistant
) -> None:
    data = {"season": "Season 1", "total": 1, "entries": [ranked("Frosty")]}
    assistant.tool("wow_rank", {"realms": ["tarren-mill"]}, data)

    page = (await ask(site)).text

    assert "realms: Tarren Mill" in page
    assert "Open the full page" not in page
