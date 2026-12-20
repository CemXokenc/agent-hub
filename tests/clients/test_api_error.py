"""ApiError carries what the API said, so that a client can show it."""

from typing import Any

import httpx
import pytest

from app.clients.api import ApiClient, ApiError


def client_answering(response: httpx.Response) -> ApiClient:
    transport = httpx.MockTransport(lambda request: response)
    return ApiClient(httpx.AsyncClient(transport=transport, base_url="http://api"))


@pytest.mark.parametrize(
    ("response", "status", "detail"),
    [
        (httpx.Response(404, json={"detail": "guild not found"}), 404, "guild not found"),
        (httpx.Response(422, json={"detail": [{"loc": ["query", "limit"]}]}), 422, None),
        (httpx.Response(502, text="<html>Bad gateway</html>"), 502, None),
        (httpx.Response(500, json=["not", "an", "object"]), 500, None),
    ],
)
async def test_an_error_status_is_kept_with_the_sentence_of_the_api(
    response: httpx.Response, status: int, detail: Any
) -> None:
    with pytest.raises(ApiError) as caught:
        await client_answering(response).raids()

    assert caught.value.status_code == status
    assert caught.value.detail == detail


async def test_an_unreachable_api_has_no_status() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    api = ApiClient(
        httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://api")
    )

    with pytest.raises(ApiError) as caught:
        await api.raids()

    assert caught.value.status_code is None
    assert caught.value.detail is None
