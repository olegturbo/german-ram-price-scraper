from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from bs4 import BeautifulSoup

from ..http_client import AsyncHttpClient
from ..models import Product, parse_decimal, parse_price
from ..progress import ProgressStore
from ..settings import DATA_DIR, Category, HttpSettings


class ParseError(Exception):
    pass


class ShopBlockedError(RuntimeError):
    """Magazinul a blocat cererile prea mult timp; produsele deja descărcate rămân în checkpoint."""


@dataclass(frozen=True)
class OfferInfo:
    """Date structurate (schema.org JSON-LD) din pagina de produs."""

    price: Decimal | None = None
    price_raw: str | None = None
    currency: str | None = None
    availability: str | None = None
    gtin: str | None = None
    name: str | None = None


GTIN_KEYS = ("gtin13", "gtin", "gtin14", "gtin12", "gtin8", "ean")


def json_ld_products(soup: BeautifulSoup) -> list[dict]:
    found: list[dict] = []
    for tag in soup.find_all("script", type="application/ld+json"):
        raw = tag.string or tag.get_text()
        if not raw or not raw.strip():
            continue
        try:
            data = json.loads(raw, strict=False)
        except ValueError:
            continue
        stack = [data]
        while stack:
            item = stack.pop()
            if isinstance(item, list):
                stack.extend(reversed(item))
            elif isinstance(item, dict):
                kind = item.get("@type")
                if kind == "Product" or (isinstance(kind, list) and "Product" in kind):
                    found.append(item)
                if "@graph" in item:
                    stack.append(item["@graph"])
    return found


def offer_info(soup: BeautifulSoup) -> OfferInfo:
    products = json_ld_products(soup)
    if not products:
        return OfferInfo()
    ld = products[0]

    offers = ld.get("offers")
    if isinstance(offers, list):
        offers = next((o for o in offers if isinstance(o, dict)), None)
    if not isinstance(offers, dict):
        offers = {}

    raw_price = offers.get("price", offers.get("lowPrice"))
    if raw_price is None and isinstance(offers.get("priceSpecification"), dict):
        raw_price = offers["priceSpecification"].get("price")

    availability = offers.get("availability")
    if isinstance(availability, str):
        availability = availability.rstrip("/").rsplit("/", 1)[-1] or None
    else:
        availability = None

    gtin = None
    for key in GTIN_KEYS:
        value = ld.get(key)
        if value is not None and str(value).strip().isdigit():
            gtin = str(value).strip()
            break

    name = ld.get("name") if isinstance(ld.get("name"), str) else None
    return OfferInfo(
        price=parse_decimal(raw_price),
        price_raw=str(raw_price) if raw_price is not None else None,
        currency=offers.get("priceCurrency") if isinstance(offers.get("priceCurrency"), str) else None,
        availability=availability,
        gtin=gtin,
        name=name,
    )


