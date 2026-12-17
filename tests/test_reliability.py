"""Teste pentru problemele găsite pe site-urile reale (decembrie 2026)."""

import os
import tempfile
import time
import unittest
from decimal import Decimal
from pathlib import Path

from bs4 import BeautifulSoup
from curl_cffi.curl import CurlError

from ram_scraper.http_client import AsyncHttpClient, looks_like_challenge
from ram_scraper.models import Product, parse_decimal, parse_price
from ram_scraper.progress import ProgressStore
from ram_scraper.scrapers import AlternateScraper, CasekingScraper, MindfactoryScraper
from ram_scraper.scrapers.base import offer_info
from ram_scraper.scrapers.mindfactory import BrowserSession, is_connection_error
from ram_scraper.settings import Category
from tests import fixtures as fx
from tests.helpers import FAST, FakeResponse, FakeSession, no_sleep, product


def soup(html):
    return BeautifulSoup(html, "lxml")


class PriceParsingTest(unittest.TestCase):
    def test_first_number_only(self):
        self.assertEqual(parse_price("nur 29,01* inkl. 19% MwSt."), Decimal("29.01"))
        self.assertEqual(parse_price("1 299,00 €"), Decimal("1299.00"))
        self.assertEqual(parse_price("1,299.90"), Decimal("1299.90"))
        self.assertEqual(parse_price("19.288,13 €"), Decimal("19288.13"))

    def test_structured_decimal(self):
        self.assertEqual(parse_decimal("1179.90"), Decimal("1179.90"))
        self.assertEqual(parse_decimal(521.0), Decimal("521.00"))
        self.assertEqual(parse_decimal("1456.0"), Decimal("1456.00"))
        for bad in (None, "", "abc", "-5", True, "NaN"):
            with self.subTest(bad=bad):
                self.assertIsNone(parse_decimal(bad))

    def test_from_dict_ignores_unknown_fields(self):
        data = product().to_dict() | {"camp_nou": 1}
        self.assertEqual(Product.from_dict(data).name, "RAM")


class JsonLdTest(unittest.TestCase):
    def test_list_graph_and_single(self):
        for wrap in (list, None, lambda items: {"@graph": items}):
            with self.subTest(wrap=wrap):
                info = offer_info(soup(fx.ld_json(wrap=wrap)))
                self.assertEqual(info.price, Decimal("1179.90"))
                self.assertEqual(info.gtin, "4711658482259")
                self.assertEqual(info.availability, "InStock")

    def test_broken_or_missing(self):
        self.assertIsNone(offer_info(soup('<script type="application/ld+json">{nu e json</script>')).price)
        self.assertIsNone(offer_info(soup("<p></p>")).price)
        html = fx.ld_json(price=None).replace('"price": null', '"lowPrice": "99.00"')
        self.assertEqual(offer_info(soup(html)).price, Decimal("99.00"))


class CasekingDiscountTest(unittest.TestCase):
    def setUp(self):
        self.s = CasekingScraper(FAST)

    def test_sale_price_not_crossed_out_price(self):
        for with_ld in (True, False):
            with self.subTest(with_ld=with_ld):
                p = self.s.parse_product(soup(fx.caseking_discounted(with_ld)), "u")
                self.assertEqual(p.price, Decimal("1179.90"))
                self.assertEqual(p.price_raw, "1.179,90 €")

    def test_ld_data_and_duplicate_keys(self):
        p = self.s.parse_product(soup(fx.caseking_discounted()), "u")
        self.assertEqual((p.ean, p.availability), ("4711658482259", "InStock"))
        self.assertEqual(p.specs["Height"], "43 mm")
        self.assertEqual(p.specs["Memory - Height"], "44 mm")

    def test_expected_total(self):
        html = '<div class="js-search-result-text text-truncate">1.245 Results</div>'
        self.assertEqual(self.s.expected_total(soup(html)), 1245)
        self.assertIsNone(self.s.expected_total(soup("<p></p>")))


class AlternateGroupedSpecsTest(unittest.TestCase):
    def test_sub_rows_are_kept(self):
        p = AlternateScraper(FAST).parse_product(soup(fx.alternate_product_grouped()), "u")
        self.assertEqual(p.price, Decimal("1456.00"))
        self.assertEqual(p.ean, "0740617342819")
        self.assertEqual(p.specs, {
            "Anzahl": "2 Stück",
            "Beleuchtung - Farbe": "RGB",
            "Speicherchips - Anzahl": "32 (16 pro Modul)",
            "Timings - CAS Latency (CL)": "30",
            "Timings - RAS-to-CAS-Delay (tRCD)": "36",
            "Timings - RAS-Precharge-Time (tRP)": "36",
        })

    def test_expected_total(self):
        html = "<div>1-24 von 1.913 Ergebnisse</div>"
        self.assertEqual(AlternateScraper(FAST).expected_total(soup(html)), 1913)


