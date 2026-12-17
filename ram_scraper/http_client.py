from __future__ import annotations

import asyncio
import logging
import random
from typing import Any

from bs4 import BeautifulSoup
from curl_cffi.requests import AsyncSession

from .settings import HttpSettings

log = logging.getLogger(__name__)

MAX_SLOWDOWN = 8.0  # după 429 pauza dintre cereri crește până la de 8 ori
MAX_RETRY_AFTER = 300.0  # un Retry-After de o oră nu are voie să înghețe toată rularea
MAX_COOLDOWN = 300.0  # pauza globală după 429 repetate: 20s, 40s, 80s, 160s, apoi 300s
RETRY_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524})

# Pagini de verificare anti-bot servite cu 200: fără detecție ar fi luate drept „pagină fără produse”.
# Doar pagini mici: un widget izolat într-o pagină normală de produs nu contează.
CHALLENGE_MARKERS = (
    "cf-turnstile",
    'id="captcha_form"',
    "<title>Just a moment",
    "_cf_chl_opt",
    "px-captcha",
    "captcha-delivery.com",
)
CHALLENGE_MAX_SIZE = 100_000


def looks_like_challenge(html: str) -> bool:
    return len(html) < CHALLENGE_MAX_SIZE and any(m in html for m in CHALLENGE_MARKERS)


class AsyncHttpClient:
    sleep = staticmethod(asyncio.sleep)

    def __init__(self, settings: HttpSettings, name: str = "http", session: Any = None) -> None:
        self.settings = settings
        self.log = log.getChild(name)
        self._semaphore = asyncio.Semaphore(max(1, settings.concurrency))
        self._session = session
        self._owns_session = session is None
        self._cooldown_until = 0.0
        self.slowdown = 1.0  # adaptiv: crește la 429, scade încet la fiecare răspuns bun
        self._strikes = 0  # 429 primite după ce pauza anterioară s-a terminat
        self._blocked_since: float | None = None
        self.gave_up = False  # magazinul ne limitează de prea mult timp: nu mai trimitem cereri

    async def __aenter__(self) -> "AsyncHttpClient":
        if self._session is None:
            proxies = {"all": self.settings.proxy} if self.settings.proxy else None
            self._session = AsyncSession(
                impersonate=self.settings.impersonate,
                headers=self.settings.headers,
                proxies=proxies,
                timeout=(self.settings.connect_timeout, self.settings.timeout),
            )
        return self

    async def __aexit__(self, *exc) -> None:
        if self._session is not None and self._owns_session:
            try:
                await self._session.close()
            except Exception as err:  # închiderea nu are voie să ascundă eroarea reală
                self.log.debug("Eroare la închiderea sesiunii: %s", err)
            self._session = None

    async def get_text(self, url: str) -> str | None:
        if self._session is None:
            raise RuntimeError("Folosește clientul cu 'async with'")
        s = self.settings

        for attempt in range(1, s.max_retries + 1):
            response = None
            async with self._semaphore:
                await self._wait_cooldown()
                if self.gave_up:
                    return None
                try:
                    response = await self._session.get(url)
                except Exception as exc:  # CurlError, RequestException, timeouts, DNS, proxy...
                    self.log.warning(
                        "Eroare rețea (%s/%s) %s: %s", attempt, s.max_retries, url, first_line(exc)
                    )
                status = getattr(response, "status_code", None)
                self._adapt(status)
                await self.sleep(random.uniform(*s.delay) * self.slowdown)

            if status == 200:
                html = self._decode(response)
                if html is not None and not looks_like_challenge(html):
                    return html
                if html is not None:
                    self.log.warning("Pagină de verificare anti-bot pe %s (%s/%s)", url, attempt, s.max_retries)
                    status = 503  # tratată ca o eroare temporară, cu pauză mai lungă
                    if attempt < s.max_retries:
                        self._start_cooldown(s.rate_limit_wait * attempt)
                        continue

            elif response is not None and status not in RETRY_STATUSES:
                self.log.error("HTTP %s pentru %s (fără retry)", status, url)
                return None

            if attempt == s.max_retries:
                break

            if status == 429:
                if self._blocked_too_long():
                    return None
                wait = self._rate_limited(response)
                self.log.warning("429 (rate limit) pe %s: pauză globală %.0fs", url, wait)
                continue

            wait = s.backoff_base ** attempt + random.random()
            if status is not None:
                self.log.warning("HTTP %s pentru %s, reîncerc în %.1fs", status, url, wait)
            await self.sleep(wait)

        self.log.error("Renunț după %s încercări: %s", s.max_retries, url)
        return None

    def _adapt(self, status: int | None) -> None:
        if status == 429:
            self.slowdown = min(MAX_SLOWDOWN, self.slowdown * 2)
            if self._blocked_since is None:
                self._blocked_since = asyncio.get_running_loop().time()
        elif status == 200:
            self._strikes = 0
            self._blocked_since = None
            if self.slowdown > 1.0:
                self.slowdown = max(1.0, self.slowdown * 0.99)  # revine încet la ritmul normal

    def _blocked_too_long(self) -> bool:
        if self.gave_up:
            return True
        if self._blocked_since is None:
            return False
        blocked = asyncio.get_running_loop().time() - self._blocked_since
        if blocked < self.settings.max_blocked_time:
            return False
        self.gave_up = True
        self.log.error("Magazinul răspunde doar cu 429 de %.0f minute: opresc cererile", blocked / 60)
        return True

    def _rate_limited(self, response) -> float:
        """Pauză globală care se dublează cât timp 429 continuă (cererile deja în zbor contează o dată)."""
        if asyncio.get_running_loop().time() >= self._cooldown_until:
            self._strikes += 1
        backoff = self.settings.rate_limit_wait * 2 ** max(0, self._strikes - 1)
        wait = self.retry_after(response) or min(MAX_COOLDOWN, backoff)
        self._start_cooldown(wait)
        return wait

    def _decode(self, response) -> str | None:
        try:
            response.encoding = "utf-8"
            return response.text
        except Exception as exc:
            self.log.warning("Răspuns ilizibil: %s", exc)
            return None

    def _start_cooldown(self, seconds: float) -> None:
        now = asyncio.get_running_loop().time()
        self._cooldown_until = max(self._cooldown_until, now + seconds)

    async def _wait_cooldown(self) -> None:
        remaining = self._cooldown_until - asyncio.get_running_loop().time()
        if remaining > 0:
            await self.sleep(remaining)

    async def get_soup(self, url: str) -> BeautifulSoup | None:
        html = await self.get_text(url)
        return BeautifulSoup(html, "lxml") if html is not None else None

    @staticmethod
    def retry_after(response) -> float | None:
        if response is None:
            return None
        value = response.headers.get("retry-after")
        try:
            return min(MAX_RETRY_AFTER, max(0.0, float(value))) if value else None
        except (TypeError, ValueError):
            return None


def first_line(exc: BaseException) -> str:
    text = str(exc).strip()
    return text.splitlines()[0] if text else type(exc).__name__
