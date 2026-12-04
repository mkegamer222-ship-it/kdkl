"""Testes de utilidades e modelos."""

from __future__ import annotations

import unittest

from ..modelos import Referencia, normalizar_tipo
from ..util import audio_por_idioma, detectar_qualidade, normalizar_audios, normalizar_titulo, similaridade


class TestUtil(unittest.TestCase):
    def test_normalizar_tipo(self):
        self.assertEqual(normalizar_tipo("Filme"), "movie")
        self.assertEqual(normalizar_tipo("Série"), "tv")
        self.assertEqual(normalizar_tipo("2"), "tv")
        self.assertEqual(normalizar_tipo("anime"), "tv")
        self.assertEqual(normalizar_tipo("dorama"), "tv")
        self.assertIsNone(normalizar_tipo("podcast"))

    def test_normalizar_titulo(self):
        self.assertEqual(normalizar_titulo("  Pé na Cova  "), "pe na cova")
        self.assertEqual(normalizar_titulo("Spider-Man: No Way Home"), "spider man no way home")

    def test_similaridade(self):
        self.assertGreater(similaridade("Matrix", "The Matrix"), 0.6)
        self.assertLess(similaridade("Matrix", "Duna"), 0.4)

    def test_qualidade(self):
        self.assertEqual(detectar_qualidade("4K HDR"), 2160)
        self.assertEqual(detectar_qualidade("1080p"), 1080)
        self.assertEqual(detectar_qualidade(720), 720)
        self.assertEqual(detectar_qualidade("480p"), 480)
        self.assertIsNone(detectar_qualidade("desconhecida"))

    def test_audio_por_idioma(self):
        self.assertEqual(audio_por_idioma("pt-BR"), "dublado")
        self.assertEqual(audio_por_idioma(1003), "dublado")
        self.assertEqual(audio_por_idioma("en"), "original")
        self.assertIsNone(audio_por_idioma("xx"))

    def test_normalizar_audios(self):
        audios = normalizar_audios([
            {"tipo": 1003},
            {"idioma": 1003, "rotulo": "Dublado"},
            {"tipo": "Legendado"},
        ])
        self.assertEqual([item["tipo"] for item in audios], ["dublado", "legendado"])
        self.assertEqual(audios[0]["tipo_original"], 1003)

    def test_referencia(self):
        ref = Referencia("zapptv", 123, tipo="tv")
        self.assertEqual(ref.com(temporada=2, episodio=3).temporada, 2)
        self.assertEqual(Referencia.de_dict(ref.para_dict()).id, "123")