class FlakyHttpClient:
    """Fiecare URL din `fail` eșuează de atâtea ori înainte să răspundă."""

    def __init__(self, pages, fail=None):
        self.pages, self.fail = pages, dict(fail or {})
        self.requested: list[str] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def get_soup(self, url):
        self.requested.append(url)
        if self.fail.get(url, 0) > 0:
            self.fail[url] -= 1
            return None
        html = self.pages.get(url)
        return BeautifulSoup(html, "lxml") if html is not None else None


class ListingReliabilityTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.s = AlternateScraper(FAST, progress_dir=self.tmp)
        self.p1, self.p2 = self.s.page_url(Category.DDR5, 1), self.s.page_url(Category.DDR5, 2)
        self.a, self.b = "https://www.alternate.de/p/a", "https://www.alternate.de/p/b"
        self.pages = {
            self.p1: fx.alternate_listing([self.a], pages=(1, 2)),
            self.p2: fx.alternate_listing([self.b], pages=(1, 2)),
            self.a: fx.alternate_product(name="A"),
            self.b: fx.alternate_product(name="B"),
        }

    def use(self, client):
        self.s.make_client = lambda: client
        return client

    async def test_second_pass_recovers_pages_and_products(self):
        self.use(FlakyHttpClient(self.pages, fail={self.p2: 1, self.a: 1, self.p1: 1}))
        products = await self.s.scrape(Category.DDR5)
        self.assertEqual([p.name for p in products], ["A", "B"])
        self.assertTrue(all(p.category == "DDR5" for p in products))

    async def test_unexpected_exception_skips_only_that_product(self):
        original = self.s.parse_product

        def parse(soup_, url):
            if url == self.a:
                raise KeyError("structură neașteptată")
            return original(soup_, url)

        self.s.parse_product = parse
        self.use(FlakyHttpClient(self.pages))
        self.assertEqual([p.name for p in await self.s.scrape(Category.DDR5)], ["B"])

    async def test_resume_from_checkpoint_per_category(self):
        self.s.open_progress(Category.DDR5)
        await self.s.progress.add(product(shop="alternate", url=self.a, name="din checkpoint"))
        client = self.use(FlakyHttpClient(self.pages))

        products = await self.s.scrape(Category.DDR5)

        self.assertEqual([p.name for p in products], ["din checkpoint", "B"])
        self.assertNotIn(self.a, client.requested)
        self.assertTrue((self.tmp / "alternate.DDR5.progress.jsonl").exists())
        await self.s.after_save()
        self.assertFalse((self.tmp / "alternate.DDR5.progress.jsonl").exists())

    async def test_other_category_does_not_reuse_checkpoint(self):
        self.s.open_progress(Category.DDR4)
        await self.s.progress.add(product(shop="alternate", url=self.a, name="DDR4 vechi"))
        self.use(FlakyHttpClient(self.pages))
        self.assertEqual([p.name for p in await self.s.scrape(Category.DDR5)], ["A", "B"])

    async def test_fresh_ignores_checkpoint(self):
        self.s.open_progress(Category.DDR5)
        await self.s.progress.add(product(shop="alternate", url=self.a, name="vechi"))
        self.s.fresh = True
        self.use(FlakyHttpClient(self.pages))
        self.assertEqual([p.name for p in await self.s.scrape(Category.DDR5)], ["A", "B"])


class ProgressAgeTest(unittest.IsolatedAsyncioTestCase):
    async def test_stale_checkpoint_is_dropped_and_duplicates_merged(self):
        path = Path(tempfile.mkdtemp()) / "p.jsonl"
        store = ProgressStore(path)
        await store.add(product(url="u1", name="v1"))
        await store.add(product(url="u1", name="v2"))
        self.assertEqual([p.name for p in store.load(max_age=60)], ["v2"])
        old = time.time() - 3600
        os.utime(path, (old, old))
        self.assertEqual(store.load(max_age=60), [])
        self.assertFalse(path.exists())


