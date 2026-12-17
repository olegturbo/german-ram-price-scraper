import asyncio
import time
import unittest

from ram_scraper.app import ScraperApp
from ram_scraper.scrapers.base import BaseScraper
from ram_scraper.settings import Category
from ram_scraper.storage import Storage
from tests.helpers import product


class FakeScraper(BaseScraper):
    def __init__(self, name, result=None, error=None, supported=frozenset(Category), delay=0.2):
        self.name = name
        self.supported = supported
        super().__init__()
        self.result, self.error, self.delay = result or [], error, delay
        self.saved_hook = False

    async def scrape(self, category):
        await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return self.result

    async def after_save(self):
        self.saved_hook = True


class MemoryStorage(Storage):
    def __init__(self, fail_enter=False, fail_save=False):
        self.data, self.fail_enter, self.fail_save = {}, fail_enter, fail_save
        self.entered = self.exited = False

    async def __aenter__(self):
        if self.fail_enter:
            raise ConnectionError("db down")
        self.entered = True
        return self

    async def __aexit__(self, *exc):
        self.exited = True

    async def save(self, shop, products):
        if self.fail_save:
            raise RuntimeError("disk full")
        self.data[shop] = products


class ScraperAppTest(unittest.IsolatedAsyncioTestCase):
    async def test_parallel_isolated_and_saved(self):
        ok = FakeScraper("ok", [product()])
        boom = FakeScraper("boom", error=RuntimeError("site down"))
        no_ddr3 = FakeScraper("noddr3", [product()], supported=frozenset({Category.DDR5}))
        empty = FakeScraper("empty", [])
        store = MemoryStorage()

        t = time.perf_counter()
        summary = await ScraperApp([ok, boom, no_ddr3, empty], [store]).run(Category.DDR3)
        elapsed = time.perf_counter() - t

        self.assertEqual(summary, {"ok": 1, "boom": 0, "empty": 0})
        self.assertLess(elapsed, 0.5, "magazinele rulează în paralel, nu pe rând")
        self.assertEqual(list(store.data), ["ok"])
        self.assertTrue(ok.saved_hook)
        self.assertFalse(empty.saved_hook)
        self.assertTrue(store.exited)

    async def test_unavailable_storage_is_skipped(self):
        good, bad = MemoryStorage(), MemoryStorage(fail_enter=True)
        s = FakeScraper("ok", [product()])
        self.assertEqual(await ScraperApp([s], [good, bad]).run(Category.DDR5), {"ok": 1})
        self.assertIn("ok", good.data)

    async def test_no_storage_available(self):
        with self.assertRaises(RuntimeError):
            await ScraperApp([FakeScraper("ok")], [MemoryStorage(fail_enter=True)]).run(Category.DDR5)

    async def test_failed_save_keeps_checkpoint(self):
        s = FakeScraper("ok", [product()])
        await ScraperApp([s], [MemoryStorage(fail_save=True)]).run(Category.DDR5)
        self.assertFalse(s.saved_hook, "after_save (ștergerea progresului) doar dacă salvarea a reușit")


if __name__ == "__main__":
    unittest.main()
