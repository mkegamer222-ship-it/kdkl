"""Testes da ponte com a API do app, com clientes falsos (sem rede)."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tmdb.appsearch import movie_detail, resolve_tmdb, rows_from_search_payload, search_movies
from tmdb.config import Config
from tmdb.store import TmdbIndex

FIXTURES = Path(__file__).resolve().parent / "fixtures"
DETAILS_TV = json.loads((FIXTURES / "tmdb_details_tv_291507.json").read_text(encoding="utf-8"))
APP_DETAIL = json.loads((ROOT / "samples" / "04-movie-detail.json").read_text(encoding="utf-8"))


class FakeAppClient:
    def __init__(self, rows=None, detail=None):
        self.rows = rows or []
        self.detail = detail or APP_DETAIL
        self.calls = []

    def get(self, path, **query):
        self.calls.append((path, dict(query)))
        if "searchByKeyword" in path:
            return {"code": 200, "data": {"movies": self.rows}}
        return self.detail


class FakeTmdbClient:
    def __init__(self, details=None):
        self.config = Config()
        self._details = details or DETAILS_TV
        self.calls = []

    def details(self, tmdb_id, kind="movie", **kwargs):
        self.calls.append((tmdb_id, kind, kwargs))
        return self._details


class PayloadTests(unittest.TestCase):
    def test_extrai_movies(self):
        payload = {"code": 200, "data": {"movies": [{"id": 1}, {"id": 2}]}}
        self.assertEqual(len(rows_from_search_payload(payload)), 2)
        self.assertEqual(rows_from_search_payload({"data": [{"id": 3}]}), [{"id": 3}])
        self.assertEqual(rows_from_search_payload({"data": {}}), [])

    def test_search_movies_monta_query(self):
        client = FakeAppClient(rows=[{"id": 1, "title": "The Body"}])
        rows = search_movies(client, "The Body")
        self.assertEqual(rows[0]["id"], 1)
        path, query = client.calls[0]
        self.assertIn("searchByKeywordAndHighLight", path)
        self.assertEqual(query["keyword"], "The Body")
        self.assertEqual(query["contentLang"], "en-US")

    def test_movie_detail_monta_query(self):
        client = FakeAppClient()
        movie_detail(client, "10262227602414184")
        path, query = client.calls[0]
        self.assertEqual(path, "film-api/v2.1.2/movie")
        self.assertEqual(query["movieId"], "10262227602414184")


class ResolveTests(unittest.TestCase):
    def test_resolve_usa_indice_primeiro(self):
        index = TmdbIndex()
        index.add({"movieId": "10262227602414184", "tmdbId": 291507, "kind": "tv",
                   "title": "The Body", "year": 2026, "confidence": 0.99,
                   "status": "confirmed", "source": "teste"})
        tmdb_client = FakeTmdbClient()
        outcome = resolve_tmdb(291507, "tv", tmdb_client=tmdb_client,
                               app_client=FakeAppClient(), index=index)
        self.assertTrue(outcome["found"])
        self.assertEqual(outcome["source"], "index")
        self.assertEqual(outcome["link"]["movieId"], "10262227602414184")
        self.assertEqual(tmdb_client.calls, [])

    def test_resolve_pela_api_do_app(self):
        app = FakeAppClient(rows=[{"id": 10262227602414184, "title": "The Body"}])
        outcome = resolve_tmdb(291507, "tv", tmdb_client=FakeTmdbClient(), app_client=app)
        self.assertTrue(outcome["found"])
        self.assertEqual(outcome["source"], "tmdb")
        self.assertEqual(outcome["best"]["movieId"], "10262227602414184")
        self.assertEqual(outcome["best"]["status"], "confirmed")
        self.assertIsNotNone(outcome["result"])

    def test_resolve_sem_resultado(self):
        outcome = resolve_tmdb(291507, "tv", tmdb_client=FakeTmdbClient(),
                               app_client=FakeAppClient(rows=[]))
        self.assertFalse(outcome["found"])
        self.assertIsNone(outcome["result"])


if __name__ == "__main__":
    unittest.main()