class HttpClientReliabilityTest(unittest.IsolatedAsyncioTestCase):
    def make(self, responses):
        session = FakeSession(responses)
        client = AsyncHttpClient(FAST, "t", session=session)
        client.sleep = no_sleep
        return client, session

    async def test_raw_curl_error_is_retried(self):
        client, session = self.make([CurlError("curl: (28) timeout"), FakeResponse(200, "ok")])
        async with client:
            self.assertEqual(await client.get_text("u"), "ok")
        self.assertEqual(len(session.calls), 2)

    async def test_challenge_page_is_not_returned_as_content(self):
        challenge = '<form id="captcha_form"><div class="cf-turnstile"></div></form>'
        client, session = self.make([FakeResponse(200, challenge), FakeResponse(200, "<p>real</p>")])
        async with client:
            self.assertEqual(await client.get_text("u"), "<p>real</p>")
        client, _ = self.make([FakeResponse(200, challenge)])
        async with client:
            self.assertIsNone(await client.get_text("u"))

    def test_challenge_detection_has_no_false_positive_on_big_pages(self):
        normal = "<html>" + "x" * 200_000 + "/cdn-cgi/challenge-platform/ cf-turnstile</html>"
        self.assertFalse(looks_like_challenge(normal))
        self.assertFalse(looks_like_challenge("<script src='/cdn-cgi/challenge-platform/x.js'></script>"))
        self.assertTrue(looks_like_challenge("<title>Just a moment...</title>"))


class MindfactoryReliabilityTest(unittest.IsolatedAsyncioTestCase):
    def test_exception_without_message(self):
        self.assertTrue(is_connection_error(TimeoutError()))

    async def test_retry_with_empty_message_does_not_crash(self):
        s = MindfactoryScraper(FAST, max_retries=2, progress_path=Path(tempfile.mkdtemp()) / "p.jsonl")

        class Session:
            restarts = 0

            async def soup(self, url):
                raise TimeoutError()

            async def restart(self, url):
                Session.restarts += 1

        self.assertIsNone(await s._with_retry(Session(), "u"))
        self.assertEqual(Session.restarts, 1)

    async def test_target_page_is_reopened_after_human_check(self):
        visits = []

        class Locator:
            def __init__(self, page):
                self.page, self.first = page, self

            async def is_visible(self):
                return self.page.check_pending

        class Page:
            check_pending = True

            async def goto(self, url, **kw):
                visits.append(url)
                return type("R", (), {"status": 200})()

            async def wait_for_timeout(self, ms):
                pass

            def locator(self, selector):
                return Locator(self)

            async def wait_for_selector(self, selector, **kw):
                self.check_pending = False  # utilizatorul a rezolvat verificarea -> pagina principală

            async def wait_for_load_state(self, state):
                pass

        session = BrowserSession(playwright=None, proxy=None, headless=False)
        session.page = Page()
        await session._goto("https://www.mindfactory.de/lista")
        self.assertEqual(visits, ["https://www.mindfactory.de/lista"] * 2)



class SmallFixesTest(unittest.TestCase):
    def test_retry_after_is_capped(self):
        self.assertEqual(AsyncHttpClient.retry_after(FakeResponse(429, headers={"retry-after": "3600"})), 300.0)

    def test_name_whitespace_is_normalized(self):
        html = '<strong class="product-name">Patriot DIMM 8 GB DDR3-1600 <span> </span>, Arbeitsspeicher</strong>'
        p = AlternateScraper(FAST).parse_product(soup(html), "u")
        self.assertEqual(p.name, "Patriot DIMM 8 GB DDR3-1600, Arbeitsspeicher")



class AdaptiveThrottleTest(unittest.IsolatedAsyncioTestCase):
    async def test_429_slows_down_and_success_recovers(self):
        client = AsyncHttpClient(FAST, "t", session=FakeSession([FakeResponse(429), FakeResponse(200, "ok")]))
        client.sleep = no_sleep
        async with client:
            await client.get_text("u")
        self.assertAlmostEqual(client.slowdown, 2 * 0.99)
        for _ in range(10):
            client._adapt(429)
        self.assertEqual(client.slowdown, 8.0)
        for _ in range(1000):
            client._adapt(200)
        self.assertEqual(client.slowdown, 1.0)



class RateLimitEscalationTest(unittest.IsolatedAsyncioTestCase):
    async def test_cooldown_doubles_while_429_continues(self):
        responses = [FakeResponse(429)] * 3 + [FakeResponse(200, "ok")]
        client = AsyncHttpClient(
            FAST.__class__(**{**FAST.__dict__, "max_retries": 5}), "t", session=FakeSession(responses)
        )
        waits = []

        async def record(seconds):
            waits.append(seconds)

        client.sleep = record
        async with client:
            self.assertEqual(await client.get_text("u"), "ok")
        cooldowns = [w for w in waits if w > 0]
        self.assertEqual(len(cooldowns), 3)
        self.assertEqual(client._strikes, 0, "un răspuns bun resetează escaladarea")

    async def test_escalation_values(self):
        client = AsyncHttpClient(FAST, "t", session=FakeSession([FakeResponse(200)]))
        waits = []
        for _ in range(6):
            client._cooldown_until = 0  # pauza anterioară s-a terminat
            waits.append(client._rate_limited(FakeResponse(429)))
        self.assertEqual(waits, [20, 40, 80, 160, 300, 300])
        strikes = client._strikes
        client._rate_limited(FakeResponse(429))  # 429 al unei cereri în zbor, în timpul pauzei
        self.assertEqual(client._strikes, strikes)

    def test_shop_rate_cap(self):
        settings = AlternateScraper(FAST.__class__(**{**FAST.__dict__, "concurrency": 5, "delay": (1.0, 2.0)}))
        polite = settings.polite_settings()
        self.assertEqual((polite.concurrency, polite.delay), (1, (6.0, 12.0)))
        caseking = CasekingScraper(FAST.__class__(**{**FAST.__dict__, "concurrency": 5, "delay": (0.0, 9.0)}))
        self.assertEqual((caseking.polite_settings().concurrency, caseking.polite_settings().delay), (2, (3.0, 9.0)))



