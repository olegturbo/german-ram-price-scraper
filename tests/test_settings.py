import os
import unittest
from unittest import mock

from ram_scraper import settings
from ram_scraper.settings import Category, DatabaseSettings, HttpSettings


class CategoryTest(unittest.TestCase):
    def test_short(self):
        self.assertEqual(Category.DDR5.short, "DDR5")
        self.assertEqual(Category.DDR3.value, "DDR3-RAM")


class DatabaseSettingsTest(unittest.TestCase):
    def test_reads_env_at_creation_time(self):
        env = {"DATABASE": "ram", "DB_USER": "bob", "PASSWORD": "pw", "PORT": "6000", "DB_ENABLED": "1"}
        with mock.patch.dict(os.environ, env):
            s = DatabaseSettings()
        self.assertEqual((s.database, s.user, s.password, s.port), ("ram", "bob", "pw", "6000"))
        self.assertTrue(s.enabled)

    def test_can_be_disabled(self):
        for value in ("0", "false", "NO"):
            with self.subTest(value=value), mock.patch.dict(os.environ, {"DB_ENABLED": value}):
                self.assertFalse(DatabaseSettings().enabled)


class ProxyTest(unittest.TestCase):
    def test_env_has_priority(self):
        with mock.patch.dict(os.environ, {"SCRAPER_PROXY": "socks5://1.2.3.4:1080"}):
            self.assertEqual(settings._proxy_url(), "socks5://1.2.3.4:1080")

    def test_playwright_style_dict_is_accepted(self):
        fake_cfg = mock.Mock(PROXY={"server": "socks5://127.0.0.1:9050"})
        with mock.patch.object(settings, "_user_config", fake_cfg), mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(settings._proxy_url(), "socks5://127.0.0.1:9050")

    def test_plain_string_and_empty(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with mock.patch.object(settings, "_user_config", mock.Mock(PROXY="http://p:8080")):
                self.assertEqual(settings._proxy_url(), "http://p:8080")
            with mock.patch.object(settings, "_user_config", mock.Mock(PROXY=None)):
                self.assertIsNone(settings._proxy_url())

    def test_http_settings_override(self):
        self.assertIsNone(HttpSettings(proxy=None).proxy)


if __name__ == "__main__":
    unittest.main()
