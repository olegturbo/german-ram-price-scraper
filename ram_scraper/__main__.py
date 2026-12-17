import sys
from pathlib import Path

if not __package__:
    _pkg_dir = Path(__file__).resolve().parent
    sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != _pkg_dir]
    sys.path.insert(0, str(_pkg_dir.parent))

from ram_scraper.cli import main

if __name__ == "__main__":
    main()