class CircuitBreakerTest(unittest.IsolatedAsyncioTestCase):
    async def test_client_gives_up_after_long_block(self):
        settings = FAST.__class__(**{**FAST.__dict__, "max_blocked_time": 0.0, "max_retries": 5})
        session = FakeSession([FakeResponse(429)])
        client = AsyncHttpClient(settings, "t", session=session)
        client.sleep = no_sleep
        async with client:
            self.assertIsNone(await client.get_text("a"))
            calls = len(session.calls)
            self.assertIsNone(await client.get_text("b"))
        self.assertTrue(client.gave_up)
        self.assertEqual(len(session.calls), calls, "după oprire nu mai pleacă nicio cerere")

    async def test_scraper_raises_and_keeps_checkpoint(self):
        from ram_scraper.scrapers.base import ShopBlockedError

        tmp = Path(tempfile.mkdtemp())
        s = AlternateScraper(FAST, progress_dir=tmp)
        p1 = s.page_url(Category.DDR5, 1)
        a, b = "https://www.alternate.de/p/a", "https://www.alternate.de/p/b"
        client = FlakyHttpClient({p1: fx.alternate_listing([a, b], pages=(1,)), a: fx.alternate_product(name="A")})
        client.gave_up = False
        original = client.get_soup

        async def get_soup(url):
            if url == b:
                client.gave_up = True
                return None
            return await original(url)

        client.get_soup = get_soup
        s.make_client = lambda: client
        with self.assertRaises(ShopBlockedError):
            await s.scrape(Category.DDR5)
        self.assertEqual([p.name for p in s.progress.load()], ["A"])



class SlowerDefaultsTest(unittest.TestCase):
    def test_defaults_and_cli_options(self):
        from ram_scraper import cli
        from ram_scraper.settings import HttpSettings

        self.assertEqual((HttpSettings().concurrency, HttpSettings().delay), (2, (3.0, 7.0)))
        app = cli.build_app(cli.parse_args(["-s", "caseking", "mindfactory", "--no-db", "--delay", "9", "5"]))
        self.assertEqual(app.scrapers[0].http_settings.delay, (5.0, 9.0))
        self.assertFalse(app.scrapers[1].use_proxy, "Mindfactory implicit fără Tor")
        app = cli.build_app(cli.parse_args(["-s", "mindfactory", "--no-db", "--mindfactory-proxy"]))
        self.assertTrue(app.scrapers[0].use_proxy)


class ManualCheckTest(unittest.IsolatedAsyncioTestCase):
    def page(self, solve_after_waits):
        from patchright.async_api import TimeoutError as PwTimeout

        class Page:
            waits = 0
            fronted = False

            def locator(self, selector):
                page = self

                class L:
                    first = None

                    async def is_visible(self):
                        return True

                L.first = L()
                return L()

            async def bring_to_front(self):
                Page.fronted = True

            async def wait_for_selector(self, selector, state, timeout):
                Page.waits += 1
                if Page.waits <= solve_after_waits:
                    raise PwTimeout("încă nerezolvat")

            async def wait_for_load_state(self, state):
                pass

        return Page()

    async def test_waits_in_steps_until_user_presses_button(self):
        session = BrowserSession(playwright=None, proxy=None, headless=False, manual_check_timeout=600)
        session.page = self.page(solve_after_waits=3)
        self.assertTrue(await session._wait_for_human_check())
        self.assertEqual(type(session.page).waits, 4)
        self.assertTrue(type(session.page).fronted)

    async def test_gives_up_after_timeout(self):
        from ram_scraper.scrapers.mindfactory import SecurityCheckError

        session = BrowserSession(playwright=None, proxy=None, headless=False, manual_check_timeout=120)
        session.page = self.page(solve_after_waits=99)
        with self.assertRaises(SecurityCheckError):
            await session._wait_for_human_check()
        self.assertEqual(type(session.page).waits, 2)


if __name__ == "__main__":
    unittest.main()
