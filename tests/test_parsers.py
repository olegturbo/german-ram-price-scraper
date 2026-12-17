import unittest
from decimal import Decimal

from bs4 import BeautifulSoup

from ram_scraper.scrapers import AlternateScraper, CasekingScraper, MindfactoryScraper
from ram_scraper.scrapers.base import ParseError
from ram_scraper.settings import Category
from tests import fixtures as fx
from tests.helpers import FAST


def soup(html):
    return BeautifulSoup(html, "lxml")


class AlternateParserTest(unittest.TestCase):
    def setUp(self):
        self.s = AlternateScraper(FAST)

    def test_page_url(self):
        self.assertEqual(self.s.page_url(Category.DDR5, 3), f"{fx.ALT_BASE}/DDR5-RAM?page=3")

    def test_last_page_ignores_non_numbers(self):
        self.assertEqual(self.s.last_page(soup(fx.alternate_listing([], pages=(1, 2, 39)))), 39)

    def test_last_page_without_navigation(self):
        self.assertEqual(self.s.last_page(soup("<div></div>")), 1)

    def test_links_absolute_and_relative(self):
        html = fx.alternate_listing(["https://www.alternate.de/p/1", "/p/2"])
        self.assertEqual(
            list(self.s.product_links(soup(html))),
            ["https://www.alternate.de/p/1", "https://www.alternate.de/p/2"],
        )

    def test_links_missing_grid_raises(self):
        with self.assertRaises(ParseError):
            list(self.s.product_links(soup("<html></html>")))

    def test_parse_product(self):
        p = self.s.parse_product(soup(fx.alternate_product()), "https://x/1")
        self.assertEqual(p.shop, "alternate")
        self.assertEqual(p.name, "Kingston DIMM 16 GB DDR5-6000")
        self.assertEqual(p.price, Decimal("94.90"))
        self.assertEqual(p.ean, "4711")
        self.assertEqual(p.specs, {"Typ": "DDR5", "Kapazität": "16 GB"})

    def test_parse_product_without_name_raises(self):
        with self.assertRaises(ParseError):
            self.s.parse_product(soup('<span class="price">1</span>'), "u")

    def test_parse_product_without_table(self):
        p = self.s.parse_product(soup('<strong class="product-name">X</strong>'), "u")
        self.assertEqual((p.specs, p.price, p.ean), ({}, None, None))


class CasekingParserTest(unittest.TestCase):
    def setUp(self):
        self.s = CasekingScraper(FAST)

    def test_no_ddr3(self):
        self.assertFalse(self.s.supports(Category.DDR3))
        self.assertTrue(self.s.supports(Category.DDR4))

    def test_page_url(self):
        self.assertEqual(
            self.s.page_url(Category.DDR4, 2),
            "https://www.caseking.de/en/pc-components/memory/ddr4?page=2",
        )

    def test_last_page(self):
        self.assertEqual(self.s.last_page(soup(fx.caseking_listing([], last=7))), 7)
        self.assertEqual(self.s.last_page(soup("<p></p>")), 1)

    def test_links(self):
        links = list(self.s.product_links(soup(fx.caseking_listing(["/en/a.html", "/en/b.html"]))))
        self.assertEqual(links, ["https://www.caseking.de/en/a.html", "https://www.caseking.de/en/b.html"])

    def test_parse_product_new_markup(self):
        p = self.s.parse_product(soup(fx.caseking_product(new_markup=True)), "u")
        self.assertEqual(p.specs, {"Primary Colour": "Black", "Memory Type": "DDR4"})
        self.assertEqual(p.price, Decimal("1260.42"))
        self.assertEqual(p.ean, "0649528937780")

    def test_parse_product_old_markup(self):
        p = self.s.parse_product(soup(fx.caseking_product(new_markup=False)), "u")
        self.assertEqual(p.specs, {"Primary Colour": "Black", "Memory Type": "DDR4"})

    def test_ean_found_by_value_not_position(self):
        html = fx.caseking_product().replace("MECC-433", "Lagernd")
        self.assertEqual(self.s.parse_product(soup(html), "u").ean, "0649528937780")
        no_ean = fx.caseking_product(ean="unbekannt")
        self.assertIsNone(self.s.parse_product(soup(no_ean), "u").ean)


class MindfactoryParserTest(unittest.TestCase):
    def setUp(self):
        self.s = MindfactoryScraper(FAST)

    def test_page_url(self):
        base = "https://www.mindfactory.de/Hardware/Arbeitsspeicher+(RAM)/DDR4+Module.html"
        self.assertEqual(self.s.page_url(Category.DDR4, 1), base)
        self.assertEqual(self.s.page_url(Category.DDR4, 2), base + "/page/2")

    def test_parse_product(self):
        p = self.s._parse_product(soup(fx.mindfactory_product()), "u")
        self.assertEqual(p.name, "8GB TeamGroup DDR3-1600")
        self.assertEqual(p.price, Decimal("29.01"))
        self.assertEqual(p.specs, {"EAN": "765441", "Bauform": "DIMM"})
        self.assertEqual(p.ean, "765441")

    def test_missing_parts_raise(self):
        with self.assertRaises(ParseError):
            self.s._parse_product(soup('<div class="pprice">1</div>'), "u")
        with self.assertRaises(ParseError):
            self.s._parse_product(soup('<h1 class="hidden-xs hidden-sm">X</h1>'), "u")


if __name__ == "__main__":
    unittest.main()
