import unittest
from decimal import Decimal

from ram_scraper.models import Product, parse_price


class ParsePriceTest(unittest.TestCase):
    def test_german_formats(self):
        cases = {
            "€ 94,90": "94.90",
            "260,42 €": "260.42",
            "nur 29,-*": "29.00",
            "1.299,00 €": "1299.00",
            "€ 1.299,-": "1299.00",
            "12.345,67": "12345.67",
            "29.01": "29.01",
            "1.299": "1299.00",
            "  49,89\xa0€ ": "49.89",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(parse_price(raw), Decimal(expected))

    def test_invalid_values(self):
        for raw in (None, "", "n/a", "€", "-", "ausverkauft"):
            with self.subTest(raw=raw):
                self.assertIsNone(parse_price(raw))


class ProductTest(unittest.TestCase):
    def test_price_is_parsed_automatically(self):
        p = Product(shop="s", name="n", url="u", price_raw="€ 94,90")
        self.assertEqual(p.price, Decimal("94.90"))

    def test_explicit_price_wins(self):
        p = Product(shop="s", name="n", url="u", price_raw="€ 1,00", price=Decimal("2.00"))
        self.assertEqual(p.price, Decimal("2.00"))

    def test_to_dict_is_json_friendly(self):
        d = Product(shop="s", name="n", url="u", price_raw="1,50", specs={"a": "b"}).to_dict()
        self.assertEqual(d["price"], 1.5)
        self.assertEqual(d["specs"], {"a": "b"})
        self.assertEqual(d["currency"], "EUR")
        self.assertIn("scraped_at", d)

    def test_round_trip(self):
        original = Product(shop="s", name="n", url="u", price_raw="1.299,90 €", ean="123", specs={"x": "y"})
        restored = Product.from_dict(original.to_dict())
        self.assertEqual(restored, original)

    def test_missing_price(self):
        p = Product(shop="s", name="n", url="u")
        self.assertIsNone(p.price)
        self.assertIsNone(p.to_dict()["price"])
        self.assertIsNone(Product.from_dict(p.to_dict()).price)


if __name__ == "__main__":
    unittest.main()
