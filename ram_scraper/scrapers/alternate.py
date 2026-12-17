from __future__ import annotations

import re
from collections.abc import Iterator
from urllib.parse import urlencode, urljoin

from bs4 import BeautifulSoup

from ..models import Product
from ..settings import URL_ALTERNATE, Category
from .base import HttpListingScraper, ParseError

_TOTAL = re.compile(r"von\s+([\d.]+)\s+Ergebnis")


class AlternateScraper(HttpListingScraper):
    name = "alternate"
    base_url = URL_ALTERNATE
    # Cloudflare la Alternate răspunde cu 429 „Just a moment...” când cererile vin prea des:
    # o singură cerere odată, cu 6-12s pauză (~6 produse/minut)
    max_concurrency = 1
    min_delay = (6.0, 12.0)

    def page_url(self, category: Category, page: int) -> str:
        return f"{self.base_url}/{category.value}?{urlencode({'page': page})}"

    def last_page(self, soup: BeautifulSoup) -> int:
        nav = soup.find("div", class_="d-flex justify-content-center align-items-baseline")
        if nav is None:
            return 1
        numbers = [
            int(a.get_text(strip=True))
            for a in nav.find_all("a", class_="btn")
            if a.get_text(strip=True).isdigit()
        ]
        return max(numbers, default=1)

    def expected_total(self, soup: BeautifulSoup) -> int | None:
        match = _TOTAL.search(soup.get_text(" ", strip=True))
        return int(match.group(1).replace(".", "")) if match else None

    def product_links(self, soup: BeautifulSoup) -> Iterator[str]:
        grid = self.require(soup.find("div", class_="grid-container"), "grid-container")
        for card in grid.find_all("a", class_="card"):
            if href := card.get("href"):
                yield urljoin(self.base_url, href)

    def parse_product(self, soup: BeautifulSoup, url: str) -> Product:
        name = self.text(self.require(soup.find("strong", class_="product-name"), "nume"))
        if not name:
            raise ParseError("numele e gol")
        price = self.text(soup.find("span", class_="price")) or None
        specs = self._specs(soup)
        return self.make_product(
            soup, name=name, url=url, price_text=price, ean=specs.pop("EAN", None), specs=specs
        )

    def _specs(self, soup: BeautifulSoup) -> dict[str, str]:
        """Tabelul tehnic: c1 = grupă, c2 = sub-cheie (ex. Timings / tRCD), c4 = valoare.

        Rândurile cu c1 gol și c2 completat continuă grupa de deasupra (Timings are 4 rânduri, nu unul).
        """
        specs: dict[str, str] = {}
        table = soup.find("div", class_="details-www")
        if table is None:
            return specs
        group = ""
        for row in table.find_all("tr"):
            value_cell = row.find("td", class_="c4")
            if value_cell is None:
                continue
            value = self.text(value_cell)
            head = self.text(row.find("td", class_="c1"))
            sub = self.text(row.find("td", class_="c2"))
            if head:
                group = head
            if sub:
                key = f"{group} - {sub}" if group else sub
            elif head:
                key = head
            else:
                continue  # rând fără cheie
            self.add_spec(specs, key, value)
        return specs
