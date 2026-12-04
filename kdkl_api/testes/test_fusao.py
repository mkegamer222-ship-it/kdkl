"""Testes de fusão, identidade, disponibilidade e histórico."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ..modelos import Referencia
from ..registro import Registro
from .fakes import (
    CATALOGO_MATRIX,
    CATALOGO_MATRIX_B,
    CATALOGO_MATRIX_GAMA,
    CATALOGO_SERIE,
    ProvedorFake,
    config_teste,
)


class BaseFusao(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="apiun-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.config = config_teste(self.tmp)
        self.alfa = ProvedorFake(self.config, None, "alfa", [CATALOGO_MATRIX])
        self.beta = ProvedorFake(self.config, None, "beta", [CATALOGO_MATRIX_B, CATALOGO_SERIE])
        self.gama = ProvedorFake(self.config, None, "gama", [CATALOGO_MATRIX_GAMA, CATALOGO_SERIE])
        self.registro = Registro(
            self.config,
            provedores={"alfa": self.alfa, "beta": self.beta, "gama": self.gama},
        )
        for provedor in (self.alfa, self.beta, self.gama):
            provedor.grafo = self.registro.grafo
        self._semear()

    def _semear(self) -> None:
        grafo = self.registro.grafo
        grafo.registrar(
            tmdb_id=603, tipo="movie", provedor="alfa", ref={"id": "a1"},
            titulo="Matrix", ano=1999, confianca=0.99, verificado=True,
        )
        grafo.registrar(
            tmdb_id=603, tipo="movie", provedor="beta", ref={"id": "b1"},
            titulo="Matrix", ano=1999, confianca=0.99, verificado=True,
        )
        for temporada in (1, 2):
            grafo.registrar(
                tmdb_id=1622, tipo="tv", provedor="beta", ref={"id": "s1"},
                titulo="Supernatural", ano=2005, temporada=temporada,
                confianca=0.99, verificado=True,
            )
        grafo.registrar(
            tmdb_id=1622, tipo="tv", provedor="gama", ref={"id": "s1"},
            titulo="Supernatural", ano=2005, confianca=0.95, verificado=True,
        )


class _TMDBLookupFake:
    configurado = True

    def detalhes(self, tmdb_id: int, tipo: str) -> dict:
        titulo = "Supernatural" if tipo == "tv" else "Matrix"
        original = "Supernatural" if tipo == "tv" else "The Matrix"
        ano = 2005 if tipo == "tv" else 1999
        return {
            "tmdb_id": tmdb_id,
            "tipo": tipo,
            "titulo": titulo,
            "titulo_original": original,
            "ano": ano,
        }


class TestBusca(BaseFusao):
    def test_busca_deduplica_e_agrupa(self):
        dados = self.registro.busca.buscar("matrix", incluir_tmdb=False)
        self.assertEqual(dados["total"], 1)
        grupo = dados["resultados"][0]
        self.assertEqual(grupo["tmdb_id"], 603)
        self.assertEqual(grupo["vinculo"]["status"], "confirmado")
        self.assertEqual(grupo["vinculo"]["votos"], 2)
        self.assertEqual(sorted(grupo["fontes"]), ["alfa", "beta", "gama"])
        self.assertEqual(dados["por_provedor"]["alfa"], 1)

    def test_busca_com_provedor_unico(self):
        dados = self.registro.busca.buscar("matrix", provedores="alfa", incluir_tmdb=False)
        self.assertEqual(dados["total"], 1)
        self.assertEqual(dados["resultados"][0]["fontes"], ["alfa"])

    def test_busca_serie_agrupa_por_titulo(self):
        dados = self.registro.busca.buscar("supernatural", incluir_tmdb=False)
        self.assertEqual(dados["total"], 1)
        self.assertEqual(sorted(dados["resultados"][0]["fontes"]), ["beta", "gama"])

    def test_busca_vazia(self):
        from ..erros import ErroValidacao
        with self.assertRaises(ErroValidacao):
            self.registro.busca.buscar("   ", incluir_tmdb=False)


class TestSaude(BaseFusao):
    def test_teste_reproducao_sonda_urls_de_midia_com_range(self):
        entrada = self.registro.grafo.obter(603, "movie")
        with (
            patch.object(self.registro.grafo, "listar", return_value=[entrada]),
            patch(
                "kdkl_api.fusao.reproducao.sondar_url",
                return_value={
                    "ok": True,
                    "status": 206,
                    "tipo": "video/mp4",
                    "latencia_ms": 12,
                    "motivo": "ok",
                },
            ) as sonda,
        ):
            dados = self.registro.saude.teste_reproducao(limite=1)

        self.assertEqual(dados["probe"], "http-range")
        self.assertEqual(dados["total"], 2)
        self.assertEqual(dados["ok"], 2)
        self.assertEqual(sonda.call_count, 3)
        self.assertTrue(all(item["probe"] == "http-range" for item in dados["resultados"]))


class TestTitulo(BaseFusao):
    def test_fusao_de_metadados(self):
        dados = self.registro.titulos.detalhar(603, "movie", incluir_tmdb=False)
        self.assertEqual(dados["titulo"], "Matrix")
        self.assertEqual(dados["temporada"], None)
        self.assertEqual(dados["disponivel_em"], ["alfa", "beta"])
        self.assertEqual(dados["faltando"], ["gama"])
        self.assertIn("Acao", dados["generos"])
        self.assertIn("Aventura", dados["generos"])
        self.assertIn("segundo catalogo", dados["sinopse"])
        self.assertEqual(dados["nota"], 8.8)
        self.assertEqual(dados["vinculo"]["votos"], 2)
        self.assertEqual(dados["episodios"], [])

    def test_fusao_serie_por_temporada(self):
        dados = self.registro.titulos.detalhar(
            1622, "tv", temporada=2, incluir_tmdb=False,
        )
        self.assertEqual(dados["temporada"], 2)
        self.assertEqual(sorted(dados["disponivel_em"]), ["beta", "gama"])
        self.assertEqual(len(dados["episodios"]), 22)
        self.assertTrue(all(ep["temporada"] == 2 for ep in dados["episodios"]))
        self.assertEqual(sorted(dados["episodios"][0]["fontes"]), ["beta", "gama"])

    def test_titulo_sem_vinculo(self):
        from ..erros import ErroNaoEncontrado
        with self.assertRaises(ErroNaoEncontrado):
            self.registro.titulos.detalhar(999999, "movie", incluir_tmdb=False)


class TestReproducao(BaseFusao):
    def test_failover_e_ranking(self):
        self.beta.falhar = True
        self.registro.historico.registrar(
            tmdb_id=603, tipo="movie", posicao=1200, duracao=8160,
            provedor="alfa", ref={"id": "a1"}, titulo="Matrix", ano=1999,
        )
        dados = self.registro.reproducao.tocar(
            603, "movie", verificar=False, provedores="alfa,beta",
        )
        self.assertEqual(dados["fontes"], ["alfa"])
        self.assertIn("beta", dados["erros"])
        self.assertGreaterEqual(len(dados["faixas"]), 2)
        self.assertEqual(dados["recomendada"]["provedor"], "alfa")
        self.assertEqual(dados["recomendada"]["qualidade"], 1080)
        self.assertEqual(dados["retomar"]["posicao"], 1200)
        self.assertTrue(all(f["pontuacao"] > 0 for f in dados["faixas"]))

    def test_faixa_verificada_precede_qualidade_maior_que_falhou(self):
        def sonda(url, **kwargs):
            ok = "2160" not in url
            return {
                "ok": ok,
                "status": 206 if ok else 403,
                "tipo": "video/mp4",
                "latencia_ms": 20,
                "motivo": "ok" if ok else "http 403",
            }

        with patch("kdkl_api.fusao.reproducao.sondar_url", side_effect=sonda):
            dados = self.registro.reproducao.tocar(
                603, "movie", verificar=True, provedores="alfa,beta",
            )
        self.assertTrue(dados["recomendada"]["verificacao"]["ok"])
        self.assertNotEqual(dados["recomendada"]["qualidade"], 2160)
        self.assertTrue(any(faixa["qualidade"] == 2160 for faixa in dados["faixas"]))

    def test_busca_fontes_sem_vinculo_por_titulo_tmdb(self):
        self.registro.tmdb = _TMDBLookupFake()
        dados = self.registro.reproducao.tocar(900001, "movie", verificar=False)
        self.assertEqual(set(dados["fontes"]), {"alfa", "beta", "gama"})
        self.assertTrue(all(provedor.buscas > 0 for provedor in (self.alfa, self.beta, self.gama)))
        self.assertTrue(any("fonte localizada por título/ano" in aviso for aviso in dados["avisos"]))

    def test_falha_fenix_faz_fallback_para_outro_provedor(self):
        fenix = ProvedorFake(
            self.config, self.registro.grafo, "fenixflix", [CATALOGO_MATRIX], falhar=True,
        )
        fenix.resolver_tmdb_direto = True
        fenix.resolver_tmdb = lambda tmdb_id, tipo, temporada=None, episodio=None: Referencia(
            "fenixflix", "a1", tipo=tipo, temporada=temporada, episodio=episodio,
        )
        self.registro._provedores = {"fenixflix": fenix, "alfa": self.alfa}
        self.assertFalse(self.registro.tmdb.configurado)

        dados = self.registro.reproducao.tocar(
            900002, "movie", verificar=False, provedores=["fenixflix", "alfa"],
        )
        self.assertEqual(dados["fontes"], ["alfa"])
        self.assertEqual(dados["diretos"], ["fenixflix"])
        self.assertIn("fenixflix", dados["erros"])
        self.assertGreater(self.alfa.buscas, 0)

    def test_faixas_deduplicadas(self):
        self.registro.grafo.registrar(
            tmdb_id=603, tipo="movie", provedor="gama", ref={"id": "g1"},
            titulo="Matrix", ano=1999, confianca=0.99, verificado=True,
        )
        dados = self.registro.reproducao.tocar(
            603, "movie", verificar=False, provedores="alfa,gama",
        )
        urls = [faixa["url"] for faixa in dados["faixas"]]
        self.assertEqual(len(urls), len(set(urls)))

    def test_servidores_por_provedor_com_rotulos_neutros(self):
        self.registro.grafo.registrar(
            tmdb_id=603, tipo="movie", provedor="gama", ref={"id": "g1"},
            titulo="Matrix", ano=1999, confianca=0.99, verificado=True,
        )
        dados = self.registro.reproducao.tocar(
            603, "movie", verificar=False, provedores="alfa,gama",
        )
        nomes = [servidor["nome"] for servidor in dados["servidores"]]
        self.assertEqual(nomes, ["Servidor Principal", "Servidor 1"])
        self.assertTrue(dados["servidores"][0]["principal"])
        self.assertFalse(dados["servidores"][1]["principal"])
        self.assertEqual(dados["servidor_principal"]["url"], dados["recomendada"]["url"])
        self.assertNotIn("provedor", dados["servidores"][0])
        self.assertEqual(len({servidor["url"] for servidor in dados["servidores"]}), 2)

    def test_serie_sem_episodio_escolhe_primeiro(self):
        dados = self.registro.reproducao.tocar(1622, "tv", temporada=1, verificar=False)
        self.assertEqual(dados["temporada"], 1)
        self.assertEqual(dados["episodio"], 1)
        self.assertGreaterEqual(len(dados["faixas"]), 1)

    def test_tocar_por_ref_sem_vinculo(self):
        dados = self.registro.reproducao.tocar_por_ref("gama", "g1", verificar=False)
        self.assertIsNone(dados["tmdb_id"])
        self.assertEqual(dados["id"], "local:gama:g1")
        self.assertEqual(dados["consultado_por"]["id"], "g1")
        self.assertEqual(dados["servidores"][0]["nome"], "Servidor Principal")
        self.assertTrue(dados["servidores"][0]["principal"])

    def test_sem_faixa_vira_erro_de_provedor(self):
        from ..erros import ErroProvedor
        self.alfa.falhar = True
        self.beta.falhar = True
        with self.assertRaises(ErroProvedor):
            self.registro.reproducao.tocar(603, "movie", verificar=False, provedores="alfa,beta")


class TestHistorico(BaseFusao):
    def test_registrar_continuar_e_remover(self):
        entrada = self.registro.historico.registrar(
            tmdb_id=603, tipo="movie", posicao=600, duracao=8160,
            provedor="alfa", ref={"id": "a1"}, titulo="Matrix", ano=1999,
        )
        self.assertFalse(entrada["concluido"])
        self.assertAlmostEqual(entrada["percentual"], 0.0735, places=3)
        itens = self.registro.historico.continuar()
        self.assertEqual(len(itens), 1)
        self.assertEqual(itens[0]["chave"], entrada["chave"])
        self.assertTrue(self.registro.historico.remover(entrada["chave"]))
        self.assertEqual(self.registro.historico.continuar(), [])

    def test_concluido_por_percentual(self):
        entrada = self.registro.historico.registrar(
            tmdb_id=603, tipo="movie", posicao=8000, duracao=8160,
            provedor="alfa", ref={"id": "a1"},
        )
        self.assertTrue(entrada["concluido"])
        self.assertEqual(self.registro.historico.continuar(), [])
        self.assertEqual(len(self.registro.historico.recentes()), 1)

    def test_sincronizar_progresso(self):
        self.registro.historico.registrar(
            tmdb_id=603, tipo="movie", posicao=300, duracao=8160,
            provedor="alfa", ref={"id": "a1"},
        )
        relatorio = self.registro.historico.sincronizar({"alfa": self.alfa})
        self.assertEqual(relatorio["total"], 1)
        self.assertTrue(relatorio["resultados"][0]["resultado"]["ok"])
        self.assertEqual(self.alfa.progressos[0]["posicao"], 300)


class TestDisponibilidade(BaseFusao):
    def test_matriz(self):
        dados = self.registro.disponibilidade.matriz([{"tmdb_id": 603, "tipo": "movie"}])
        linha = dados["linhas"][0]
        self.assertEqual(linha["presentes"], ["alfa", "beta"])
        self.assertFalse(linha["provedores"]["gama"]["disponivel"])
        self.assertEqual(dados["resumo"]["em_todos"], 0)

    def test_lacunas(self):
        dados = self.registro.disponibilidade.lacunas()
        self.assertEqual(dados["total_com_lacuna"], 2)
        self.assertEqual(dados["faltas_por_provedor"]["gama"], 1)
        self.assertEqual(dados["faltas_por_provedor"]["alfa"], 1)

    def test_cobertura(self):
        dados = self.registro.disponibilidade.cobertura()
        self.assertEqual(dados["total_titulos"], 2)
        self.assertEqual(dados["por_provedor"]["beta"], 2)


class TestIdentidade(BaseFusao):
    def test_validar_consistente(self):
        dados = self.registro.identidade.validar(603, "movie")
        self.assertTrue(dados["consistente"])
        self.assertEqual(dados["similaridade_media"], 1.0)
        self.assertEqual(len(dados["fontes"]), 2)
        self.assertEqual(dados["divergencias"], [])

    def test_sugerir_vinculo(self):
        dados = self.registro.identidade.sugerir(tmdb_id=603, tipo="movie", limite=5)
        self.assertGreaterEqual(dados["total"], 1)
        sugestao = dados["sugestoes"][0]
        self.assertEqual(sugestao["provedor"], "gama")
        self.assertEqual(sugestao["ref"]["id"], "g1")
        self.assertIn("vincular", sugestao["comando"])

    def test_vincular_manual(self):
        entrada = self.registro.identidade.vincular(
            603, "movie", "gama", "g1", confianca=0.9, fonte="teste",
        )
        self.assertIn("gama", entrada["provedores"])
        self.assertEqual(self.registro.grafo.refs(603, "movie")["gama"].id, "g1")

    def test_conflito_de_identidade(self):
        self.registro.grafo.registrar(
            tmdb_id=999999, tipo="movie", provedor="gama", ref={"id": "g1"},
            titulo="Matrix", ano=1999, confianca=0.8,
        )
        conflitos = self.registro.identidade.conflitos()
        self.assertEqual(len(conflitos), 1)
        self.assertEqual(conflitos[0]["tmdb_ids"], [603, 999999])


class TestGrafoTemporadas(BaseFusao):
    def test_ref_por_temporada(self):
        refs = self.registro.grafo.refs(1622, "tv", 2)
        self.assertEqual(refs["beta"].temporada, 2)
        self.assertEqual(refs["gama"].temporada, 2)
        refs3 = self.registro.grafo.refs(1622, "tv", 3)
        self.assertNotIn("beta", refs3)

    def test_sem_temporada_usa_primeira(self):
        refs = self.registro.grafo.refs(1622, "tv")
        self.assertEqual(refs["beta"].temporada, 1)
        self.assertEqual(refs["gama"].temporada, None)

    def test_estatisticas(self):
        dados = self.registro.grafo.estatisticas()
        self.assertEqual(dados["total"], 2)
        self.assertEqual(dados["por_provedor"]["beta"], 2)