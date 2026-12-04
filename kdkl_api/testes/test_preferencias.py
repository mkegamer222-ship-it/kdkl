"""Testes de preferências, favoritos e comparador (sem rede)."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from ..erros import ErroNaoEncontrado, ErroValidacao
from ..favoritos import Favoritos
from ..preferencias import Preferencias
from .fakes import config_teste


class BasePreferencias:
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="prefs-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.config = config_teste(self.tmp)


class TestPreferencias(BasePreferencias, unittest.TestCase):
    def test_persistencia_e_redefinir(self):
        prefs = Preferencias(self.config)
        dados = prefs.atualizar({
            "qualidade": [1080, 2160],
            "audio": ["legendado", "dublado"],
            "exigir_audio": True,
        })
        self.assertEqual(dados["qualidade"], [1080, 2160])
        outra = Preferencias(self.config)
        self.assertEqual(outra.carregar()["audio"], ["legendado", "dublado"])
        self.assertTrue(outra.carregar()["exigir_audio"])
        padrao = outra.redefinir()
        self.assertEqual(padrao["qualidade"], [2160, 1080, 720, 480])
        self.assertFalse(padrao["exigir_audio"])

    def test_validacao(self):
        prefs = Preferencias(self.config)
        with self.assertRaises(ErroValidacao):
            prefs.atualizar({"qualidade": ["nao-existe"]})
        with self.assertRaises(ErroValidacao):
            prefs.atualizar({"audio": ["klingon"]})
        with self.assertRaises(ErroValidacao):
            prefs.atualizar({"campo": 1})
        with self.assertRaises(ErroValidacao):
            prefs.atualizar({})

    def test_ranking_qualidade_e_audio(self):
        prefs = Preferencias(self.config)
        prefs.atualizar({"qualidade": [1080, 2160], "audio": ["legendado", "dublado"]})
        nota_1080, pos_1080 = prefs.qualidade_score(1080)
        nota_2160, pos_2160 = prefs.qualidade_score(2160)
        self.assertGreater(nota_1080, nota_2160)
        self.assertEqual((pos_1080, pos_2160), (0, 1))
        nota_leg, tipo_leg, pos_leg = prefs.audio_score([{"tipo": "legendado"}])
        nota_dub, tipo_dub, pos_dub = prefs.audio_score([{"tipo": "dublado"}])
        self.assertGreater(nota_leg, nota_dub)
        self.assertEqual((tipo_leg, pos_leg), ("legendado", 0))
        self.assertEqual((tipo_dub, pos_dub), ("dublado", 1))
        prefs.atualizar({"audio": ["legendado"], "exigir_audio": True})
        self.assertTrue(prefs.audio_aceitavel([{"tipo": "legendado"}]))
        self.assertFalse(prefs.audio_aceitavel([{"tipo": "dublado"}]))


class TestFavoritos(BasePreferencias, unittest.TestCase):
    def test_crud(self):
        favoritos = Favoritos(self.config)
        item = favoritos.adicionar(
            tmdb_id=603, tipo="movie", titulo="Matrix", ano=1999,
            provedores=["alfa", "beta"],
        )
        self.assertEqual(item["chave"], "tmdb:movie:603")
        self.assertEqual(favoritos.resumo()["total"], 1)
        self.assertEqual(len(favoritos.listar(tipo="movie")), 1)
        atualizado = favoritos.adicionar(
            tmdb_id=603, tipo="movie", observacao="rever",
        )
        self.assertEqual(atualizado["titulo"], "Matrix")
        self.assertEqual(atualizado["observacao"], "rever")
        removido = favoritos.remover("tmdb:movie:603")
        self.assertEqual(removido["chave"], "tmdb:movie:603")
        self.assertEqual(favoritos.resumo()["total"], 0)

    def test_erros(self):
        favoritos = Favoritos(self.config)
        with self.assertRaises(ErroValidacao):
            favoritos.adicionar(tmdb_id=0, tipo="movie")
        with self.assertRaises(ErroValidacao):
            favoritos.adicionar(tmdb_id=1, tipo="podcast")
        with self.assertRaises(ErroNaoEncontrado):
            favoritos.remover("tmdb:movie:999")
