from __future__ import annotations

import re
from collections.abc import Iterator
from urllib.parse import urlencode, urljoin

from bs4 import BeautifulSoup

from ..models import Product
from ..settings import URL_CASEKING, Category
from .base import HttpListingScraper, ParseError

_TOTAL = re.compile(r"([\d.,]+)\s+Results?\b")


class CasekingScraper(HttpListingScraper):
    name = "caseking"
    supported = frozenset({Category.DDR4, Category.DDR5})
    base_url = URL_CASEKING
    site_root = "https://www.caseking.de/"
    max_concurrency = 2
    min_delay = (3.0, 7.0)

    def page_url(self, category: Category, page: int) -> str:
        return f"{self.base_url}/{category.short.lower()}?{urlencode({'page': page})}"

    def last_page(self, soup: BeautifulSoup) -> int:
        nav = soup.find("ul", class_="pagination")
        if nav is None:
            return 1
        numbers = [
            int(a.get_text(strip=True))
            for a in nav.find_all("a", class_="page-link")
            if a.get_text(strip=True).isdigit()
        ]
        return max(numbers, default=1)

    def expected_total(self, soup: BeautifulSoup) -> int | None:
        match = _TOTAL.search(self.text(soup.find(class_="js-search-result-text")))
        return int(re.sub(r"[.,]", "", match.group(1))) if match else None

    def product_links(self, soup: BeautifulSoup) -> Iterator[str]:
        grid = self.require(soup.find("div", class_="product-grid"), "product-grid")
        for a in grid.find_all("a", class_="link"):
            if href := a.get("href"):
                yield urljoin(self.site_root, href)

    def parse_product(self, soup: BeautifulSoup, url: str) -> Product:
        name = self.text(self.require(soup.find("h1", class_="product-name"), "nume"))
        if not name:
            raise ParseError("numele e gol")
        specs = self._specs(soup)
        return self.make_product(
            soup,
            name=name,
            url=url,
            price_text=self._price_text(soup),
            ean=self._ean(soup) or specs.get("EAN"),
            specs=specs,
        )

    def _price_text(self, soup: BeautifulSoup) -> str | None:
        """Prețul de vânzare. La reduceri pagina are și prețul vechi (tăiat, în <del>) cu aceeași clasă."""
        box = soup.find(class_="js-price") or soup
        sale = box.select_one(".js-sales .js-unit-price")
        if sale is None:
            sale = next((el for el in box.select(".js-unit-price") if el.find_parent("del") is None), None)
        return self.text(sale) or None

    def _specs(self, soup: BeautifulSoup) -> dict[str, str]:
        specs: dict[str, str] = {}
        table = soup.select_one("#specification table") or soup.find("table", class_="table")
        if table is None:
            return specs
        group = ""
        for row in table.find_all("tr"):
            cells = row.find_all(["th", "td"])
            if len(cells) == 1:
                group = self.text(cells[0])  # titlu de secțiune: "Memory Timings", "Dimensions"...
            elif len(cells) == 2 and (key := self.text(cells[0])):
                self.add_spec(specs, key, self.text(cells[1]), group)
        return specs

    def _ean(self, soup: BeautifulSoup) -> str | None:
        for span in soup.find_all("span", class_="product-attributes-value"):
            value = self.text(span)
            if value.isdigit() and len(value) in (8, 12, 13, 14):
                return value
        return None
