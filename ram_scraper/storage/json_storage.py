from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from ..models import Product
from .base import Storage


class JsonStorage(Storage):
    def __init__(self, directory: Path) -> None:
        self.directory = directory

    async def save(self, shop: str, products: list[Product]) -> None:
        await asyncio.to_thread(self._write, shop, [p.to_dict() for p in products])

    def _write(self, shop: str, rows: list[dict]) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        target = self.directory / f"{shop}.json"
        tmp = target.with_suffix(".json.tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=4)
        os.replace(tmp, target)
