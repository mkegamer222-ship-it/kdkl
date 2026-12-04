"""Testes da compatibilidade dos prefixos de ambiente."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from kdkl_api.cli import _config, criar_parser
from kdkl_api.config import Configuracao
from kdkl_api.erros import ErroConfiguracao


class TestConfiguracao(unittest.TestCase):
    def test_prefixo_kdkl_tem_prioridade_e_legado_continua_aceito(self) -> None:
        with patch.dict(os.environ, {"API_UNIFICADA_PORTA": "8788"}, clear=True):
            self.assertEqual(Configuracao.de_ambiente().porta, 8788)

        with patch.dict(
            os.environ,
            {"API_UNIFICADA_PORTA": "8788", "KDKL_PORTA": "8789"},
            clear=True,
        ):
            self.assertEqual(Configuracao.de_ambiente().porta, 8789)

    def test_validar_rejeita_provedor_desconhecido(self) -> None:
        with self.assertRaises(ErroConfiguracao):
            Configuracao(preferencia=("alfa",)).validar()

    def test_validar_rejeita_timeout_negativo(self) -> None:
        with self.assertRaises(ErroConfiguracao):
            Configuracao(timeout_rede=-1).validar()

    def test_cli_servidor_preserva_host_e_porta_do_ambiente(self) -> None:
        with patch.dict(
            os.environ,
            {"KDKL_HOST": "0.0.0.0", "KDKL_PORTA": "9000"},
            clear=True,
        ):
            args = criar_parser().parse_args(["servir"])
            config = _config(args)
        self.assertEqual(args.host, None)
        self.assertEqual(args.porta, None)
        self.assertEqual(config.host, "0.0.0.0")
        self.assertEqual(config.porta, 9000)

    def test_configura_public_api_e_embed_por_ambiente(self) -> None:
        ambiente = {
            "KDKL_EMBED_SECRET": "segredo-de-teste",
            "KDKL_EMBED_TOKEN_TTL": "600",
            "KDKL_EMBED_ALLOWED_ORIGINS": "https://site.example,https://app.example",
            "KDKL_PUBLIC_RATE_LIMIT": "45",
            "KDKL_PUBLIC_RATE_WINDOW": "30",
            "KDKL_TRUST_PROXY": "true",
        }
        with patch.dict(os.environ, ambiente, clear=True):
            config = Configuracao.de_ambiente()
        self.assertEqual(config.embed_secret, "segredo-de-teste")
        self.assertEqual(config.embed_token_ttl, 600)
        self.assertEqual(config.embed_allowed_origins, ("https://site.example", "https://app.example"))
        self.assertEqual(config.public_rate_limit, 45)
        self.assertTrue(config.trust_proxy)

    def test_validar_rejeita_ttl_de_embed_inseguro(self) -> None:
        with self.assertRaises(ErroConfiguracao):
            Configuracao(embed_token_ttl=1).validar()


if __name__ == "__main__":
    unittest.main()
