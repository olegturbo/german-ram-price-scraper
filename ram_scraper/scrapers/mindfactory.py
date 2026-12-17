from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from patchright.async_api import Browser, Page, Playwright, async_playwright
from patchright.async_api import TimeoutError as PlaywrightTimeoutError

from ..http_client import first_line
from ..models import Product
from ..progress import ProgressStore
from ..settings import URL_MINDFACTORY, Category, HttpSettings
from .base import BaseScraper, ParseError

log = logging.getLogger("scraper.mindfactory.browser")

CONNECTION_MARKERS = (
    "connection", "timeout", "timed out", "net::err", "network",
    "proxy", "socket", "econn", "target closed", "browser has been closed",
)


class BlockedError(RuntimeError):
    pass


class SecurityCheckError(BlockedError):
    pass


class TemporaryError(RuntimeError):
    """Răspuns temporar (429/5xx): merită reîncercat cu browserul repornit."""


def is_connection_error(exc: BaseException) -> bool:
    if isinstance(exc, BlockedError):
        return False
    if isinstance(exc, (TemporaryError, PlaywrightTimeoutError, TimeoutError, ConnectionError)):
        return True
    text = str(exc).lower()
    return any(m in text for m in CONNECTION_MARKERS)


class BrowserSession:
    HOME = "https://www.mindfactory.de/"

    def __init__(
        self,
        playwright: Playwright,
        proxy: str | None,
        headless: bool = False,
        max_open_attempts: int = 3,
        manual_check_timeout: int = 600,
    ) -> None:
        self._pw = playwright
        self._proxy = {"server": proxy} if proxy else None
        self._headless = headless
        self._max_open_attempts = max_open_attempts
        self._manual_check_timeout = manual_check_timeout
        self._browser: Browser | None = None
        self.page: Page | None = None

    async def open(self, target_url: str) -> None:
        for attempt in range(1, self._max_open_attempts + 1):
            log.info("Pornesc browserul (încercarea %s/%s)", attempt, self._max_open_attempts)
            try:
                await self._launch()
                await self._warm_up()
                await self._goto(target_url)
                return
            except Exception as exc:
                await self.close()
                if not is_connection_error(exc):
                    raise
                log.warning("Eroare de rețea: %s", first_line(exc))
                if attempt < self._max_open_attempts:
                    await self.change_ip()
                    await asyncio.sleep(5)
        raise ConnectionError(
            f"Mindfactory nu răspunde după {self._max_open_attempts} încercări (verifică conexiunea/proxy-ul)"
        )

    async def restart(self, target_url: str) -> None:
        await self.close()
        await self.change_ip()
        await asyncio.sleep(5)
        await self.open(target_url)

    async def soup(self, url: str) -> BeautifulSoup:
        await self._goto(url)
        assert self.page is not None
        return BeautifulSoup(await self.page.content(), "lxml")

    async def close(self) -> None:
        if self._browser is not None:
            try:
                await self._browser.close()
            except Exception:
                pass
        self._browser = self.page = None

    async def change_ip(self) -> None:
        if self._proxy is None:
            return
        try:
            from tornet import change_ip
        except ImportError:
            return
        try:
            ip = await asyncio.to_thread(change_ip)
            log.info("Circuit Tor nou: %s", ip)
        except Exception as exc:
            log.warning("change_ip a eșuat: %s", exc)

    async def _launch(self) -> None:
        self._browser = await self._pw.chromium.launch(headless=self._headless, proxy=self._proxy)
        context = await self._browser.new_context()
        self.page = await context.new_page()

    async def _warm_up(self) -> None:
        await self._goto(self.HOME)
        page = self.page
        assert page is not None
        cookie = page.locator('xpath=//*[@id="cookie-settings-ic"]/div[1]/a[1]')
        if await cookie.is_visible():
            await cookie.click()
            await page.wait_for_timeout(2_000)

    async def _goto(self, url: str) -> None:
        if self.page is None:
            raise ConnectionError("browserul nu e pornit")
        for _ in range(3):
            response = await self.page.goto(url, wait_until="domcontentloaded", timeout=60_000)
            self._check_status(response)
            await self.page.wait_for_timeout(1_500)
            if not await self._wait_for_human_check():
                return
            # formularul de verificare duce pe pagina principală, nu pe pagina cerută: o redeschid
        raise SecurityCheckError("Mindfactory cere verificarea de securitate la fiecare pagină")

    def _check_status(self, response) -> None:
        status = getattr(response, "status", None)
        if status in (401, 403):
            via = "prin proxy " + self._proxy["server"] if self._proxy else "de pe IP-ul tău"
            raise BlockedError(
                f"Mindfactory a refuzat accesul (HTTP {status}) {via}. "
                "Nodurile Tor sunt blocate: rulează fără --mindfactory-proxy."
            )
        if status in (429, 500, 502, 503, 504):
            raise TemporaryError(f"HTTP {status} de la Mindfactory")

    async def _wait_for_human_check(self) -> bool:
        """True dacă a fost afișată (și rezolvată) o verificare; False dacă pagina e normală."""
        page = self.page
        assert page is not None
        if not await page.locator(".security-content").first.is_visible():
            return False
        if self._headless:
            raise SecurityCheckError(
                "Mindfactory cere verificarea „I am human”; rulează fără --headless ca s-o poți rezolva."
            )
        try:
            await page.bring_to_front()  # fereastra apare deasupra, ca să se vadă verificarea
        except Exception:
            pass
        waited = 0
        while True:
            log.warning(
                "Mindfactory afișează verificarea „I am human”: aștept să treacă în fereastra browserului "
                "(mai aștept %ss)", self._manual_check_timeout - waited,
            )
            step = min(60, self._manual_check_timeout - waited)
            try:
                await page.wait_for_selector(".security-content", state="hidden", timeout=step * 1000)
                break
            except PlaywrightTimeoutError as exc:
                waited += step
                if waited >= self._manual_check_timeout:
                    raise SecurityCheckError(
                        "Verificarea de securitate nu a fost rezolvată la timp; produsele de până acum "
                        "sunt în checkpoint, rulează din nou ca să continui"
                    ) from exc
        log.info("Verificare trecută, continui")
        await page.wait_for_load_state("domcontentloaded")
        return True


