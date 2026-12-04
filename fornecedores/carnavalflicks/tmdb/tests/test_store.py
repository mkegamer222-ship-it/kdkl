"""Testes do índice local (persistência, unicidade, validação)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tmdb.store import (
    SCHEMA,
    IndexValidationError,
    LinkConflict,
    LinkValidationError,
    TmdbIndex,
    entity_key,
    kind_for,
    normalize_link,
)

SEED = ROOT / "tmdb" / "data" / "tmdb_index.json"


def make_link(**overrides):
    link = {
        "movieId": "10262227602414184",
        "tmdbId": 291507,
        "kind": "tv",
        "title": "The Body",
        "year": 2026,
        "confidence": 0.98,
        "status": "confirmed",
        "source": "test",
    }
    link.update(overrides)
    return link


class NormalizeLinkTests(unittest.TestCase):
    def test_aceita_vinculo_completo(self):
        entry = normalize_link(make_link())
        self.assertEqual(entry["movieId"], "10262227602414184")
        self.assertEqual(entry["tmdbId"], 291507)
        self.assertIsNone(entry["season"])
        self.assertTrue(entry["updatedAt"].endswith("Z"))

    def test_rejeita_campos_invalidos(self):
        with self.assertRaises(LinkValidationError):
            normalize_link(make_link(movieId="abc"))
        with self.assertRaises(LinkValidationError):
            normalize_link(make_link(tmdbId=0))
        with self.assertRaises(LinkValidationError):
            normalize_link(make_link(kind="filme"))
        with self.assertRaises(LinkValidationError):
            normalize_link(make_link(status="talvez"))
        with self.assertRaises(LinkValidationError):
            normalize_link(make_link(confidence=1.5))
        with self.assertRaises(LinkValidationError):
            normalize_link(make_link(imdbId="tt12"))

    def test_kind_e_temporada_coerentes(self):
        with self.assertRaises(LinkValidationError):
            normalize_link(make_link(kind="tv", season=1))
        with self.assertRaises(LinkValidationError):
            normalize_link(make_link(kind="tv_season"))
        with self.assertRaises(LinkValidationError):
            normalize_link(make_link(kind="tv_episode", season=1))
        entry = normalize_link(make_link(kind="tv_episode", season=1, episode=2))
        self.assertEqual(entity_key(entry["kind"], entry["tmdbId"], 1, 2), "tv:291507:s1e2")
        self.assertEqual(kind_for("tv", 1, 2), "tv_episode")
        self.assertEqual(kind_for("tv", 1), "tv_season")
        self.assertEqual(kind_for("movie"), "movie")


class TmdbIndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "index.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_busca_direta_e_reversa(self):
        index = TmdbIndex(self.path)
        index.add(make_link())
        self.assertEqual(len(index.by_movie("10262227602414184")), 1)
        self.assertEqual(index.resolved(291507, "tv")["movieId"], "10262227602414184")
        self.assertIsNone(index.resolved(291507, "movie"))

    def test_save_load_roundtrip(self):
        index = TmdbIndex(self.path, metadata={"notes": "teste"})
        index.add(make_link())
        index.save()
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(raw["schema"], SCHEMA)
        self.assertEqual(len(raw["links"]), 1)

        reloaded = TmdbIndex.load(self.path)
        self.assertEqual(reloaded.metadata["notes"], "teste")
        self.assertEqual(reloaded.resolved(291507, "tv")["title"], "The Body")

    def test_arquivo_ausente_com_missing_ok(self):
        index = TmdbIndex.load(self.path, missing_ok=True)
        self.assertEqual(index.links, [])
        with self.assertRaises(FileNotFoundError):
            TmdbIndex.load(self.path)

    def test_conflito_movie_kind(self):
        index = TmdbIndex()
        index.add(make_link())
        with self.assertRaises(LinkConflict):
            index.add(make_link(tmdbId=999), replace=False)
        index.add(make_link(tmdbId=999), replace=True)
        self.assertEqual(index.resolved(291507, "tv"), None)
        self.assertEqual(index.resolved(999, "tv")["movieId"], "10262227602414184")

    def test_conflito_entidade_e_force(self):
        index = TmdbIndex()
        index.add(make_link())
        with self.assertRaises(LinkConflict):
            index.add(make_link(movieId="7539010541666304"))
        index.add(make_link(movieId="7539010541666304"), force=True)
        self.assertEqual(index.resolved(291507, "tv")["movieId"], "7539010541666304")
        self.assertEqual(index.by_movie("10262227602414184"), [])

    def test_rejected_nao_resolve(self):
        index = TmdbIndex()
        index.add(make_link(status="rejected"))
        self.assertIsNone(index.resolved(291507, "tv"))
        self.assertIsNone(index.best_for_movie("10262227602414184"))
        self.assertEqual(len(index.by_tmdb(291507, "tv")), 1)

    def test_remove_com_filtros(self):
        index = TmdbIndex()
        index.add(make_link())
        index.add(make_link(kind="tv_season", season=1, tmdbId=291507))
        self.assertEqual(index.remove("10262227602414184", kind="tv"), 1)
        self.assertEqual(len(index.by_movie("10262227602414184")), 1)
        self.assertEqual(index.remove("10262227602414184", remove_all=True), 1)
        self.assertEqual(index.links, [])

    def test_validate_detecta_duplicata(self):
        data = {
            "schema": SCHEMA,
            "links": [make_link(), make_link()],
        }
        index = TmdbIndex.from_dict(data, strict=False)
        problems = index.validate()
        self.assertTrue(any("duplicado" in p for p in problems), problems)
        with self.assertRaises(IndexValidationError):
            TmdbIndex.from_dict(data)

    def test_validate_schema_errado(self):
        with self.assertRaises(IndexValidationError):
            TmdbIndex.from_dict({"schema": "outra/coisa", "links": []})

    def test_seed_real_carrega_e_valida(self):
        index = TmdbIndex.load(SEED)
        self.assertGreaterEqual(len(index.links), 9)
        self.assertEqual(index.validate(), [])
        clubs = index.resolved(291507, "tv")
        self.assertEqual(clubs["movieId"], "10262227602414184")

    def test_export_rows_ordenadas(self):
        index = TmdbIndex.load(SEED)
        rows = index.export_rows()
        self.assertEqual(len(rows), len(index.links))
        ids = [int(row["movieId"]) for row in rows]
        self.assertEqual(ids, sorted(ids))
        self.assertIn("confidence", rows[0])


if __name__ == "__main__":
    unittest.main()
