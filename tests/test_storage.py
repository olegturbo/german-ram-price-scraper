import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ram_scraper.progress import ProgressStore
from ram_scraper.settings import DatabaseSettings
from ram_scraper.storage import JsonStorage, PostgresStorage
from tests.helpers import product


class JsonStorageTest(unittest.IsolatedAsyncioTestCase):
    async def test_writes_file_atomically(self):
        d = Path(tempfile.mkdtemp()) / "nou"
        await JsonStorage(d).save("alternate", [product(name="Ä"), product(url="https://x/2")])
        data = json.loads((d / "alternate.json").read_text(encoding="utf-8"))
        self.assertEqual(len(data), 2)
        self.assertEqual(data[0]["name"], "Ä")
        self.assertEqual(data[0]["price"], 10.0)
        self.assertEqual(list(d.glob("*.tmp")), [])


class ProgressStoreTest(unittest.IsolatedAsyncioTestCase):
    async def test_add_load_clear(self):
        path = Path(tempfile.mkdtemp()) / "p.jsonl"
        store = ProgressStore(path)
        self.assertEqual(store.load(), [])
        await store.add(product(url="u1"))
        await store.add(product(url="u2"))
        with path.open("a") as f:
            f.write('{"incomplet')
        self.assertEqual([p.url for p in store.load()], ["u1", "u2"])
        store.clear()
        store.clear()
        self.assertFalse(path.exists())


class FakeConn:
    def __init__(self):
        self.commits = self.rollbacks = 0
        self.closed = False

    def cursor(self):
        return mock.MagicMock()

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


class PostgresStorageTest(unittest.IsolatedAsyncioTestCase):
    def make(self):
        conn = FakeConn()
        storage = PostgresStorage(DatabaseSettings())
        storage._connect = lambda: conn
        return storage, conn

    async def test_batch_insert_and_close(self):
        storage, conn = self.make()
        with mock.patch("psycopg2.extras.execute_values") as ev:
            async with storage:
                await storage.save("alternate", [product(url="u1"), product(url="u2")])
        ev.assert_called_once()
        _, query, rows = ev.call_args.args
        self.assertIn("INSERT INTO products(details)", query)
        self.assertEqual(len(rows), 2)
        self.assertEqual(json.loads(rows[0][0])["url"], "u1")
        self.assertEqual(conn.commits, 1)
        self.assertTrue(conn.closed)

    async def test_rollback_on_error(self):
        storage, conn = self.make()
        with mock.patch("psycopg2.extras.execute_values", side_effect=RuntimeError("db")):
            async with storage:
                with self.assertRaises(RuntimeError):
                    await storage.save("x", [product()])
        self.assertEqual((conn.commits, conn.rollbacks), (0, 1))

    async def test_empty_list_does_nothing(self):
        storage, conn = self.make()
        with mock.patch("psycopg2.extras.execute_values") as ev:
            async with storage:
                await storage.save("x", [])
        ev.assert_not_called()


if __name__ == "__main__":
    unittest.main()
