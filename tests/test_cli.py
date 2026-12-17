import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ram_scraper import cli
from ram_scraper.scrapers import CasekingScraper, MindfactoryScraper
from ram_scraper.settings import Category
from ram_scraper.storage import JsonStorage, PostgresStorage

ROOT = Path(__file__).resolve().parent.parent


class ArgsTest(unittest.TestCase):
    def test_defaults(self):
        args = cli.parse_args([])
        self.assertIsNone(args.category)
        self.assertEqual(args.shops, ["alternate", "caseking", "mindfactory"])

    def test_build_app_no_db_no_proxy(self):
        app = cli.build_app(cli.parse_args(["-s", "caseking", "mindfactory", "--no-db", "--no-proxy", "--headless"]))
        self.assertEqual([type(s) for s in app.scrapers], [CasekingScraper, MindfactoryScraper])
        self.assertTrue(app.scrapers[1].headless)
        self.assertIsNone(app.scrapers[0].http_settings.proxy)
        self.assertEqual([type(s) for s in app.storages], [JsonStorage])

    def test_build_app_with_db(self):
        with mock.patch.dict(os.environ, {"DB_ENABLED": "1"}):
            app = cli.build_app(cli.parse_args(["--concurrency", "5"]))
        self.assertIsInstance(app.storages[-1], PostgresStorage)
        self.assertEqual(app.scrapers[0].http_settings.concurrency, 5)


class AskCategoryTest(unittest.TestCase):
    def test_retries_until_valid(self):
        with mock.patch("builtins.input", side_effect=["9", "abc", "2"]), mock.patch("builtins.print"):
            self.assertEqual(cli.ask_category(), Category.DDR4)

    def test_accepts_name(self):
        with mock.patch("builtins.input", return_value="DDR5"), mock.patch("builtins.print"):
            self.assertEqual(cli.ask_category(), Category.DDR5)


class MainTest(unittest.TestCase):
    def test_main_runs_app(self):
        fake_app = mock.Mock()
        fake_app.run = mock.AsyncMock(return_value={"alternate": 3})
        with mock.patch.object(cli, "build_app", return_value=fake_app), mock.patch("builtins.print") as out:
            cli.main(["-c", "ddr5", "--no-db"])
        fake_app.run.assert_awaited_once_with(Category.DDR5)
        self.assertIn("alternate=3", str(out.call_args))

    def test_ctrl_c_exits_cleanly(self):
        with mock.patch.object(cli, "ask_category", side_effect=KeyboardInterrupt), mock.patch("builtins.print"):
            with self.assertRaises(SystemExit) as ctx:
                cli.main([])
        self.assertEqual(ctx.exception.code, 130)


class EntryPointsTest(unittest.TestCase):
    def run_help(self, *cmd, cwd):
        result = subprocess.run(
            [sys.executable, *cmd, "--help"], cwd=cwd, capture_output=True, text=True, timeout=60
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("RAM price scraper", result.stdout)

    def test_run_main_dunder_as_script(self):
        self.run_help(str(ROOT / "ram_scraper" / "__main__.py"), cwd=ROOT)

    def test_run_main_dunder_from_other_folder(self):
        self.run_help(str(ROOT / "ram_scraper" / "__main__.py"), cwd=tempfile.gettempdir())

    def test_run_module(self):
        self.run_help("-m", "ram_scraper", cwd=ROOT)

    def test_run_root_main(self):
        self.run_help(str(ROOT / "main.py"), cwd=ROOT)


if __name__ == "__main__":
    unittest.main()