class BaseScraper(ABC):
    name: str = "base"
    supported: frozenset[Category] = frozenset(Category)

    def __init__(self, progress_dir: Path | None = None) -> None:
        self.log = logging.getLogger(f"scraper.{self.name}")
        self.progress_dir = Path(progress_dir) if progress_dir is not None else DATA_DIR
        self.progress: ProgressStore | None = None
        self.fresh = False

    def supports(self, category: Category) -> bool:
        return category in self.supported

    @abstractmethod
    async def scrape(self, category: Category) -> list[Product]:
        ...

    def progress_path(self, category: Category) -> Path:
        return self.progress_dir / f"{self.name}.{category.short}.progress.jsonl"

    def open_progress(self, category: Category) -> ProgressStore:
        """Checkpoint separat pe categorie: o reluare DDR4 nu amestecă produse DDR5."""
        self.progress = ProgressStore(self.progress_path(category))
        if self.fresh:
            self.progress.clear()
        return self.progress

    async def after_save(self) -> None:
        if self.progress is not None:
            self.progress.clear()

    def make_product(
        self,
        soup: BeautifulSoup,
        *,
        name: str,
        url: str,
        price_text: str | None,
        specs: dict[str, str],
        ean: str | None = None,
    ) -> Product:
        """Combină prețul vizibil din HTML cu datele JSON-LD (sursa principală pentru preț, EAN, stoc)."""
        info = offer_info(soup)
        html_price = parse_price(price_text)
        price = info.price if info.price is not None else html_price
        if info.price is not None and html_price is not None and info.price != html_price:
            self.log.warning(
                "Preț diferit pe %s: HTML %s vs JSON-LD %s (folosesc JSON-LD)", url, html_price, info.price
            )
        if price is None:
            self.log.warning("Fără preț: %s", url)
        return Product(
            shop=self.name,
            name=name,
            url=url,
            price_raw=price_text or info.price_raw,
            price=price,
            currency=info.currency or "EUR",
            ean=info.gtin or ean,
            availability=info.availability,
            specs=specs,
        )

    @staticmethod
    def add_spec(specs: dict[str, str], key: str, value: str, group: str | None = None) -> None:
        """Adaugă o specificație fără să suprascrie o cheie existentă cu altă valoare."""
        if not key:
            return
        if key in specs and specs[key] != value and group and group != key:
            key = f"{group} - {key}"
        if key in specs and specs[key] != value:
            n = 2
            while f"{key} ({n})" in specs:
                n += 1
            key = f"{key} ({n})"
        specs[key] = value

    @staticmethod
    def require(element, what: str):
        if element is None:
            raise ParseError(f"{what} lipsește")
        return element

    @staticmethod
    def text(element) -> str:
        if element is None:
            return ""
        return " ".join(element.get_text(" ", strip=True).split()).replace(" ,", ",")


