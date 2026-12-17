from __future__ import annotations

import asyncio
import json
import logging

from ..models import Product
from ..settings import DatabaseSettings
from .base import Storage

log = logging.getLogger(__name__)


class PostgresStorage(Storage):
    QUERY = "INSERT INTO products(details) VALUES %s"

    def __init__(self, settings: DatabaseSettings | None = None) -> None:
        self.settings = settings or DatabaseSettings()
        self._conn = None
        self._lock = asyncio.Lock()

    async def __aenter__(self) -> "PostgresStorage":
        self._conn = await asyncio.to_thread(self._connect)
        return self

    async def __aexit__(self, *exc) -> None:
        if self._conn is not None:
            await asyncio.to_thread(self._conn.close)
            self._conn = None

    def _connect(self):
        import psycopg2

        s = self.settings
        return psycopg2.connect(
            host=s.host, port=s.port, dbname=s.database, user=s.user, password=s.password,
            connect_timeout=10,  # un server inaccesibil nu are voie să blocheze pornirea
        )

    async def save(self, shop: str, products: list[Product]) -> None:
        if not products:
            return
        async with self._lock:
            await asyncio.to_thread(self._insert, products)
        log.info("DB: %s rânduri inserate pentru %s", len(products), shop)

    def _insert(self, products: list[Product]) -> None:
        from psycopg2.extras import execute_values

        rows = [(json.dumps(p.to_dict(), ensure_ascii=False),) for p in products]
        try:
            with self._conn.cursor() as cur:
                execute_values(cur, self.QUERY, rows, page_size=500)
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
