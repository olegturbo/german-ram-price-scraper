import unittest

from curl_cffi.requests.exceptions import RequestException

from ram_scraper.http_client import AsyncHttpClient
from tests.helpers import FAST, FakeResponse, FakeSession, no_sleep


def make_client(responses, settings=FAST):
    session = FakeSession(responses)
    client = AsyncHttpClient(settings, "test", session=session)
    client.sleep = no_sleep
    return client, session


class AsyncHttpClientTest(unittest.IsolatedAsyncioTestCase):
    async def test_ok(self):
        client, session = make_client([FakeResponse(200, "<p>hallo</p>")])
        async with client:
            self.assertEqual(await client.get_text("u"), "<p>hallo</p>")
        self.assertEqual(session.calls, ["u"])

    async def test_get_soup(self):
        client, _ = make_client([FakeResponse(200, "<h1>Titel</h1>")])
        async with client:
            soup = await client.get_soup("u")
        self.assertEqual(soup.h1.text, "Titel")

    async def test_404_is_not_retried(self):
        client, session = make_client([FakeResponse(404)])
        async with client:
            self.assertIsNone(await client.get_text("u"))
            self.assertIsNone(await client.get_soup("u"))
        self.assertEqual(len(session.calls), 2)

    async def test_retry_on_429_then_success(self):
        client, session = make_client([FakeResponse(429, headers={"retry-after": "0"}), FakeResponse(200, "ok")])
        async with client:
            self.assertEqual(await client.get_text("u"), "ok")
        self.assertEqual(len(session.calls), 2)

    async def test_429_starts_global_cooldown(self):
        client, session = make_client([FakeResponse(429), FakeResponse(200, "ok")])
        sleeps = []

        async def record(seconds):
            sleeps.append(round(seconds))

        client.sleep = record
        async with client:
            self.assertEqual(await client.get_text("a"), "ok")
            self.assertEqual(await client.get_text("b"), "ok")
        self.assertIn(round(FAST.rate_limit_wait), sleeps)
        self.assertEqual(session.calls, ["a", "a", "b"])

    async def test_retry_on_network_error(self):
        client, session = make_client([RequestException("reset"), FakeResponse(503), FakeResponse(200, "ok")])
        async with client:
            self.assertEqual(await client.get_text("u"), "ok")
        self.assertEqual(len(session.calls), 3)

    async def test_gives_up_after_max_retries(self):
        client, session = make_client([FakeResponse(500)])
        async with client:
            self.assertIsNone(await client.get_text("u"))
        self.assertEqual(len(session.calls), FAST.max_retries)

    async def test_concurrency_limit(self):
        client, session = make_client([FakeResponse(200, "ok")])
        async with client:
            import asyncio

            await asyncio.gather(*(client.get_text(f"u{i}") for i in range(10)))
        self.assertEqual(len(session.calls), 10)
        self.assertLessEqual(session.max_active, FAST.concurrency)

    async def test_must_be_used_as_context_manager(self):
        client = AsyncHttpClient(FAST)
        with self.assertRaises(RuntimeError):
            await client.get_text("u")

    async def test_real_session_is_created_and_closed(self):
        client = AsyncHttpClient(FAST)
        async with client:
            self.assertIsNotNone(client._session)
        self.assertIsNone(client._session)


class RetryAfterTest(unittest.TestCase):
    def test_values(self):
        self.assertEqual(AsyncHttpClient.retry_after(FakeResponse(429, headers={"retry-after": "7"})), 7.0)
        self.assertIsNone(AsyncHttpClient.retry_after(FakeResponse(429)))
        self.assertIsNone(AsyncHttpClient.retry_after(FakeResponse(429, headers={"retry-after": "Wed, 21 Oct"})))
        self.assertIsNone(AsyncHttpClient.retry_after(None))


if __name__ == "__main__":
    unittest.main()
