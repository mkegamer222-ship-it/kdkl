"""Testes offline do adaptador FenixFlix (catálogo, meta e streams)."""

from __future__ import annotations

import shutil
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from .. import compat
from ..provedores.fenix import ProvedorFenix
from .fakes import config_teste


class _FakeFenix:
    def catalog(self, type_, catalog_id, **kwargs):
        if type_ == "movie":
            return {"status": 200, "body": {"metas": [
                {"id": "tt0133093", "type": "movie", "name": "Matrix", "poster": ""},
            ]}}
        return {"status": 200, "body": {"metas": [
            {"id": "tmdb:1622", "type": "series", "name": "Lost", "poster": ""},
        ]}}

    def meta(self, type_, media_id):
        if type_ == "series":
            return {"status": 200, "body": {"meta": {
                "id": "tmdb:1622", "type": "series", "name": "Lost",
                "releaseInfo": "2004–2010", "description": "Sobreviventes em uma ilha.",
                "imdbRating": "8.3", "genres": ["Drama", "Mistério"],
                "videos": [
                    {"id": "tmdb:1622:1:1", "season": 1, "episode": 1, "name": "Piloto"},
                    {"id": "tmdb:1622:1:2", "season": 1, "episode": 2, "name": "Tabula Rasa"},
                ],
            }}}
        return {"status": 200, "body": {"meta": {
            "id": "tt0133093", "type": "movie", "name": "Matrix",
            "releaseInfo": "1999", "description": "Realidade simulada.",
            "imdbRating": "8.7", "runtime": "136 min", "genres": ["Ação"],
        }}}

    def streams(self, type_, media_id):
        return {"status": 200, "body": {"streams": [
            {
                "url": "https://cdn.exemplo/1080.mp4",
                "title": "Matrix\nT01 EP01\n🇧🇷 Dublado\n🦡",
                "behaviorHints": {"filename": "Matrix.1080p.mp4"},
            },
            {
                "url": "https://cdn.exemplo/720.mp4",
                "title": "Matrix\nT01 EP01\n🇺🇸 Legendado\n🌪",
                "behaviorHints": {"filename": "Matrix.720p.mp4"},
            },
        ]}}

    def _get(self, caminho):
        return 200, {}, b'{"ok": true}'


class TestFenixOffline(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fenix-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.config = config_teste(self.tmp)
        self.provedor = ProvedorFenix(self.config, None)
        self.provedor._cliente = _FakeFenix()

    def test_catalogo_e_busca(self):
        itens = self.provedor.buscar("matrix")
        self.assertEqual(len(itens), 1)
        self.assertEqual(itens[0].ref.id, "tt0133093")
        self.assertTrue((self.tmp / "dados" / "cache" / "fenixflix_catalogo.json").exists())

    def test_detalhar_serie_com_episodios(self):
        from ..modelos import Referencia
        titulo = self.provedor.detalhar(Referencia("fenixflix", "tmdb:1622", tipo="tv", temporada=1))
        self.assertEqual(titulo.titulo, "Lost")
        self.assertEqual(titulo.ano, 2004)
        self.assertEqual(len(titulo.episodios), 2)
        self.assertEqual(titulo.episodios[0].numero, 1)
        self.assertEqual(titulo.episodios[0].ref.id, "tmdb:1622:1:1")

    def test_reproduzir_com_qualidade_e_audio(self):
        from ..modelos import Referencia
        reproducao = self.provedor.reproduzir(
            Referencia("fenixflix", "tmdb:1622", tipo="tv"),
            temporada=1, episodio=1,
        )
        self.assertEqual(len(reproducao.faixas), 2)
        self.assertEqual(reproducao.faixas[0].qualidade, 1080)
        self.assertEqual(reproducao.faixas[0].audios[0]["tipo"], "dublado")
        self.assertEqual(reproducao.faixas[1].qualidade, 720)
        self.assertEqual(reproducao.faixas[1].audios[0]["tipo"], "legendado")

    def test_resolucao_direta_tmdb(self):
        ref = self.provedor.resolver_tmdb(603, "movie")
        self.assertEqual(ref.id, "tmdb:603")
        self.assertEqual(ref.provedor, "fenixflix")

    def test_cliente_fenix_repete_erro_transitorio_de_tls_uma_vez(self):
        modulo = compat.importar("fenixflix")
        cliente = modulo.FenixClient(min_delay=0, retries=1, timeout=1)
        falha = urllib.error.URLError("TLS/SSL connection closed (EOF)")
        with (
            mock.patch.object(modulo, "_request", side_effect=[falha, (200, {}, b"{}")]) as request,
            mock.patch.object(modulo.time, "sleep"),
        ):
            status, headers, body = cliente._get("/meta/movie/tmdb:550.json")
        self.assertEqual((status, headers, body), (200, {}, b"{}"))
        self.assertEqual(request.call_count, 2)

    def test_saude(self):
        saude = self.provedor.saude()
        self.assertTrue(saude["ok"])
        self.assertTrue(saude["detalhe"]["ok"])