class MindfactoryScraper(BaseScraper):
    name = "mindfactory"
    base_url = URL_MINDFACTORY
    max_pages = 100  # plasă de siguranță dacă paginarea nu se termină niciodată

    def __init__(
        self,
        http_settings: HttpSettings | None = None,
        headless: bool = False,
        max_retries: int = 3,
        delay: tuple[float, float] = (4.0, 8.0),
        progress_path: Path | None = None,
        progress_dir: Path | None = None,
        use_proxy: bool = False,
    ) -> None:
        super().__init__(progress_dir)
        self.http_settings = http_settings or HttpSettings()
        # Mindfactory răspunde cu 403 la orice nod Tor, deci implicit merge direct (--mindfactory-proxy forțează proxy-ul)
        self.use_proxy = use_proxy
        self.headless = headless
        self.max_retries = max_retries
        self.delay = delay
        self._fixed_progress = ProgressStore(progress_path) if progress_path else None
        self.progress = self._fixed_progress

    def open_progress(self, category: Category) -> ProgressStore:
        if self._fixed_progress is None:
            return super().open_progress(category)
        self.progress = self._fixed_progress
        if self.fresh:
            self.progress.clear()
        return self.progress

    def page_url(self, category: Category, page: int) -> str:
        url = f"{self.base_url}/{category.short}+Module.html"
        return url if page == 1 else f"{url}/page/{page}"

    async def scrape(self, category: Category) -> list[Product]:
        progress = self.open_progress(category)
        done = progress.load(max_age=self.http_settings.checkpoint_max_age)
        if done:
            self.log.info("Reiau rularea întreruptă: %s produse deja salvate", len(done))
        done_urls = {p.url for p in done}

        products = list(done)
        async with self.browser() as session:
            await session.open(self.page_url(category, 1))
            links = await self._collect_links(session, category)
            todo = [link for link in links if link not in done_urls]
            self.log.info("Total %s link-uri, de procesat %s", len(links), len(todo))

            failed = []
            for i, link in enumerate(todo, 1):
                product = await self._scrape_product(session, link, category)
                if product is not None:
                    products.append(product)
                    await progress.add(product)
                    self.log.info("[%s/%s] %s", i, len(todo), product.name)
                else:
                    failed.append(link)
                if i < len(todo):
                    await asyncio.sleep(random.uniform(*self.delay))

            if failed:
                self.log.warning("A doua trecere pentru %s produse eșuate", len(failed))
                for link in failed:
                    await asyncio.sleep(random.uniform(*self.delay))
                    product = await self._scrape_product(session, link, category)
                    if product is not None:
                        products.append(product)
                        await progress.add(product)
                    else:
                        self.log.error("Produs ratat: %s", link)

        self.log.info("Gata: %s produse (%s link-uri în listă)", len(products), len(links))
        return products

    @asynccontextmanager
    async def browser(self) -> AsyncIterator[BrowserSession]:
        async with async_playwright() as pw:
            proxy = self.http_settings.proxy if self.use_proxy else None
            if self.http_settings.proxy and not self.use_proxy:
                self.log.info("Mindfactory rulează fără proxy (blochează nodurile Tor cu HTTP 403)")
            session = BrowserSession(pw, proxy, headless=self.headless)
            try:
                yield session
            finally:
                await session.close()

    async def _collect_links(self, session: BrowserSession, category: Category) -> list[str]:
        seen: dict[str, None] = {}
        page_no = 1
        while page_no <= self.max_pages:
            url = self.page_url(category, page_no)
            soup = await self._with_retry(session, url)
            if soup is None:
                if page_no == 1:
                    raise BlockedError(f"Nu am putut deschide lista de produse: {url}")
                break
            links = list(dict.fromkeys(
                urljoin(BrowserSession.HOME, a["href"])
                for a in soup.find_all("a", class_="phover-complete-link")
                if a.get("href")
            ))
            new = [link for link in links if link not in seen]
            self.log.info("Pagina %s: %s produse (%s noi)", page_no, len(links), len(new))
            if not new:
                if page_no == 1:
                    raise BlockedError(
                        "Pagina 1 nu conține niciun produs: probabil o pagină de blocare "
                        "sau structura site-ului s-a schimbat"
                    )
                break
            seen.update(dict.fromkeys(new))
            page_no += 1
        return list(seen)

    async def _scrape_product(
        self, session: BrowserSession, url: str, category: Category | None = None
    ) -> Product | None:
        soup = await self._with_retry(session, url)
        if soup is None:
            return None
        try:
            product = self._parse_product(soup, url)
        except ParseError as exc:
            self.log.warning("Nu pot parsa %s: %s", url, exc)
            return None
        except Exception as exc:  # un singur produs nu are voie să oprească rularea
            self.log.error("Eroare neașteptată la parsarea %s: %r", url, exc)
            return None
        if category is not None:
            product.category = category.short
        return product

    async def _with_retry(self, session: BrowserSession, url: str) -> BeautifulSoup | None:
        for attempt in range(1, self.max_retries + 1):
            try:
                return await session.soup(url)
            except BlockedError:
                raise
            except Exception as exc:
                if not is_connection_error(exc):
                    self.log.error("Eroare pe %s: %s", url, exc)
                    return None
                self.log.warning("Încercarea %s/%s eșuată (%s)", attempt, self.max_retries, first_line(exc))
                if attempt < self.max_retries:
                    await session.restart(url)
        self.log.error("Renunț la %s", url)
        return None

    def _parse_product(self, soup: BeautifulSoup, url: str) -> Product:
        title = soup.find("h1", class_="hidden-xs hidden-sm") or soup.find("h1", attrs={"itemprop": "name"})
        name = title.get_text(" ", strip=True) if title is not None else ""
        if not name:
            raise ParseError("titlul lipsește")
        price_el = soup.find("div", class_="pprice")
        price_text = price_el.get_text("", strip=True) if price_el is not None else None

        specs: dict[str, str] = {}
        table = soup.find("table", class_="table")
        if table is not None:
            for row in table.find_all("tr"):
                cells = row.find_all("td")
                if len(cells) >= 2:
                    key = cells[0].get_text(" ", strip=True).rstrip(":").strip()
                    self.add_spec(specs, key, cells[1].get_text(" ", strip=True))

        product = self.make_product(
            soup, name=name, url=url, price_text=price_text, ean=specs.get("EAN"), specs=specs
        )
        if product.price is None:
            raise ParseError("prețul lipsește")
        return product
