"""Testes de áudio, comparação e resolução direta por TMDB."""

from __future__ import annotations

import unittest

from ..erros import ErroProvedor
from ..modelos import Referencia
from ..registro import Registro
from .fakes import CATALOGO_MATRIX, ProvedorFake, config_teste
from .test_fusao import BaseFusao


class TestComparadorEAudio(BaseFusao):
    def test_comparador_agrupa_fontes(self):
        dados = self.registro.comparador.comparar(603, "movie", verificar=False)
        self.assertEqual(dados["total_fontes"], 3)
        nomes = {fonte["provedor"] for fonte in dados["fontes"]}
        self.assertEqual(nomes, {"alfa", "beta", "gama"})
        self.assertTrue(all("qualidades" in fonte for fonte in dados["fontes"]))
        self.assertIsNotNone(dados["recomendada"])

    def test_ordem_de_audio_muda_o_ranking(self):
        self.alfa.catalogo["a1"]["audios"] = {
            "http://falso.invalido/alfa/matrix-1080.m3u8": "legendado",
            "http://falso.invalido/alfa/matrix-720.m3u8": "legendado",
        }
        self.beta.catalogo["b1"]["audios"] = {
            "http://falso.invalido/beta/matrix-2160.mp4": "dublado",
        }
        self.registro.preferencias.atualizar({
            "qualidade": [1080, 2160],
            "audio": ["legendado", "dublado"],
        })
        dados = self.registro.reproducao.tocar(603, "movie", verificar=False)
        self.assertEqual(dados["recomendada"]["provedor"], "alfa")
        self.assertEqual(dados["recomendada"]["audio_principal"], "legendado")
        self.assertEqual(dados["preferencias"]["qualidade"][0], 1080)

    def test_filtro_de_audio_obrigatorio(self):
        self.registro.preferencias.atualizar({
            "audio": ["nacional"],
            "exigir_audio": True,
        })
        with self.assertRaises(ErroProvedor):
            self.registro.reproducao.tocar(603, "movie", verificar=False)


class _Direto(ProvedorFake):
    resolver_tmdb_direto = True

    def resolver_tmdb(self, tmdb_id, tipo, temporada=None, episodio=None):
        return Referencia(
            self.nome, f"tmdb:{int(tmdb_id)}", tipo=tipo,
            temporada=temporada, episodio=episodio,
        )


class TestResolucaoDireta(unittest.TestCase):
    def setUp(self):
        import shutil
        import tempfile
        from pathlib import Path

        self.tmp = Path(tempfile.mkdtemp(prefix="direto-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.config = config_teste(self.tmp)
        catalogo = dict(CATALOGO_MATRIX)
        catalogo["id"] = "tmdb:999"
        catalogo["titulo"] = "Direto"
        self.direto = _Direto(self.config, None, "delta", [catalogo])
        self.registro = Registro(self.config, provedores={"delta": self.direto})
        self.direto.grafo = self.registro.grafo

    def test_tocar_sem_vinculo_usa_resolucao_direta(self):
        dados = self.registro.reproducao.tocar(999, "movie", verificar=False)
        self.assertEqual(dados["fontes"], ["delta"])
        self.assertEqual(dados["titulo"], "Direto")
        self.assertEqual(dados["faixas"][0]["provedor"], "delta")

    def test_titulo_sem_vinculo_usa_resolucao_direta(self):
        dados = self.registro.titulos.detalhar(999, "movie", incluir_tmdb=False)
        self.assertEqual(dados["titulo"], "Direto")
        self.assertIn("delta", dados["disponivel_em"])
