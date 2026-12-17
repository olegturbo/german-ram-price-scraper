from __future__ import annotations

import importlib.util
import os
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_user_config():
    path = BASE_DIR / "config.py"
    if os.environ.get("RAM_SCRAPER_NO_CONFIG") or not path.exists():
        return None
    spec = importlib.util.spec_from_file_location("_ram_user_config", path)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception:
        return None
    return module


_user_config = _load_user_config()


def _cfg(name: str, default):
    return getattr(_user_config, name, default) if _user_config else default

DATA_DIR: Path = Path(_cfg("DATA_DIR", BASE_DIR / "data"))

DEFAULT_HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "accept-language": "de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7",
    "user-agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36"
    ),
}


class Category(str, Enum):
    DDR5 = "DDR5-RAM"
    DDR4 = "DDR4-RAM"
    DDR3 = "DDR3-RAM"

    @property
    def short(self) -> str:
        return self.value.removesuffix("-RAM")


def _proxy_url() -> str | None:
    env = os.environ.get("SCRAPER_PROXY")
    if env:
        return env
    proxy = _cfg("PROXY", {"server": "socks5://127.0.0.1:9050"})
    if isinstance(proxy, dict):
        return proxy.get("server") or proxy.get("all") or proxy.get("https")
    return proxy or None


@dataclass(frozen=True)
class HttpSettings:
    headers: dict = field(default_factory=lambda: dict(_cfg("HEADERS", DEFAULT_HEADERS)))
    proxy: str | None = field(default_factory=_proxy_url)
    impersonate: str = "chrome"
    timeout: float = 45.0
    connect_timeout: float = 15.0  # un circuit Tor mort eșuează repede, nu după 45s
    concurrency: int = 2
    delay: tuple[float, float] = (3.0, 7.0)  # pauză aleatoare după fiecare cerere, pe fiecare „slot”
    max_retries: int = 5
    backoff_base: float = 2.0
    rate_limit_wait: float = 20.0
    # după atâtea secunde de 429 fără niciun răspuns bun, magazinul e oprit (se reia din checkpoint)
    max_blocked_time: float = 15 * 60
    # pauză înainte de a doua trecere peste paginile/produsele eșuate
    retry_pass_pause: float = 30.0
    # un checkpoint mai vechi de atât (secunde) e ignorat: prețurile s-au schimbat între timp
    checkpoint_max_age: float = 12 * 3600


def _env(name: str, default: str | None = None):
    return field(default_factory=lambda: os.environ.get(name, default))


@dataclass(frozen=True)
class DatabaseSettings:
    enabled: bool = field(
        default_factory=lambda: os.environ.get("DB_ENABLED", "1").lower() not in ("0", "false", "no")
    )
    host: str = _env("DB_HOST", "localhost")
    port: str = _env("PORT", "5432")
    database: str | None = _env("DATABASE")
    user: str | None = field(default_factory=lambda: os.environ.get("DB_USER", os.environ.get("USER")))
    password: str | None = _env("PASSWORD")


URL_ALTERNATE = _cfg("URL_ALTERNATE", "https://www.alternate.de/Arbeitsspeicher")
URL_CASEKING = _cfg("URL_CASEKING", "https://www.caseking.de/en/pc-components/memory")
URL_MINDFACTORY = _cfg("URL_MINDFACTORY", "https://www.mindfactory.de/Hardware/Arbeitsspeicher+(RAM)")
