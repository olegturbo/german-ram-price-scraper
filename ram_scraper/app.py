from __future__ import annotations

import asyncio
import logging
from contextlib import AsyncExitStack

from .models import Product
from .scrapers import BaseScraper
from .settings import Category
from .storage import Storage

log = logging.getLogger("app")


class ScraperApp:
    def __init__(self, scrapers: list[BaseScraper], storages: list[Storage]) -> None:
        self.scrapers = scrapers
        self.storages = storages

    async def run(self, category: Category) -> dict[str, int]:
        active = [s for s in self.scrapers if s.supports(category)]
        for s in self.scrapers:
            if s not in active:
                log.info("%s nu are %s, îl sar", s.name, category.short)

        async with AsyncExitStack() as stack:
            storages = []
            for st in self.storages:
                try:
                    storages.append(await stack.enter_async_context(st))
                except Exception as exc:
                    log.warning("Destinația %s nu e disponibilă, o sar: %s", type(st).__name__, exc)
            if not storages:
                raise RuntimeError("Nicio destinație de salvare disponibilă")
            results = await asyncio.gather(
                *(self._run_one(s, category, storages) for s in active),
                return_exceptions=True,
            )

        summary: dict[str, int] = {}
        for scraper, result in zip(active, results):
            if isinstance(result, BaseException):
                log.error("%s a eșuat: %s", scraper.name, result)
                summary[scraper.name] = 0
            else:
                summary[scraper.name] = result
        return summary

    async def _run_one(self, scraper: BaseScraper, category: Category, storages: list[Storage]) -> int:
        products: list[Product] = await scraper.scrape(category)
        if not products:
            log.warning("%s: niciun produs", scraper.name)
            return 0

        saved = await asyncio.gather(
            *(st.save(scraper.name, products) for st in storages), return_exceptions=True
        )
        failed = [e for e in saved if isinstance(e, BaseException)]
        for err in failed:
            log.error("%s: eroare la salvare: %r", scraper.name, err)
        if not failed:
            await scraper.after_save()

        log.info("%s terminat: %s produse", scraper.name, len(products))
        return len(products)
