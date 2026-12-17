import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path

from bs4 import BeautifulSoup

from ram_scraper.scrapers.mindfactory import BlockedError, MindfactoryScraper, SecurityCheckError, is_connection_error
from ram_scraper.settings import Category
from tests import fixtures as fx
from tests.helpers import FAST, product


class FakeBrowserSession:
    def __init__(self, pages, errors=None):
        self.pages = pages
        self.errors = dict(errors or {})
        self.visited: list[str] = []
        self.restarts = 0
        self.opened = None

    async def open(self, url):
        self.opened = url

    async def restart(self, url):
        self.restarts += 1

    async def soup(self, url):
        self.visited.append(url)
        if self.errors.get(url):
            raise self.errors[url].pop(0)
        if url not in self.pages:
            raise RuntimeError("element lipsă (eroare non-rețea)")
        return BeautifulSoup(self.pages[url], "lxml")


class MindfactoryFlowTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.s = MindfactoryScraper(FAST, max_retries=3, delay=(0, 0), progress_path=self.tmp / "p.jsonl")
        self.base = self.s.page_url(Category.DDR4, 1)

    def use(self, session):
        @asynccontextmanager
        async def browser():
            yield session

        self.s.browser = browser
        return session

    def shop_pages(self, links_per_page):
        pages = {}
        for i, links in enumerate(links_per_page, 1):
            pages[self.s.page_url(Category.DDR4, i)] = fx.mindfactory_listing(links)
            for link in links:
                pages[link] = fx.mindfactory_product(name=f"P-{link[-1]}")
        return pages

    async def test_full_run(self):
        pages = self.shop_pages([["https://mf/1", "https://mf/2"], ["https://mf/3"]])
        pages[self.s.page_url(Category.DDR4, 3)] = fx.mindfactory_listing(["https://mf/3"])
        session = self.use(FakeBrowserSession(pages))

        products = await self.s.scrape(Category.DDR4)

        self.assertEqual(session.opened, self.base)
        self.assertEqual([p.name for p in products], ["P-1", "P-2", "P-3"])
        self.assertEqual(len(self.s.progress.load()), 3, "fiecare produs e salvat în checkpoint")

        await self.s.after_save()
        self.assertFalse((self.tmp / "p.jsonl").exists())

    async def test_empty_first_page_is_an_error_not_the_end(self):
        pages = {self.base: "<html>blocat</html>"}
        self.use(FakeBrowserSession(pages))
        with self.assertRaises(BlockedError):
            await self.s.scrape(Category.DDR4)

    async def test_unreachable_first_page_is_an_error(self):
        self.use(FakeBrowserSession({}, errors={self.base: [TimeoutError("timeout")] * 10}))
        with self.assertRaises(BlockedError):
            await self.s.scrape(Category.DDR4)

    async def test_blocked_is_not_retried(self):
        session = FakeBrowserSession({}, errors={"u": [BlockedError("403"), SecurityCheckError("check")]})
        with self.assertRaises(BlockedError):
            await self.s._with_retry(session, "u")
        with self.assertRaises(SecurityCheckError):
            await self.s._with_retry(session, "u")
        self.assertEqual(session.restarts, 0)

    async def test_blocked_keeps_already_scraped_products(self):
        pages = self.shop_pages([["https://mf/1", "https://mf/2"]])
        pages[self.s.page_url(Category.DDR4, 2)] = ""
        self.use(FakeBrowserSession(pages, errors={"https://mf/2": [BlockedError("403")]}))
        with self.assertRaises(BlockedError):
            await self.s.scrape(Category.DDR4)
        self.assertEqual([p.url for p in self.s.progress.load()], ["https://mf/1"])

    async def test_empty_page_stops(self):
        pages = self.shop_pages([["https://mf/1"]])
        pages[self.s.page_url(Category.DDR4, 2)] = "<html></html>"
        self.use(FakeBrowserSession(pages))
        self.assertEqual(len(await self.s.scrape(Category.DDR4)), 1)

    async def test_resume_keeps_old_products_and_skips_them(self):
        await self.s.progress.add(product(shop="mindfactory", url="https://mf/1", name="vechi"))
        pages = self.shop_pages([["https://mf/1", "https://mf/2"]])
        pages[self.s.page_url(Category.DDR4, 2)] = ""
        session = self.use(FakeBrowserSession(pages))

        products = await self.s.scrape(Category.DDR4)

        self.assertEqual([p.name for p in products], ["vechi", "P-2"])
        self.assertNotIn("https://mf/1", session.visited)

    async def test_connection_error_restarts_browser(self):
        pages = self.shop_pages([["https://mf/1"]])
        pages[self.s.page_url(Category.DDR4, 2)] = ""
        session = self.use(FakeBrowserSession(pages, errors={
            "https://mf/1": [RuntimeError("net::ERR_CONNECTION_RESET"), RuntimeError("net::ERR_TIMED_OUT")],
        }))
        products = await self.s.scrape(Category.DDR4)
        self.assertEqual(len(products), 1)
        self.assertEqual(session.restarts, 2)

    async def test_gives_up_after_max_retries(self):
        session = FakeBrowserSession({}, errors={"u": [TimeoutError("timeout")] * 10})
        self.assertIsNone(await self.s._with_retry(session, "u"))
        self.assertEqual(session.restarts, 2)
        self.assertEqual(len(session.visited), 3)

    async def test_non_network_error_is_not_retried(self):
        session = FakeBrowserSession({})
        self.assertIsNone(await self.s._with_retry(session, "u"))
        self.assertEqual(session.restarts, 0)

    async def test_unparsable_product_is_skipped(self):
        pages = {self.base: fx.mindfactory_listing(["https://mf/1"]), "https://mf/1": "<p>gol</p>",
                 self.s.page_url(Category.DDR4, 2): ""}
        self.use(FakeBrowserSession(pages))
        self.assertEqual(await self.s.scrape(Category.DDR4), [])


class ConnectionErrorTest(unittest.TestCase):
    def test_detection(self):
        self.assertTrue(is_connection_error(RuntimeError("net::ERR_PROXY_CONNECTION_FAILED")))
        self.assertTrue(is_connection_error(RuntimeError("Timeout 60000ms exceeded")))
        self.assertFalse(is_connection_error(RuntimeError("selector not found")))
        self.assertFalse(is_connection_error(BlockedError("proxy blocked, timeout")))


if __name__ == "__main__":
    unittest.main()
