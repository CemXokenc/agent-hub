"""FastAPI dependencies for external services."""

from typing import Annotated

import httpx
from fastapi import Depends, Request


def get_raider_io_client(request: Request) -> httpx.AsyncClient:
    """The one client of the application (created in main.py), so all requests share a budget."""
    client: httpx.AsyncClient = request.app.state.raider_io
    return client


RaiderIoClient = Annotated[httpx.AsyncClient, Depends(get_raider_io_client)]
