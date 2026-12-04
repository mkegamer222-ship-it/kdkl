"""Testes de fumaça da CLI (sem rede, índice temporário)."""
import csv
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tmdb import cli

SEED = ROOT / "tmdb" / "data" / "tmdb_index.json"
DETAIL = ROOT / "samples" / "04-movie-detail.json"
MOVIE_ID = "10262227602414184"


def run(*argv):
    stdout, stderr = io.StringIO(), io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        code = cli.main(list(argv))
    return code, stdout.getvalue(), stderr.getvalue()


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.index = Path(self.tmp.name) / "index.json"

    def test_stats_do_indice_real(self):
        code, out, _ = run("stats", "--index", str(SEED))
        self.assertEqual(code, 0)
        self.assertIn("vínculos: 9", out)

    def test_lookup_encontrado_e_ausente(self):
        code, out, _ = run("lookup", "291507", "--kind", "tv", "--index", str(SEED))
        self.assertEqual(code, 0)
        self.assertIn(MOVIE_ID, out)
        code, out, _ = run("lookup", "999999", "--kind", "tv", "--index", str(SEED))
        self.assertEqual(code, 1)
        self.assertIn("sem vínculo", out)

    def test_link_lookup_verify_unlink(self):
        code, _, err = run("link", MOVIE_ID, "291507", "--kind", "tv",
                           "--detail", str(DETAIL), "--index", str(self.index))
        self.assertEqual(code, 0, err)
        self.assertTrue(self.index.exists())

        code, out, _ = run("lookup", "291507", "--kind", "tv", "--index", str(self.index), "--json")
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["link"]["title"], "The Body")
        self.assertEqual(payload["link"]["year"], 2026)
        self.assertEqual(payload["link"]["status"], "confirmed")

        code, out, _ = run("verify", "--index", str(self.index))
        self.assertEqual(code, 0, out)

        code, out, _ = run("unlink", MOVIE_ID, "--all", "--index", str(self.index))
        self.assertEqual(code, 0, out)
        code, _, _ = run("lookup", "291507", "--kind", "tv", "--index", str(self.index))
        self.assertEqual(code, 1)

    def test_link_dry_run_nao_grava(self):
        code, out, _ = run("link", MOVIE_ID, "291507", "--kind", "tv",
                           "--dry-run", "--index", str(self.index))
        self.assertEqual(code, 0)
        self.assertIn("simulação", out)
        self.assertFalse(self.index.exists())

    def test_link_exige_kind(self):
        code, _, err = run("link", MOVIE_ID, "291507", "--index", str(self.index))
        self.assertEqual(code, 1)
        self.assertIn("--kind", err)

    def test_link_movie_id_invalido(self):
        code, _, err = run("link", "abc", "291507", "--kind", "tv",
                           "--index", str(self.index))
        self.assertEqual(code, 1)
        self.assertIn("movieId inválido", err)

    def test_export_csv(self):
        out = Path(self.tmp.name) / "export.csv"
        code, _, err = run("export", "--out", str(out), "--index", str(SEED))
        self.assertEqual(code, 0, err)
        with out.open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 9)
        self.assertIn("tmdbId", rows[0])

    def test_export_json(self):
        out = Path(self.tmp.name) / "export.json"
        code, _, err = run("export", "--out", str(out), "--format", "json",
                           "--index", str(SEED))
        self.assertEqual(code, 0, err)
        payload = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(payload["schema"], "carnavalflicks.tmdb.index/v1")

    def test_match_offline_falha_com_mensagem(self):
        code, _, err = run("match", str(DETAIL), "--offline", "--index", str(self.index))
        self.assertEqual(code, 1)
        self.assertIn("offline", err)

    def test_verify_indice_inexistente(self):
        code, _, err = run("verify", "--index", str(self.index))
        self.assertEqual(code, 1)
        self.assertIn("não encontrado", err)


if __name__ == "__main__":
    unittest.main()
