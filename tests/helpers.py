from __future__ import annotations

import asyncio

from bs4 import BeautifulSoup

from ram_scraper.models import Product
from ram_scraper.settings import HttpSettings

FAST = HttpSettings(
    proxy=None, delay=(0.0, 0.0), max_retries=3, backoff_base=0.0, concurrency=2, retry_pass_pause=0.0
)


async def no_sleep(_seconds: float) -> None:
    await asyncio.sleep(0)


class FakeResponse:
    def __init__(self, status_code: int = 200, text: str = "", headers: dict | None = None):
        self.status_code = status_code
        self.text = text
        self.headers = headers or {}
        self.encoding = None


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[str] = []
        self.active = 0
        self.max_active = 0

    async def get(self, url):
        self.calls.append(url)
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            await asyncio.sleep(0.01)
            item = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
            if isinstance(item, BaseException):
                raise item
            return item
        finally:
            self.active -= 1

    async def close(self):
        pass


class FakeHttpClient:
    def __init__(self, pages: dict[str, str]):
        self.pages = pages
        self.requested: list[str] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def get_soup(self, url):
        self.requested.append(url)
        html = self.pages.get(url)
        return BeautifulSoup(html, "lxml") if html is not None else None


def product(shop="test", url="https://x/1", name="RAM", price_raw="€ 10,00", **kw) -> Product:
    return Product(shop=shop, name=name, url=url, price_raw=price_raw, **kw)
