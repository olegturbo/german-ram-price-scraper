import tempfile
import unittest
from pathlib import Path

from ram_scraper.scrapers import AlternateScraper, CasekingScraper
from ram_scraper.settings import Category
from tests import fixtures as fx
from tests.helpers import FAST, FakeHttpClient


def with_pages(scraper, pages):
    client = FakeHttpClient(pages)
    scraper.make_client = lambda: client
    scraper.progress_dir = Path(tempfile.mkdtemp())  # niciodată în data/ real
    return client


class AlternateFlowTest(unittest.IsolatedAsyncioTestCase):
    async def test_all_pages_and_products(self):
        s = AlternateScraper(FAST)
        p1, p2 = s.page_url(Category.DDR5, 1), s.page_url(Category.DDR5, 2)
        a, b, c = "https://www.alternate.de/p/a", "https://www.alternate.de/p/b", "https://www.alternate.de/p/c"
        client = with_pages(s, {
            p1: fx.alternate_listing([a, b], pages=(1, 2)),
            p2: fx.alternate_listing([b, c], pages=(1, 2)),
            a: fx.alternate_product(name="A"),
            b: fx.alternate_product(name="B"),
            c: fx.alternate_product(name="C"),
        })
        products = await s.scrape(Category.DDR5)
        self.assertEqual([p.name for p in products], ["A", "B", "C"])
        self.assertEqual(client.requested.count(b), 1, "link duplicat descărcat o singură dată")

    async def test_failed_or_broken_products_are_skipped(self):
        s = AlternateScraper(FAST)
        p1 = s.page_url(Category.DDR4, 1)
        ok, broken, missing = "https://www.alternate.de/ok", "https://www.alternate.de/broken", "https://www.alternate.de/404"
        with_pages(s, {
            p1: fx.alternate_listing([ok, broken, missing], pages=(1,)),
            ok: fx.alternate_product(name="OK"),
            broken: "<html>schimbat</html>",
        })
        products = await s.scrape(Category.DDR4)
        self.assertEqual([p.name for p in products], ["OK"])

    async def test_first_page_down(self):
        s = AlternateScraper(FAST)
        with_pages(s, {})
        self.assertEqual(await s.scrape(Category.DDR5), [])

    async def test_broken_listing_page_does_not_stop_run(self):
        s = AlternateScraper(FAST)
        p1, p2 = s.page_url(Category.DDR5, 1), s.page_url(Category.DDR5, 2)
        a = "https://www.alternate.de/p/a"
        with_pages(s, {p1: fx.alternate_listing([a], pages=(1, 2)), p2: "<html></html>", a: fx.alternate_product()})
        self.assertEqual(len(await s.scrape(Category.DDR5)), 1)


class CasekingFlowTest(unittest.IsolatedAsyncioTestCase):
    async def test_three_pages(self):
        s = CasekingScraper(FAST)
        pages = {}
        for n in (1, 2, 3):
            pages[s.page_url(Category.DDR5, n)] = fx.caseking_listing([f"/en/p{n}.html"], last=3)
            pages[f"https://www.caseking.de/en/p{n}.html"] = fx.caseking_product()
        with_pages(s, pages)
        products = await s.scrape(Category.DDR5)
        self.assertEqual(len(products), 3)
        self.assertTrue(all(p.shop == "caseking" for p in products))


if __name__ == "__main__":
    unittest.main()
