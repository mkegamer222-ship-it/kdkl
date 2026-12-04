"""Testes HTTP da API pública v2 e regressões de failover de playback."""

from __future__ import annotations

import json
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

from ..api_publica.rotas import _cursor_para_offset, _offset_para_cursor
from ..erros import ErroValidacao
from ..servidor import ServidorAPI
from .test_fusao import BaseFusao


class TestAPIV2(BaseFusao):
    def setUp(self):
        super().setUp()
        self.config.host = "127.0.0.1"
        self.config.porta = 0
        self.servidor = ServidorAPI(self.registro).criar()
        self.thread = threading.Thread(target=self.servidor.serve_forever, daemon=True)
        self.thread.start()
        host, porta = self.servidor.server_address[:2]
        self.url = f"http://{host}:{porta}"
        self.addCleanup(self._encerrar)

    def _encerrar(self):
        self.servidor.shutdown()
        self.servidor.server_close()
        self.thread.join(timeout=2)

    @staticmethod
    def _decode(status: int, corpo: bytes, headers):
        texto = corpo.decode("utf-8", "replace")
        if "json" in str(headers.get("Content-Type") or "").lower():
            try:
                return status, json.loads(texto), headers
            except json.JSONDecodeError:
                pass
        return status, texto, headers

    def _get(self, caminho: str, headers: dict | None = None):
        requisicao = urllib.request.Request(self.url + caminho, headers=headers or {})
        try:
            with urllib.request.urlopen(requisicao, timeout=5) as resposta:
                return self._decode(resposta.status, resposta.read(), resposta.headers)
        except urllib.error.HTTPError as exc:
            return self._decode(exc.code, exc.read(), exc.headers)

    def _post(self, caminho: str, dados: dict):
        corpo = json.dumps(dados).encode("utf-8")
        requisicao = urllib.request.Request(
            self.url + caminho,
            data=corpo,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(requisicao, timeout=5) as resposta:
                return resposta.status, json.loads(resposta.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_playback_retorna_todas_as_faixas_para_failover(self):
        base_reproduzir = self.alfa.reproduzir

        def reproduzir_com_expiracao(*args, **kwargs):
            resultado = base_reproduzir(*args, **kwargs)
            resultado.faixas[0].expira_em = time.time() + 3600
            return resultado

        with patch.object(self.alfa, "reproduzir", side_effect=reproduzir_com_expiracao):
            status, dados, headers = self._get("/v2/media/movie/603/playback?quality=1080")
        self.assertEqual(status, 200, dados)
        self.assertEqual(headers.get("X-API-Version"), "2")
        self.assertIn("X-API-Version", headers.get("Access-Control-Expose-Headers", ""))
        playback = dados["data"]
        # Alfa oferece duas faixas; beta e a busca por título acrescentam outras.
        self.assertEqual(len(playback["servers"]), 4)
        self.assertTrue(playback["best"]["primary"])
        self.assertEqual(playback["servers"][0]["name"], "Servidor Principal")
        self.assertEqual(playback["servers"][1]["name"], "Servidor 1")
        self.assertEqual(len({server["url"] for server in playback["servers"]}), 4)
        expiracoes = [server["expires_at"] for server in playback["servers"]]
        self.assertTrue(any(expiracao and expiracao > time.time() for expiracao in expiracoes))
        self.assertTrue(all("expires_at" in server for server in playback["servers"]))
        self.assertEqual(playback["warnings"], [])
        self.assertNotIn("provedor", json.dumps(dados))
        self.assertNotIn("ref", json.dumps(dados))

    def test_faixas_nao_web_ready_assinaturas_vencidas_e_urls_invalidas_sao_removidas(self):
        base_alfa = self.alfa.reproduzir
        base_beta = self.beta.reproduzir

        def reproduzir_alfa_com_faixas_invalidas(*args, **kwargs):
            resultado = base_alfa(*args, **kwargs)
            resultado.faixas[0].extras["not_web_ready"] = True
            resultado.faixas[1].expira_em = time.time() - 1
            return resultado

        def reproduzir_beta_com_url_invalida(*args, **kwargs):
            resultado = base_beta(*args, **kwargs)
            resultado.faixas[0].url = "javascript:alert(1)"
            return resultado

        with (
            patch.object(self.alfa, "reproduzir", side_effect=reproduzir_alfa_com_faixas_invalidas),
            patch.object(self.beta, "reproduzir", side_effect=reproduzir_beta_com_url_invalida),
        ):
            status, dados, _ = self._get("/v2/media/movie/603/playback")
        self.assertEqual(status, 200, dados)
        urls = [server["url"] for server in dados["data"]["servers"]]
        self.assertTrue(all("/alfa/" not in url for url in urls))
        self.assertTrue(all("/beta/" not in url for url in urls))
        self.assertTrue(all(not url.startswith("javascript:") for url in urls))
        self.assertEqual(dados["data"]["warnings"][0]["code"], "partial_sources")

    def test_playback_sem_fontes_web_da_erro_publico_estavel(self):
        base_reproduzir = self.alfa.reproduzir

        def nao_web_ready(*args, **kwargs):
            resultado = base_reproduzir(*args, **kwargs)
            for faixa in resultado.faixas:
                faixa.extras["not_web_ready"] = True
            return resultado

        with (
            patch.object(self.alfa, "reproduzir", side_effect=nao_web_ready),
            patch.object(self.beta, "reproduzir", side_effect=nao_web_ready),
            patch.object(self.gama, "reproduzir", side_effect=nao_web_ready),
        ):
            status, dados, _ = self._get("/v2/media/movie/603/playback")
        self.assertEqual(status, 502, dados)
        self.assertEqual(dados["error"]["code"], "playback_unavailable")
        self.assertNotIn("falso.invalido", json.dumps(dados))

    def test_busca_e_disponibilidade_com_contrato_neutro(self):
        status, dados, _ = self._get("/v2/search?q=matrix&include=availability")
        self.assertEqual(status, 200, dados)
        self.assertIsNone(dados["error"])
        self.assertEqual(dados["meta"]["api_version"], "2")
        self.assertEqual(dados["data"]["items"][0]["title"], "Matrix")
        self.assertEqual(dados["data"]["items"][0]["availability"]["server_count"], 2)
        self.assertNotIn("alfa", json.dumps(dados))

        status, dados, _ = self._get("/v2/media/movie/603/availability")
        self.assertEqual(status, 200, dados)
        self.assertTrue(dados["data"]["available"])
        self.assertEqual(dados["data"]["server_total"], 3)

    def test_midia_resolve_e_episodios_de_serie(self):
        status, dados, _ = self._get("/v2/resolve/movie/603?audio=dublado")
        self.assertEqual(status, 200, dados)
        self.assertIn("availability", dados["data"])
        self.assertEqual(len(dados["data"]["playback"]["servers"]), 4)

        status, dados, _ = self._get("/v2/media/tv/1622?season=1&include=episodes")
        self.assertEqual(status, 200, dados)
        self.assertEqual(dados["data"]["type"], "tv")
        self.assertTrue(dados["data"]["episodes"])
        self.assertTrue(all(item["season"] == 1 for item in dados["data"]["episodes"]))

    def test_erros_cursores_e_rotas_de_documentacao(self):
        status, dados, _ = self._get("/v2/search?q=a")
        self.assertEqual(status, 400)
        self.assertEqual(dados["error"]["code"], "invalid_request")

        status, dados, _ = self._get("/v2/search?q=matrix&cursor=%23%23%23")
        self.assertEqual(status, 400)
        self.assertEqual(dados["error"]["message"], "cursor inválido")

        for offset in (0, 1, 9, 100, 99999):
            self.assertEqual(_cursor_para_offset(_offset_para_cursor(offset)), offset)
        with self.assertRaises(ErroValidacao):
            _cursor_para_offset("not-base64")

        status, raiz, _ = self._get("/v2")
        self.assertEqual(status, 200)
        self.assertEqual(raiz["data"]["docs"], "/v2/docs")
        status, spec, _ = self._get("/v2/openapi.json")
        self.assertEqual(status, 200)
        self.assertEqual(spec["openapi"], "3.1.0")
        self.assertIn("/media/{type}/{id}/playback", spec["paths"])
        status, html, headers = self._get("/v2/docs")
        self.assertEqual(status, 200)
        self.assertIn("Console do contrato público v2", html)
        self.assertEqual(headers.get("Content-Type", "").split(";", 1)[0], "text/html")
        self.assertEqual(headers.get("X-API-Version"), "2")

    def test_v2_chave_protege_playback_mas_docs_ficam_publicos(self):
        self.config.api_chave = "segredo"
        status, dados, _ = self._get("/v2/health")
        self.assertEqual(status, 401, dados)
        self.assertEqual(dados["error"]["code"], "unauthorized")
        status, dados, _ = self._get("/v2/openapi.json")
        self.assertEqual(status, 200)
        status, html, headers = self._get("/v2/docs")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-API-Version"), "2")
        status, dados, _ = self._get("/v2/health", {"X-API-Key": "segredo"})
        self.assertEqual(status, 200, dados)
        self.assertEqual(dados["data"]["version"], "3.1.0")

    def test_metodo_invalido(self):
        status, dados = self._post("/v2/search", {"q": "matrix"})
        self.assertEqual(status, 405)
        self.assertEqual(dados["error"]["code"], "method_not_allowed")

        status, dados = self._post("/v2/docs", {})
        self.assertEqual(status, 405)
        self.assertEqual(dados["error"]["code"], "method_not_allowed")


if __name__ == "__main__":
    unittest.main()
