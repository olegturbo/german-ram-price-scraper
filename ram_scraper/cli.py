from __future__ import annotations

import argparse
import asyncio
import dataclasses
import logging

from .app import ScraperApp
from .scrapers import SCRAPERS, MindfactoryScraper
from .settings import DATA_DIR, Category, DatabaseSettings, HttpSettings
from .storage import JsonStorage, PostgresStorage, Storage

CATEGORY_ALIASES = {c.short.lower(): c for c in Category}


def ask_category() -> Category:
    options = list(Category)
    print("\n" + "-" * 30 + "\nRAM\n" + "-" * 30)
    for i, cat in enumerate(options, 1):
        print(f"{i}. {cat.value}")
    while True:
        choice = input("\nSelect: ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(options):
            return options[int(choice) - 1]
        if choice.lower() in CATEGORY_ALIASES:
            return CATEGORY_ALIASES[choice.lower()]
        print("Invalid option")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m ram_scraper", description="RAM price scraper")
    p.add_argument("-c", "--category", choices=sorted(CATEGORY_ALIASES), help="ddr3 / ddr4 / ddr5")
    p.add_argument("-s", "--shops", nargs="+", choices=sorted(SCRAPERS), default=sorted(SCRAPERS))
    p.add_argument("--no-db", action="store_true", help="nu salva în PostgreSQL")
    p.add_argument("--no-proxy", action="store_true", help="fără proxy")
    p.add_argument("--concurrency", type=int, default=None,
                   help="cereri simultane per magazin (implicit 2; Alternate are maxim 1)")
    p.add_argument("--delay", type=float, nargs=2, metavar=("MIN", "MAX"), default=None,
                   help="pauza în secunde după fiecare cerere (implicit 3 7; poate doar încetini magazinele)")
    p.add_argument("--headless", action="store_true", help="browser invizibil pentru Mindfactory")
    p.add_argument("--fresh", action="store_true", help="ignoră checkpoint-ul unei rulări întrerupte")
    p.add_argument("--mindfactory-proxy", action="store_true",
                   help="folosește proxy-ul și pentru Mindfactory (implicit nu: blochează Tor cu 403)")
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args(argv)


def build_app(args: argparse.Namespace) -> ScraperApp:
    http = HttpSettings()
    if args.concurrency is not None:
        http = dataclasses.replace(http, concurrency=max(1, args.concurrency))
    if args.delay is not None:
        low, high = sorted(max(0.0, d) for d in args.delay)
        http = dataclasses.replace(http, delay=(low, high))
    if args.no_proxy:
        http = dataclasses.replace(http, proxy=None)

    scrapers = []
    for name in dict.fromkeys(args.shops):
        cls = SCRAPERS[name]
        if cls is MindfactoryScraper:
            scraper = cls(http, headless=args.headless, use_proxy=args.mindfactory_proxy)
        else:
            scraper = cls(http)
        scraper.fresh = args.fresh
        scrapers.append(scraper)

    storages: list[Storage] = [JsonStorage(DATA_DIR)]
    db = DatabaseSettings()
    if db.enabled and not args.no_db:
        storages.append(PostgresStorage(db))

    return ScraperApp(scrapers, storages)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    try:
        category = CATEGORY_ALIASES[args.category] if args.category else ask_category()
        summary = asyncio.run(build_app(args).run(category))
    except (KeyboardInterrupt, EOFError):
        print("\nOprit de utilizator.")
        raise SystemExit(130)
    print("\nRezumat:", ", ".join(f"{k}={v}" for k, v in summary.items()) or "nimic")
