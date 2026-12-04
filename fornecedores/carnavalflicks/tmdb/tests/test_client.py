"""Testes do cliente TMDB com transporte falso (sem rede)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tmdb.client import TmdbAuthError, TmdbClient, TmdbError, TmdbNotFound
from tmdb.config import Config


def ok(payload):
    return 200, json.dumps(payload).encode("utf-8"), {"Content-Type": "application/json"}


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, headers, timeout):
        self.calls.append({"url": url, "headers": dict(headers), "timeout": timeout})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class Clock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


def make_config(tmp, **overrides):
    values = dict(api_key="chave-teste", cache_dir=Path(tmp), rate_limit=0,
                  retries=2, timeout=2.0, cache_ttl=60, details_ttl=60)
    values.update(overrides)
    return Config(**values)


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_search_tv_e_cache_em_disco(self):
        payload = {"page": 1, "results": [{"id": 291507, "name": "The Body"}]}
        transport = FakeTransport([ok(payload)])
        config = make_config(self.tmp.name)
        client = TmdbClient(config, transport=transport, clock=Clock())
        self.assertEqual(client.search_tv("The Body")[0]["id"], 291507)
        self.assertEqual(len(transport.calls), 1)
        self.assertIn("api_key=chave-teste", transport.calls[0]["url"])
        self.assertIn("/search/tv", transport.calls[0]["url"])
        self.assertTrue(list(Path(self.tmp.name).glob("*.json")))

        second = TmdbClient(config, transport=FakeTransport([]), clock=Clock())
        self.assertEqual(second.search_tv("The Body")[0]["name"], "The Body")

    def test_cache_expira(self):
        payload = {"results": []}
        transport = FakeTransport([ok(payload), ok(payload)])
        clock = Clock(0.0)
        config = make_config(self.tmp.name, cache_ttl=10)
        client = TmdbClient(config, transport=transport, clock=clock)
        client.search_tv("x")
        clock.now = 5.0
        client.search_tv("x")
        self.assertEqual(len(transport.calls), 1)
        clock.now = 100.0
        client.search_tv("x")
        self.assertEqual(len(transport.calls), 2)

    def test_404(self):
        transport = FakeTransport([(404, b"{}", {})])
        client = TmdbClient(make_config(self.tmp.name), transport=transport)
        with self.assertRaises(TmdbNotFound):
            client.details(999, "tv")

    def test_401(self):
        transport = FakeTransport([(401, b"{}", {})])
        client = TmdbClient(make_config(self.tmp.name), transport=transport)
        with self.assertRaises(TmdbAuthError):
            client.search_movies("x")

    def test_429_depois_200(self):
        payload = {"results": [{"id": 1}]}
        transport = FakeTransport([(429, b"", {"Retry-After": "0.1"}), ok(payload)])
        sleeps = []
        client = TmdbClient(make_config(self.tmp.name), transport=transport,
                            clock=Clock(), sleep=sleeps.append)
        self.assertEqual(client.search_tv("x")[0]["id"], 1)
        self.assertEqual(len(transport.calls), 2)
        self.assertEqual(sleeps, [0.5])

    def test_sem_credencial(self):
        transport = FakeTransport([])
        client = TmdbClient(Config(cache_dir=Path(self.tmp.name)), transport=transport)
        with self.assertRaises(TmdbAuthError):
            client.search_tv("x")
        self.assertEqual(transport.calls, [])

    def test_offline(self):
        client = TmdbClient(make_config(self.tmp.name, offline=True),
                            transport=FakeTransport([]))
        with self.assertRaises(TmdbError):
            client.get("/tv/1")

    def test_token_v4_usa_header(self):
        transport = FakeTransport([ok({"results": []})])
        config = make_config(self.tmp.name, api_key=None, access_token="tok")
        client = TmdbClient(config, transport=transport, clock=Clock())
        client.search_tv("x")
        headers = {k.lower(): v for k, v in transport.calls[0]["headers"].items()}
        self.assertEqual(headers["authorization"], "Bearer tok")
        self.assertNotIn("api_key", transport.calls[0]["url"])

    def test_details_usa_caminho_tv(self):
        transport = FakeTransport([ok({"id": 291507, "name": "The Body"})])
        client = TmdbClient(make_config(self.tmp.name), transport=transport, clock=Clock())
        self.assertEqual(client.details(291507, "tv")["name"], "The Body")
        self.assertIn("/tv/291507", transport.calls[0]["url"])


if __name__ == "__main__":
    unittest.main()
