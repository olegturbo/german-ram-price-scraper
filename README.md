# German RAM Price Scraper

A multi-site Python web scraper for collecting RAM product listings, specifications, and pricing data from major German e-commerce retailers. Designed for reliability at scale, with proxy support, structured storage, and a modular architecture that makes adding new retailers straightforward.

## Overview

This project automates the collection of RAM product data — names, specifications, and prices — across multiple German online stores, normalizing the results into a consistent format for downstream analysis (price tracking, market comparison, alerting, etc.).

## Supported Retailers

| Retailer  | Status |
|-----------|--------|
| Alternate |    Active |
| Caseking  |    Active |
| Mindfactory | Active (browser) |

## Features

- **Multi-site scraping** — unified interface across retailers with site-specific scrapers
- **Product discovery** — automated listing traversal and product URL extraction
- **Structured parsing** — extraction of product names, specifications, and metadata
- **Price normalization** — consistent price formatting and currency handling across sources
- **Flexible storage** — export to JSON/JSONL or persist directly to PostgreSQL
- **Proxy support** — built-in SOCKS5 proxy rotation for resilient, large-scale scraping
- **Configurable filtering** — customizable filters for targeted data collection

## Project Structure

```text
RAM_PARSING/
├── ram_scraper/         # the application package (see below)
├── tests/               # unit tests (unittest)
├── data/                # Local output storage (JSON/JSONL)
├── config.py            # Global configuration (proxies, DB, constants)
└── main.py              # Entry point — orchestrates scraping runs
```

## Requirements

- Python 3.10+
- PostgreSQL (optional, for database storage)
- SOCKS5 proxy credentials (optional, for proxy-based scraping)

## Installation

Clone the repository and enter the project directory:

```bash
git clone <repository-url>
cd RAM_PARSING
```

Create a virtual environment and install the dependencies:

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

Install the browser used for Mindfactory (needed only for that shop):

```bash
patchright install chromium
```

## Configuration

### Database (environment variables)

Database credentials are read **only from environment variables**, never from `config.py`:

| Variable      | Default            | Meaning                                         |
| ------------- | ------------------ | ----------------------------------------------- |
| `DATABASE`    | –                  | database name, e.g. `scraper_db`                |
| `DB_USER`     | your system user   | PostgreSQL user                                 |
| `PASSWORD`    | –                  | PostgreSQL password                             |
| `DB_HOST`     | `localhost`        | server host                                     |
| `PORT`        | `5432`             | server port                                     |
| `DB_ENABLED`  | `1`                | `0` / `false` disables the database (same as `--no-db`) |

The scraper does not load a `.env` file by itself. You can keep the values in `.env` (it is in `.gitignore`)
and load them into the shell before running:

```bash
set -a; source .env; set +a
```

Products are inserted into a `products` table with one JSONB column:

```sql
CREATE TABLE IF NOT EXISTS products (id SERIAL PRIMARY KEY, details JSONB);
```

If the database is unreachable, the run continues and only the JSON files are written.

### Other settings

`config.py` (optional, in `.gitignore`) can override the request `HEADERS`, the `PROXY` (default Tor at
`socks5://127.0.0.1:9050`) and the shop URLs. `SCRAPER_PROXY` in the environment overrides the proxy, and
`--no-proxy` disables it for a run.

## Usage

```bash
python main.py            # or: python -m ram_scraper  /  python ram_scraper/__main__.py
```

### New OOP + async version (`ram_scraper/`)

```bash
python -m ram_scraper                       # interactive menu, asked once
python -m ram_scraper -c ddr5               # all shops, DDR5
python -m ram_scraper -c ddr4 -s alternate caseking --no-db --delay 5 10   # even slower
python -m ram_scraper -c ddr5 -s mindfactory --headless
```

