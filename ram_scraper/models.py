from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

# Primul număr din text: "nur 29,01* inkl. 19% MwSt" -> "29,01" (nu "29,0119").
_NUMBER = re.compile(r"\d+(?:[.,   ]\d+)*")
_SPACES = re.compile(r"[   ]")
_CENT = Decimal("0.01")


def parse_price(raw: str | None) -> Decimal | None:
    """Preț în format german ("1.299,90 €", "€ 29,-") -> Decimal(1299.90)."""
    if not raw:
        return None
    match = _NUMBER.search(str(raw))
    if match is None:
        return None
    text = _SPACES.sub("", match.group(0))

    if "," in text and "." in text:
        # separatorul zecimal e ultimul care apare
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        text = text.replace(",", ".") if text.count(",") == 1 else text.replace(",", "")
    elif text.count(".") > 1 or (text.count(".") == 1 and len(text.rsplit(".", 1)[1]) == 3):
        text = text.replace(".", "")

    try:
        return Decimal(text).quantize(_CENT)
    except InvalidOperation:
        return None


def parse_decimal(value: Any) -> Decimal | None:
    """Preț din date structurate (JSON-LD, atribute content=): punct zecimal, fără mii."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        return parse_price(str(value))
    if not number.is_finite() or number < 0:
        return None
    return number.quantize(_CENT)


@dataclass(slots=True)
class Product:
    shop: str
    name: str
    url: str
    price_raw: str | None = None
    price: Decimal | None = None
    currency: str = "EUR"
    ean: str | None = None
    availability: str | None = None
    category: str | None = None
    specs: dict[str, str] = field(default_factory=dict)
    scraped_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    )

    def __post_init__(self) -> None:
        if self.price is None and self.price_raw:
            self.price = parse_price(self.price_raw)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["price"] = float(self.price) if self.price is not None else None
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Product":
        known = {f.name for f in fields(cls)}
        data = {k: v for k, v in data.items() if k in known}
        price = data.pop("price", None)
        product = cls(**data)
        if price is not None:
            product.price = Decimal(str(price)).quantize(_CENT)
        return product
