from __future__ import annotations

"""Answer the scrapers' HTTP requests from a dict, so tests never reach a real shop."""

import asyncio
from contextlib import contextmanager
from typing import Any, Iterator, Union
from unittest.mock import patch

import httpx

from app.scrapers.preview import scrape_html_document, scrape_url

Page = Union[str, int, dict, list, httpx.Response]


def _response(page: Page) -> httpx.Response:
    if isinstance(page, httpx.Response):
        return page
    if isinstance(page, int):
        return httpx.Response(page)
    if isinstance(page, str):
        return httpx.Response(200, html=page)
    return httpx.Response(200, json=page)


@contextmanager
def fake_web(pages: dict[str, Page]) -> Iterator[list[str]]:
    """`pages` maps a full address to its body, JSON or status. Anything else is a 404.

    Yields the list of addresses requested so far.
    """
    asked: list[str] = []
    real_client = httpx.AsyncClient

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return _response(pages.get(str(request.url), 404))

    def client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        return real_client(*args, **{**kwargs, "transport": httpx.MockTransport(answer), "event_hooks": {}})

    async def curl(url: str) -> httpx.Response:
        async with client(follow_redirects=True) as web:
            return await web.get(url)

    with patch("httpx.AsyncClient", client), patch("app.scrapers.page.fetch_with_curl", curl):
        yield asked


def scrape(url: str, pages: dict[str, Page]) -> dict[str, Any]:
    with fake_web(pages):
        return asyncio.run(scrape_url(url))


def paste(html: str, pages: dict[str, Page] | None = None) -> dict[str, Any]:
    """Staff paste the page source and leave the link empty."""
    with fake_web(pages or {}):
        return asyncio.run(scrape_html_document(html))