```text
ram_scraper/
├── settings.py          # defaults, overridable by config.py / env vars
├── models.py            # Product dataclass + German price normalisation
├── http_client.py       # AsyncHttpClient (curl_cffi, semaphore, retry/backoff)
├── progress.py          # JSONL checkpoint for resumable runs
├── app.py               # ScraperApp: runs shops in parallel, saves each result
├── cli.py               # argparse + category menu
├── scrapers/            # BaseScraper, HttpListingScraper + one class per shop
└── storage/             # Storage, JsonStorage, PostgresStorage (batch insert)
```

Tests (no network, browser or database needed):

```bash
python -m unittest discover -s tests -t .
```

Adding a shop = one `HttpListingScraper` subclass (4 methods) + one line in `scrapers/__init__.py`.

### Reliability

- **Resumable runs** — every product is written to `data/<shop>.<DDR>.progress.jsonl` as soon as it is parsed.
  An interrupted run (Ctrl+C, crash, network loss) resumes where it stopped; the checkpoint is deleted after a
  successful save and ignored when older than 12 h. `--fresh` starts from zero.
- **Second pass** — listing pages and products that failed (after 5 retries with backoff) are retried once more
  after a 30 s pause; only what still fails is logged as `Produs ratat` / `Pagini de listă ratate`.
- **One bad product never stops a shop** — any parse error is logged and that product is skipped.
- **Anti-bot pages** served with HTTP 200 are detected and retried with a pause instead of being read as "no products".
- **Rate limits (HTTP 429)** — a global pause that doubles while 429 continues (20 s → 40 s → 80 s → 160 s → 300 s),
  plus an adaptive slowdown of the request rate. If a shop answers only 429 for 15 minutes the shop is stopped with a
  clear error; everything downloaded so far stays in the checkpoint and the next run resumes from there.
- **Slow, polite pace** — by default 2 parallel requests per shop with a random 3–7 s pause after each one.
  Alternate (Cloudflare) is capped at 1 request at a time with a 6–12 s pause (~6 products/minute), Caseking at
  2 requests with 3–7 s; faster runs get a Cloudflare "Just a moment..." page with HTTP 429. `--delay MIN MAX` and
  `--concurrency N` can only make a shop slower than its cap, never faster. Tor exit IPs are flagged more often than a
  normal IP: if Alternate keeps answering 429 over Tor, run it later or with `--no-proxy`.
- **Completeness check** — the number of links found is compared with the total the shop announces
  ("1-24 von 913 Ergebnisse", "245 Results").
- **Structured data first** — price, EAN and stock come from the page's schema.org JSON-LD, with the visible HTML
  as fallback (a warning is logged if the two prices differ).

### Mindfactory

Mindfactory blocks every Tor exit node (HTTP 403), so it connects **directly** by default, even when the other shops
use the Tor proxy (`--mindfactory-proxy` forces the proxy for it too). It also shows a Cloudflare "I am human" check:
run it **without** `--headless`; the scraper never clicks anything, it only waits until the check is gone. The window is
brought to the front, a reminder is logged every minute, and the scraper waits up to 10 minutes, then reopens the page it
was on. If the check is still there after that, the run stops; products already scraped stay in the checkpoint.

## Data Output

Scraped data can be persisted to:

- **JSON/JSONL files** in the `data/` directory
- **PostgreSQL database** via `ram_scraper/storage/postgres.py` (enabled when `DB_ENABLED` is not 0; skipped with a warning if the DB is unreachable)

Each product has: `shop`, `name`, `url`, `price_raw`, `price` (float, EUR), `currency`, `ean`,
`availability` (`InStock`, `OutOfStock`, ... from schema.org), `category` (`DDR3`/`DDR4`/`DDR5`), `specs`, `scraped_at`.

Alternate spec rows with a sub-key are stored as `"<group> - <sub-key>"`, e.g. `"Timings - CAS Latency (CL)"`,
`"Timings - RAS-to-CAS-Delay (tRCD)"`, `"Speicherchips - Anzahl"` (previously only the first timing was kept, under `"Timings"`).

