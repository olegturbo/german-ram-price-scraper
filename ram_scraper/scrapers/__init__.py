from .alternate import AlternateScraper
from .base import BaseScraper, HttpListingScraper
from .caseking import CasekingScraper
from .mindfactory import MindfactoryScraper

SCRAPERS: dict[str, type[BaseScraper]] = {
    cls.name: cls for cls in (AlternateScraper, CasekingScraper, MindfactoryScraper)
}

__all__ = [
    "SCRAPERS",
    "BaseScraper",
    "HttpListingScraper",
    "AlternateScraper",
    "CasekingScraper",
    "MindfactoryScraper",
]
