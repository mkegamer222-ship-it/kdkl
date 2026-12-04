"""Testes offline dos adaptadores FastCine e Veyra."""

from __future__ import annotations

import json
import shutil
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ..config import Configuracao
from ..modelos import Referencia
from ..provedores.fastcine import ProvedorFastCine
from ..provedores.veyra import ProvedorVeyra


def _iniciar_servidor(rotas: dict[str, tuple[int, object]]):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - assinatura do http.server
            caminho = self.path.split("?", 1)[0]
            status, corpo = rotas.get(caminho, (404, {"erro": "rota nao encontrada"}))
            bruto = json.dumps(corpo, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(bruto)))
            self.end_headers()
            self.wfile.write(bruto)

        def log_message(self, *args):  # noqa: D401 - silencia o servidor de teste
            return

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=servidor.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{servidor.server_address[1]}"
    return servidor, thread, base


class _GrafoFalso:
    def __init__(self, titulo: str, ano: int):
        self.titulo = titulo
        self.ano = ano

    def obter(self, tmdb_id, tipo):
        return {"titulo": self.titulo, "ano": self.ano}


class TestFastCineOffline(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fastcine-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.rotas = {
            "/health": (200, {"ok": True, "version": "0.3.0"}),
            "/c/teste/catalog/movie/fc_busca/search=Matrix.json": (200, {"metas": [
                {"id": "fc:vod_matrix_1999", "type": "movie", "name": "Matrix", "releaseInfo": "1999", "poster": "p1", "description": "Realidade simulada."},
                {"id": "fc:vod_matrix_1973", "type": "movie", "name": "Matrix", "releaseInfo": "1973", "poster": "p2"},
            ]}),
            "/c/teste/catalog/movie/fc_busca/search=matrix.json": (200, {"metas": [
                {"id": "fc:vod_matrix_1999", "type": "movie", "name": "Matrix", "releaseInfo": "1999", "poster": "p1", "description": "Realidade simulada."},
                {"id": "fc:vod_matrix_1973", "type": "movie", "name": "Matrix", "releaseInfo": "1973", "poster": "p2"},
            ]}),
            "/c/teste/catalog/series/fc_busca/search=matrix.json": (200, {"metas": []}),
            "/c/teste/meta/movie/fc:vod_matrix_1999.json": (200, {"meta": {
                "id": "fc:vod_matrix_1999", "type": "movie", "name": "Matrix", "releaseInfo": "1999",
                "description": "Realidade simulada.", "imdbRating": "8.7", "genres": ["Ação"],
                "runtime": "136 min", "cast": ["Keanu Reeves"], "director": ["Lana Wachowski"],
            }}),
            "/c/teste/meta/series/fc:ser_lost.json": (200, {"meta": {
                "id": "fc:ser_lost", "type": "series", "name": "Lost", "releaseInfo": "2004–2010",
                "description": "Sobreviventes em uma ilha.", "videos": [
                    {"id": "fc:ser_lost:1:1", "season": 1, "episode": 1, "title": "Piloto"},
                    {"id": "fc:ser_lost:1:2", "season": 1, "episode": 2, "title": "Tabula Rasa"},
                    {"id": "fc:ser_lost:2:1", "season": 2, "episode": 1, "title": "Man of Science"},
                ],
            }}),
            "/c/teste/stream/movie/fc:vod_matrix_1999.json": (200, {"streams": [
                {"name": "FastCine\nFull HD", "title": "Dublado · Full HD\nFonte 1", "url": "https://cdn.exemplo/1080.mp4", "behaviorHints": {"bingeGroup": "fc-matrix-dub"}},
                {"name": "FastCine\n4K", "title": "Legendado · 4K HDR\nFonte 2", "url": "https://cdn.exemplo/2160.mp4", "behaviorHints": {}},
            ]}),
            "/c/teste/stream/series/fc:ser_lost:1:1.json": (200, {"streams": [
                {"name": "FastCine\nFull HD", "title": "Dublado · Full HD\nFonte 1", "url": "https://cdn.exemplo/ep1.mp4"},
            ]}),
        }
        self.servidor, self.thread, self.base = _iniciar_servidor(self.rotas)
        def parar():
            self.servidor.shutdown()
            self.thread.join(2)
            self.servidor.server_close()

        self.addCleanup(parar)
        self.config = Configuracao(
            raiz=self.tmp, dados=self.tmp / "dados", fornecedores=self.tmp / "fornecedores",
            timeout_rede=3.0, fastcine_host=self.base, fastcine_chave="teste",
        )
        self.provedor = ProvedorFastCine(self.config, _GrafoFalso("Matrix", 1999))

    def test_busca_detalhe_e_playback(self):
        itens = self.provedor.buscar("matrix")
        self.assertEqual(len(itens), 2)
        self.assertEqual(itens[0].ref.id, "fc:vod_matrix_1999")
        titulo = self.provedor.detalhar(itens[0].ref)
        self.assertEqual(titulo.ano, 1999)
        self.assertEqual(titulo.duracao_min, 136)
        reproducao = self.provedor.reproduzir(itens[0].ref)
        self.assertEqual([f.qualidade for f in reproducao.faixas], [1080, 2160])
        self.assertEqual(reproducao.faixas[0].audios[0]["tipo"], "dublado")
        self.assertEqual(reproducao.faixas[1].extras["fonte"], "Fonte 2")

    def test_serie_episodios_e_id_de_playback(self):
        ref = Referencia("fastcine", "fc:ser_lost", tipo="tv", temporada=1)
        titulo = self.provedor.detalhar(ref)
        self.assertEqual(titulo.titulo, "Lost")
        self.assertEqual(titulo.ano, 2004)
        self.assertEqual(titulo.temporadas, [1, 2])
        self.assertEqual([ep.numero for ep in titulo.episodios], [1, 2])
        reproducao = self.provedor.reproduzir(ref, temporada=1, episodio=1)
        self.assertEqual(len(reproducao.faixas), 1)
        self.assertIn("fc:ser_lost:1:1", reproducao.extras["id_nativo"])

    def test_saude_e_resolvedor_tmdb(self):
        self.assertTrue(self.provedor.saude()["ok"])
        ref = self.provedor.resolver_tmdb(603, "movie")
        self.assertIsNotNone(ref)
        self.assertEqual(ref.id, "fc:vod_matrix_1999")


class TestVeyraOffline(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="veyra-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        prefixo = "/auto~teste"
        self.rotas = {
            "/status": (200, {"configurado": True, "carregado": True, "total_filmes": 10, "total_series": 2, "fontes_ok": 9, "fontes_total": 11}),
            f"{prefixo}/catalog/movie/veyra_filmes_populares.json": (200, {"metas": [
                {"id": "veyra:6:m:603", "type": "movie", "name": "Matrix", "releaseInfo": "1999", "poster": "p1"},
                {"id": "veyra:6:m:604", "type": "movie", "name": "Outro Filme", "releaseInfo": "2020", "poster": "p2"},
            ]}),
            f"{prefixo}/catalog/movie/veyra_filmes_recentes.json": (200, {"metas": []}),
            f"{prefixo}/catalog/series/veyra_series_populares.json": (200, {"metas": [
                {"id": "veyra:6:s:1", "type": "series", "name": "Lost", "releaseInfo": "2004", "poster": "p3"},
            ]}),
            f"{prefixo}/catalog/series/veyra_series_recentes.json": (200, {"metas": []}),
            f"{prefixo}/meta/movie/veyra:6:m:603.json": (200, {"meta": {
                "id": "veyra:6:m:603", "type": "movie", "name": "Matrix", "releaseInfo": "1999",
                "description": "Realidade simulada.", "genres": ["Ação"], "runtime": "136 min",
            }}),
            f"{prefixo}/meta/series/veyra:6:s:1.json": (200, {"meta": {
                "id": "veyra:6:s:1", "type": "series", "name": "Lost", "releaseInfo": "2004",
                "videos": [
                    {"id": "veyra:6:s:1:1:1", "season": 1, "episode": 1, "title": "Piloto"},
                    {"id": "veyra:6:s:1:1:2", "season": 1, "episode": 2, "title": "Tabula Rasa"},
                ],
            }}),
            f"{prefixo}/stream/movie/tmdb:603.json": (200, {"streams": [
                {"name": "Veyra 1080p", "description": "Matrix\n🌐 Veyra\n⚡ SmartSource: 86/100\n🇧🇷 Dublado\n💾 781 MB", "url": "https://veyra.exemplo/movie/603.2.0.mp4.1796486525.assinatura", "behaviorHints": {"notWebReady": False}},
                {"name": "Veyra 720p", "description": "Matrix\n🌐 BlackBR\n🇺🇸 Legendado\n💾 500 MB", "url": "https://veyra.exemplo/movie/603.6.0.mp4.1796486525.assinatura", "behaviorHints": {"notWebReady": True}},
            ]}),
            f"{prefixo}/stream/series/veyra:6:s:1:1:1.json": (200, {"streams": [
                {"name": "Veyra 720p", "description": "Lost S01E01\n🌐 Veyra", "url": "https://veyra.exemplo/series/1.2.0.mp4.1796486525.assinatura", "behaviorHints": {"notWebReady": True}},
            ]}),
        }
        self.servidor, self.thread, self.base = _iniciar_servidor(self.rotas)
        def parar():
            self.servidor.shutdown()
            self.thread.join(2)
            self.servidor.server_close()

        self.addCleanup(parar)
        self.config = Configuracao(
            raiz=self.tmp, dados=self.tmp / "dados", fornecedores=self.tmp / "fornecedores",
            timeout_rede=3.0, veyra_base=self.base, veyra_chave="teste",
            veyra_config="auto", veyra_paginas=1, veyra_cache_ttl=3600,
        )
        self.provedor = ProvedorVeyra(self.config, None)

    def test_busca_indexada_e_cache(self):
        itens = self.provedor.buscar("matrix")
        self.assertEqual(len(itens), 1)
        self.assertEqual(itens[0].ref.id, "veyra:6:m:603")
        self.assertTrue(list((self.tmp / "dados" / "cache").glob("veyra_catalogo_*.json")))
        self.assertEqual(self.provedor.buscar("outro")[0].titulo, "Outro Filme")
        series = self.provedor.buscar("lost")
        self.assertEqual(len(series), 1)
        self.assertEqual(series[0].tipo, "tv")

    def test_detalhe_e_playback_com_metadados_do_stream(self):
        titulo = self.provedor.detalhar(Referencia("veyra", "veyra:6:m:603", tipo="movie"))
        self.assertEqual(titulo.ano, 1999)
        reproducao = self.provedor.reproduzir(Referencia("veyra", "tmdb:603", tipo="movie"))
        self.assertEqual(len(reproducao.faixas), 2)
        primeira = reproducao.faixas[0]
        self.assertEqual(primeira.qualidade, 1080)
        self.assertEqual(primeira.audios[0]["tipo"], "dublado")
        self.assertEqual(primeira.tamanho_bytes, 781 * 1024 * 1024)
        self.assertEqual(primeira.expira_em, 1796486525.0)
        self.assertEqual(primeira.extras["fonte"], "Veyra")

    def test_serie_e_resolvedor_tmdb(self):
        ref = Referencia("veyra", "veyra:6:s:1", tipo="tv", temporada=1)
        titulo = self.provedor.detalhar(ref)
        self.assertEqual([ep.numero for ep in titulo.episodios], [1, 2])
        reproducao = self.provedor.reproduzir(ref, temporada=1, episodio=1)
        self.assertEqual(reproducao.extras["id_nativo"], "veyra:6:s:1:1:1")
        direto = self.provedor.resolver_tmdb(603, "movie")
        self.assertEqual(direto.id, "tmdb:603")
        self.assertTrue(self.provedor.saude()["ok"])


if __name__ == "__main__":
    unittest.main()
