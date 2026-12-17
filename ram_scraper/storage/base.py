from __future__ import annotations

from abc import ABC, abstractmethod

from ..models import Product


class Storage(ABC):
    async def __aenter__(self) -> "Storage":
        return self

    async def __aexit__(self, *exc) -> None:
        return None

    @abstractmethod
    async def save(self, shop: str, products: list[Product]) -> None:
        ...
