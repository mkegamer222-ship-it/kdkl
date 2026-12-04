"""Testes de validação, segurança e resiliência a dados malformados."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ..config import Configuracao
from ..erros import ErroConfiguracao, ErroValidacao
from ..favoritos import Favoritos
from ..fusao.historico import Historico
from ..util import booleano, validar_url_sonda
from .fakes import config_teste
from .test_fusao import BaseFusao


class TestConfiguracaoSegura(unittest.TestCase):
    def test_intervalos_e_provedores_invalidos(self):
        with tempfile.TemporaryDirectory(prefix="cfg-") as tmp:
            raiz = {"KDKL_RAIZ": tmp, "KDKL_DADOS": str(Path(tmp) / "dados")}
            for variavel, valor in (
                ("KDKL_PORTA", "0"),
                ("KDKL_PORTA", "70000"),
                ("KDKL_TIMEOUT", "0"),
                ("KDKL_TIMEOUT_PROBE", "-1"),
                ("KDKL_BYTES_PROBE", "999999"),
                ("KDKL_LIMITE_BUSCA", "0"),
            ):
                with self.subTest(variavel=variavel, valor=valor):
                    with patch.dict(os.environ, {**raiz, variavel: valor}, clear=True):
                        with self.assertRaises(ErroConfiguracao):
                            Configuracao.de_ambiente()
            with patch.dict(os.environ, {**raiz, "KDKL_PROVEDORES": "alfa"}, clear=True):
                with self.assertRaises(ErroConfiguracao):
                    Configuracao.de_ambiente()

    def test_sonda_privada_e_configuravel(self):
        with tempfile.TemporaryDirectory(prefix="cfg-") as tmp:
            base = {"KDKL_RAIZ": tmp, "KDKL_DADOS": str(Path(tmp) / "dados")}
            with patch.dict(os.environ, base, clear=True):
                self.assertFalse(Configuracao.de_ambiente().sonda_privada)
            with patch.dict(os.environ, {**base, "KDKL_SONDA_PRIVADA": "sim"}, clear=True):
                self.assertTrue(Configuracao.de_ambiente().sonda_privada)


class TestSondaSSRF(unittest.TestCase):
    def test_bloqueia_alvos_privados_por_padrao(self):
        for url in ("http://127.0.0.1/", "http://localhost/", "http://[::1]/"):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    validar_url_sonda(url)

    def test_permite_privado_apenas_quando_solicitado(self):
        self.assertEqual(validar_url_sonda("http://127.0.0.1/", permitir_privada=True), "http://127.0.0.1/")

    def test_rejeita_esquemas_e_credenciais(self):
        for url in ("file:///etc/passwd", "ftp://exemplo.com/a", "http://user:senha@exemplo.com/"):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    validar_url_sonda(url)


class TestValidacaoReproducao(BaseFusao):
    def test_parametros_invalidos_do_player(self):
        casos = (
            {"temporada": -1},
            {"episodio": 0},
            {"qualidade": "nao-existe"},
            {"verificar": "false"},
            {"limite_faixas": 0},
            {"limite_faixas": "muitas"},
        )
        for extra in casos:
            with self.subTest(extra=extra):
                with self.assertRaises(ErroValidacao):
                    self.registro.reproducao.tocar(603, "movie", **extra)
        with self.assertRaises(ErroValidacao):
            self.registro.reproducao.tocar(True, "movie")

    def test_referencia_direta_invalida(self):
        with self.assertRaises(ErroValidacao):
            self.registro.reproducao.tocar_por_ref("", "a1")
        with self.assertRaises(ErroValidacao):
            self.registro.reproducao.tocar_por_ref("alfa", "  ")
        with self.assertRaises(ErroValidacao):
            self.registro.reproducao.tocar_por_ref("alfa", "a1", temporada=-1)


class TestGrafoMalformado(BaseFusao):
    def test_entradas_quebradas_nao_derrubam_busca_ou_matriz(self):
        entradas = self.registro.grafo._dados["entradas"]
        entradas["quebrado"] = "nao-e-objeto"
        entradas["sem-id"] = {"tipo": "movie", "titulo": "Sem ID"}
        entradas["tipo-invalido"] = {"tmdb_id": 123, "tipo": "anime", "titulo": "Tipo"}

        dados = self.registro.busca.buscar("matrix", incluir_tmdb=False)
        self.assertEqual(dados["total"], 1)
        self.assertEqual(dados["resultados"][0]["tmdb_id"], 603)

        self.assertEqual(self.registro.grafo.estatisticas()["total"], 2)
        self.assertEqual(len(self.registro.grafo.listar(limite=100)), 2)
        matriz = self.registro.disponibilidade.matriz()
        self.assertEqual(matriz["total"], 2)


class TestDadosResilientes(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="resiliente-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.config = config_teste(self.tmp)

    def test_favorito_aceita_provedores_em_texto(self):
        favoritos = Favoritos(self.config)
        item = favoritos.adicionar(
            tmdb_id=603, tipo="movie", titulo="Matrix",
            provedores="alfa, beta,alfa",
        )
        self.assertEqual(item["provedores"], ["alfa", "beta"])

    def test_historico_ignora_registros_malformados(self):
        caminho = self.config.caminho("historico.json")
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(json.dumps({
            "schema": "kdkl/historico/v1",
            "itens": {
                "quebrado": "nao-e-objeto",
                "vazio": {"tipo": "movie", "posicao": "texto"},
            },
        }), encoding="utf-8")
        historico = Historico(self.config)
        self.assertEqual(historico.recentes(), [])
        self.assertEqual(historico.resumo()["total"], 0)

    def test_historico_rejeita_estrutura_invalida(self):
        caminho = self.config.caminho("historico.json")
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(json.dumps({"itens": []}), encoding="utf-8")
        with self.assertRaises(ErroValidacao):
            Historico(self.config).carregar()

    def test_booleano_nao_confunde_texto_com_verdadeiro(self):
        self.assertFalse(booleano("false"))
        self.assertFalse(booleano("0"))
        self.assertTrue(booleano("sim"))
        self.assertTrue(booleano(1))
        self.assertFalse(booleano(object()))

    def test_grafo_aceita_confianca_zero_e_nega_texto_falso(self):
        provedor = self._provedor_falso()
        provedor.grafo.registrar(
            tmdb_id=999, tipo="movie", provedor="alfa", ref={"id": "a999"},
            titulo="Teste", confianca=0.0, verificado="false",
        )
        entrada = provedor.grafo.obter(999, "movie")
        self.assertEqual(entrada["provedores"]["alfa"]["confianca"], 0.0)
        self.assertFalse(entrada["provedores"]["alfa"]["verificado"])

    def _provedor_falso(self):
        from ..registro import Registro
        from .fakes import CATALOGO_MATRIX, ProvedorFake
        provedor = ProvedorFake(self.config, None, "alfa", [CATALOGO_MATRIX])
        registro = Registro(self.config, provedores={"alfa": provedor})
        provedor.grafo = registro.grafo
        return provedor


if __name__ == "__main__":
    unittest.main()
