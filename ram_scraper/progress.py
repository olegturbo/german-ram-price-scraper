from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path

from .models import Product

log = logging.getLogger(__name__)


class ProgressStore:
    """Checkpoint JSONL: fiecare produs e scris imediat, ca o rulare întreruptă să poată fi reluată."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = asyncio.Lock()

    def load(self, max_age: float | None = None) -> list[Product]:
        if not self.path.exists():
            return []
        if max_age is not None:
            age = time.time() - self.path.stat().st_mtime
            if age > max_age:
                log.info("Checkpoint %s e vechi (%.1f ore), îl ignor", self.path.name, age / 3600)
                self.clear()
                return []

        products: dict[str, Product] = {}
        with self.path.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    product = Product.from_dict(json.loads(line))
                except (ValueError, TypeError, AttributeError, ArithmeticError):
                    continue  # linie scrisă pe jumătate la o oprire bruscă
                products[product.url] = product
        return list(products.values())

    async def add(self, product: Product) -> None:
        line = json.dumps(product.to_dict(), ensure_ascii=False) + "\n"
        async with self._lock:
            await asyncio.to_thread(self._append, line)

    def _append(self, line: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(line)

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)
