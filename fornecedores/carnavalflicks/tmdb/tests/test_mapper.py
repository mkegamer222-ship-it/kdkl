"""Testes de casamento app <-> TMDB (offline, com fixtures)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tmdb.config import Config
from tmdb.mapper import (
    TmdbMatcher,
    app_meta_from_detail,
    app_meta_from_search_row,
    country_overlap,
    rank_candidates,
    score_candidate,
    tmdb_candidate,
)
from tmdb.normalize import normalize_text
from tmdb.store import TmdbIndex

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SEARCH_TV = json.loads((FIXTURES / "tmdb_search_tv_the_body.json").read_text(encoding="utf-8"))
SEARCH_MOVIE = json.loads((FIXTURES / "tmdb_search_movie.json").read_text(encoding="utf-8"))
DETAILS_TV = json.loads((FIXTURES / "tmdb_details_tv_291507.json").read_text(encoding="utf-8"))
MOVIE_ROW = json.loads((FIXTURES / "app_detail_movie_row.json").read_text(encoding="utf-8"))
APP_DETAIL = json.loads((ROOT / "samples" / "04-movie-detail.json").read_text(encoding="utf-8"))


def tv_candidates():
    return [tmdb_candidate(raw, "tv") for raw in SEARCH_TV["results"]]


class AppMetaTests(unittest.TestCase):
    def test_detalhe_real_vira_meta(self):
        meta = app_meta_from_detail(APP_DETAIL)
        self.assertEqual(meta["movieId"], "10262227602414184")
        self.assertEqual(meta["title"], "The Body")
        self.assertEqual(meta["kind"], "tv")
        self.assertEqual(meta["year"], 2026)
        self.assertIn("Drama", meta["tags"])
        self.assertIn("United States", meta["countries"])

    def test_envelope_com_data(self):
        meta = app_meta_from_detail(MOVIE_ROW)
        self.assertEqual(meta["movieId"], "10298522514765460")
        self.assertEqual(meta["kind"], "movie")
        self.assertEqual(meta["year"], 2026)

    def test_linha_de_busca_simples(self):
        meta = app_meta_from_search_row({"id": 10262227602414184, "title": "The Body"})
        self.assertEqual(meta["movieId"], "10262227602414184")
        self.assertEqual(meta["title"], "The Body")
        self.assertIsNone(meta["year"])


class CandidateTests(unittest.TestCase):
    def test_candidato_tv(self):
        candidate = tv_candidates()[0]
        self.assertEqual(candidate["tmdbId"], 291507)
        self.assertEqual(candidate["kind"], "tv")
        self.assertEqual(candidate["year"], 2026)
        self.assertEqual(candidate["genres"], ["Drama", "Mystery"])
        self.assertEqual(candidate["countries"], ["United States"])
        self.assertIn("US", candidate["countryCodes"])

    def test_candidato_movie_usa_original_title(self):
        candidate = tmdb_candidate(SEARCH_MOVIE["results"][0], "movie")
        self.assertEqual(candidate["tmdbId"], 1664682)
        self.assertEqual(candidate["year"], 2026)
        self.assertEqual(candidate["genres"], ["Documentary"])
        self.assertEqual(candidate["countries"], ["Brazil"])

    def test_pais_por_codigo(self):
        candidate = {"countries": [], "countryCodes": ["US"]}
        self.assertEqual(country_overlap(["United States"], candidate), 1.0)
        self.assertIsNone(country_overlap([], candidate))


class ScoreTests(unittest.TestCase):
    def test_titulo_e_ano_exatos(self):
        meta = app_meta_from_detail(APP_DETAIL)
        result = score_candidate(meta, tv_candidates()[0])
        self.assertEqual(result["titleScore"], 1.0)
        self.assertEqual(result["yearDelta"], 0)
        self.assertGreaterEqual(result["score"], 0.9)
        self.assertTrue(result["exactTitle"])
        self.assertTrue(result["reasons"])

    def test_ano_errado_reduz_score(self):
        meta = app_meta_from_detail(APP_DETAIL)
        wrong = dict(tv_candidates()[0], year=2019)
        result = score_candidate(meta, wrong)
        self.assertEqual(result["yearDelta"], -7)
        self.assertLess(result["score"], 0.9)

    def test_titulo_diferente_limita_score(self):
        meta = app_meta_from_detail(APP_DETAIL)
        result = score_candidate(meta, tmdb_candidate(SEARCH_MOVIE["results"][1], "movie"))
        self.assertLessEqual(result["score"], 0.45)

    def test_sem_ano_nos_dois_lados_pesa_so_titulo(self):
        meta = {"movieId": "1", "title": "The Body", "originalTitle": None,
                "kind": "tv", "year": None, "countries": [], "tags": []}
        candidate = dict(tv_candidates()[0], year=None)
        result = score_candidate(meta, candidate)
        self.assertEqual(result["titleScore"], 1.0)
        self.assertIsNone(result["yearScore"])

    def test_rank_escolhe_o_candidato_certo(self):
        meta = app_meta_from_detail(APP_DETAIL)
        ranked = rank_candidates(meta, tv_candidates())
        self.assertEqual(ranked[0]["candidate"]["tmdbId"], 291507)
        self.assertEqual(len(ranked), 3)


class MatcherTests(unittest.TestCase):
    def setUp(self):
        self.meta = app_meta_from_detail(APP_DETAIL)
        self.matcher = TmdbMatcher(index=TmdbIndex(), config=Config())

    def test_match_confirmado(self):
        result = self.matcher.match(self.meta, candidates=tv_candidates())
        self.assertEqual(result.status, "confirmed")
        self.assertFalse(result.ambiguous)
        self.assertEqual(result.tmdb_id, 291507)

    def test_match_ambiguo_vira_probable(self):
        first = dict(tv_candidates()[0])
        clone = dict(first, tmdbId=999999)
        result = self.matcher.match(self.meta, candidates=[first, clone])
        self.assertTrue(result.ambiguous)
        self.assertEqual(result.status, "probable")

    def test_sem_candidatos(self):
        result = self.matcher.match(self.meta, candidates=[])
        self.assertEqual(result.status, "pending")
        self.assertIsNone(result.best)
        self.assertIsNone(result.tmdb_id)

    def test_score_mediano_vira_probable(self):
        wrong_year = dict(tv_candidates()[0], year=2019)
        result = self.matcher.match(self.meta, candidates=[wrong_year])
        self.assertEqual(result.status, "probable")
        self.assertLess(result.score, 0.9)

    def test_limiar_acima_do_score_vira_pending(self):
        result = self.matcher.match(self.meta, candidates=tv_candidates(), threshold=0.95)
        self.assertEqual(result.status, "pending")

    def test_as_dict(self):
        result = self.matcher.match(self.meta, candidates=tv_candidates())
        payload = result.as_dict()
        self.assertEqual(payload["movieId"], "10262227602414184")
        self.assertEqual(payload["tmdbId"], 291507)
        self.assertIn("reasons", payload)

    def test_apply_grava_no_indice(self):
        result = self.matcher.match(self.meta, candidates=tv_candidates())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "index.json"
            index = TmdbIndex(path)
            saved = self.matcher.apply(result, index=index)
            self.assertIsNotNone(saved)
            self.assertEqual(saved["status"], "confirmed")
            self.assertTrue(path.exists())
            self.assertEqual(index.resolved(291507, "tv")["movieId"], "10262227602414184")

    def test_apply_pending_nao_grava_por_padrao(self):
        pending = self.matcher.match(self.meta, candidates=[])
        with tempfile.TemporaryDirectory() as tmp:
            index = TmdbIndex(Path(tmp) / "index.json")
            self.assertIsNone(self.matcher.apply(pending, index=index))
            self.assertEqual(index.links, [])


if __name__ == "__main__":
    unittest.main()