class HttpListingScraper(BaseScraper):
    # Limită de ritm proprie magazinului (peste setările globale), dacă magazinul blochează mai repede.
    max_concurrency: int | None = None
    min_delay: tuple[float, float] | None = None

    def __init__(self, http_settings: HttpSettings | None = None, progress_dir: Path | None = None) -> None:
        super().__init__(progress_dir)
        self.http_settings = http_settings or HttpSettings()

    @abstractmethod
    def page_url(self, category: Category, page: int) -> str: ...

    @abstractmethod
    def last_page(self, soup: BeautifulSoup) -> int: ...

    @abstractmethod
    def product_links(self, soup: BeautifulSoup) -> Iterable[str]: ...

    @abstractmethod
    def parse_product(self, soup: BeautifulSoup, url: str) -> Product: ...

    def expected_total(self, soup: BeautifulSoup) -> int | None:
        """Numărul total de produse afișat de magazin (opțional, doar pentru verificare)."""
        return None

    def make_client(self) -> AsyncHttpClient:
        return AsyncHttpClient(self.polite_settings(), self.name)

    def polite_settings(self) -> HttpSettings:
        s = self.http_settings
        concurrency, delay = s.concurrency, s.delay
        if self.max_concurrency is not None:
            concurrency = min(concurrency, self.max_concurrency)
        if self.min_delay is not None:
            delay = (max(delay[0], self.min_delay[0]), max(delay[1], self.min_delay[1]))
        if (concurrency, delay) != (s.concurrency, s.delay):
            self.log.info("Ritm limitat pentru %s: %s cereri simultane, pauză %.0f-%.0fs",
                          self.name, concurrency, *delay)
        return dataclasses.replace(s, concurrency=concurrency, delay=delay)

    async def scrape(self, category: Category) -> list[Product]:
        progress = self.open_progress(category)
        done = {p.url: p for p in progress.load(max_age=self.http_settings.checkpoint_max_age)}
        if done:
            self.log.info("Reiau rularea întreruptă: %s produse deja salvate", len(done))

        async with self.make_client() as http:
            first = await http.get_soup(self.page_url(category, 1))
            if first is None or not self._links_of(first):
                self.log.warning("Prima pagină nu a mers, reîncerc după pauză")
                await self._pause()
                first = await http.get_soup(self.page_url(category, 1))
            if first is None:
                self.log.error("Nu am putut deschide prima pagină")
                return []

            last = self._safe(self.last_page, first, default=1)
            expected = self._safe(self.expected_total, first, default=None)
            self.log.info(
                "%s: %s pagini de listă%s", category.short, last, f", {expected} produse anunțate" if expected else ""
            )

            links = await self._collect_links(http, category, first, last)
            todo = [url for url in links if url not in done]
            self.log.info("%s link-uri de produs, de descărcat %s", len(links), len(todo))

            scraped = await self._fetch_products(http, todo, category)
            if getattr(http, "gave_up", False):
                saved = len(done) + len(scraped)
                raise ShopBlockedError(
                    f"{self.name} limitează cererile (HTTP 429) de prea mult timp. {saved} produse sunt în "
                    f"checkpoint; rulează din nou mai târziu (sau cu --no-proxy) și se reia de unde a rămas."
                )

        by_url = {**done, **{p.url: p for p in scraped}}
        link_set = set(links)
        products = [by_url[u] for u in links if u in by_url]
        products += [p for u, p in by_url.items() if u not in link_set]
        missing = len(link_set - by_url.keys())
        self.log.info("Gata: %s produse (%s link-uri, %s ratate)", len(products), len(links), missing)
        if expected and len(links) < expected:
            self.log.warning("Magazinul anunță %s produse, am găsit doar %s link-uri", expected, len(links))
        no_price = sum(1 for p in products if p.price is None)
        if no_price:
            self.log.warning("%s produse fără preț", no_price)
        return products

    async def _collect_links(
        self, http: AsyncHttpClient, category: Category, first: BeautifulSoup, last: int
    ) -> list[str]:
        per_page: dict[int, list[str]] = {1: self._links_of(first)}
        pending = list(range(2, last + 1))
        for attempt in (1, 2):
            if not pending or getattr(http, "gave_up", False):
                break
            if attempt == 2:
                self.log.warning("Reîncerc %s pagini de listă eșuate: %s", len(pending), pending)
                await self._pause()
            soups = await asyncio.gather(*(http.get_soup(self.page_url(category, p)) for p in pending))
            failed = []
            for page, soup in zip(pending, soups):
                links = self._links_of(soup) if soup is not None else []
                if links:
                    per_page[page] = links
                else:
                    failed.append(page)
            pending = failed
        if pending:
            self.log.error("Pagini de listă ratate definitiv: %s", pending)

        seen: dict[str, None] = {}
        for page in sorted(per_page):
            seen.update(dict.fromkeys(per_page[page]))
        return list(seen)

    async def _fetch_products(self, http: AsyncHttpClient, urls: list[str], category: Category) -> list[Product]:
        results: dict[str, Product] = {}
        pending = list(urls)
        for attempt in (1, 2):
            if not pending or getattr(http, "gave_up", False):
                break
            if attempt == 2:
                self.log.warning("A doua trecere pentru %s produse eșuate", len(pending))
                await self._pause()
            got = await asyncio.gather(*(self._product(http, url, category) for url in pending))
            for url, product in zip(pending, got):
                if product is not None:
                    results[url] = product
            pending = [url for url in pending if url not in results]
        if getattr(http, "gave_up", False):
            self.log.error("%s produse nedescărcate (magazinul a blocat cererile)", len(pending))
        else:
            for url in pending:
                self.log.error("Produs ratat: %s", url)
        return [results[url] for url in urls if url in results]

    async def _product(self, http: AsyncHttpClient, url: str, category: Category) -> Product | None:
        try:
            soup = await http.get_soup(url)
            if soup is None:
                return None
            product = self.parse_product(soup, url)
            product.category = category.short
            if self.progress is not None:
                await self.progress.add(product)
        except ParseError as exc:
            self.log.warning("Nu pot parsa %s: %s", url, exc)
            return None
        except Exception as exc:  # un singur produs nu are voie să oprească tot magazinul
            self.log.error("Eroare neașteptată pe %s: %r", url, exc, exc_info=self.log.isEnabledFor(logging.DEBUG))
            return None
        self.log.debug("OK %s", product.name)
        return product

    def _links_of(self, soup: BeautifulSoup) -> list[str]:
        links = self._safe(lambda s: list(self.product_links(s)), soup, default=[])
        return list(dict.fromkeys(links))

    async def _pause(self) -> None:
        if self.http_settings.retry_pass_pause > 0:
            await asyncio.sleep(self.http_settings.retry_pass_pause)

    def _safe(self, func, soup, default):
        try:
            return func(soup)
        except Exception as exc:
            self.log.warning("%s a eșuat: %s", getattr(func, "__name__", "parsare"), exc)
            return default
