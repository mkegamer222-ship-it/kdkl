"""Testes de normalização de texto/datas (sem rede)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tmdb.normalize import (
    clamp,
    normalize_text,
    normalize_title,
    overlap_score,
    parse_year,
    title_similarity,
    year_from_ms,
)


class NormalizeTests(unittest.TestCase):
    def test_normalize_text_remove_acento_e_pontuacao(self):
        self.assertEqual(normalize_text("Ação: O Filme!"), "acao o filme")
        self.assertEqual(normalize_text("  Dexter:  Resurrection "), "dexter resurrection")
        self.assertEqual(normalize_text(None), "")

    def test_normalize_title_remove_artigo_inicial(self):
        self.assertEqual(normalize_title("The Body"), "body")
        self.assertEqual(normalize_title("Os Outros"), "outros")
        # palavras que apenas começam com o artigo não são cortadas
        self.assertEqual(normalize_title("Theory of Everything"), "theory of everything")

    def test_title_similarity(self):
        self.assertEqual(title_similarity("The Body", "the body"), 1.0)
        self.assertEqual(title_similarity("Dexter: Resurrection", "Dexter Resurrection"), 1.0)
        self.assertGreater(title_similarity("The Mentalist", "Mentalist"), 0.85)
        self.assertLess(title_similarity("The Body", "Money Heist"), 0.3)
        self.assertEqual(title_similarity("", "The Body"), 0.0)
        self.assertEqual(title_similarity(None, None), 0.0)

    def test_year_from_ms(self):
        self.assertEqual(year_from_ms(1794391200000), 2026)   # 2026-11-11
        self.assertEqual(year_from_ms(1794391200), 2026)      # aceita segundos
        self.assertIsNone(year_from_ms(0))
        self.assertIsNone(year_from_ms(None))
        self.assertIsNone(year_from_ms("lixo"))

    def test_parse_year(self):
        self.assertEqual(parse_year(2026), 2026)
        self.assertEqual(parse_year("2026"), 2026)
        self.assertEqual(parse_year("2026-11-11"), 2026)
        self.assertEqual(parse_year(1794391200000), 2026)
        self.assertIsNone(parse_year("sem ano"))
        self.assertIsNone(parse_year(""))

    def test_overlap_score(self):
        self.assertEqual(overlap_score(["Drama", "Thriller"], ["Drama", "Mystery"]), 0.5)
        self.assertEqual(overlap_score(["Drama"], ["Drama", "Thriller"]), 1.0)
        self.assertIsNone(overlap_score([], ["Drama"]))
        self.assertIsNone(overlap_score(["Drama"], []))

    def test_clamp(self):
        self.assertEqual(clamp(1.4), 1.0)
        self.assertEqual(clamp(-0.2), 0.0)
        self.assertEqual(clamp(0.5), 0.5)


if __name__ == "__main__":
    unittest.main()
