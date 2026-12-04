"""Teste ponta a ponta do servidor HTTP com provedores falsos."""

from __future__ import annotations

import gzip
import json
import re
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest import mock

from ..erros import ProvedorIndisponivel
from ..servidor import ServidorAPI, _url_servidor
from .test_fusao import BaseFusao


class TestServidor(BaseFusao):
    def setUp(self):
        super().setUp()
        self.config.host = "127.0.0.1"
        self.config.porta = 0
        self.api = ServidorAPI(self.registro)
        self.servidor = self.api.criar()
        self.thread = threading.Thread(target=self.servidor.serve_forever, daemon=True)
        self.thread.start()
        host, porta = self.servidor.server_address[:2]
        self.url = f"http://{host}:{porta}"
        self.addCleanup(self._encerrar)

    def _encerrar(self):
        self.servidor.shutdown()
        self.servidor.server_close()
        self.thread.join(timeout=2)

    def _get(self, caminho: str, cabecalhos: dict | None = None):
        requisicao = urllib.request.Request(self.url + caminho, headers=cabecalhos or {})
        try:
            with urllib.request.urlopen(requisicao, timeout=5) as resposta:
                return resposta.status, json.loads(resposta.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def _post(self, caminho: str, dados: dict):
        corpo = json.dumps(dados).encode("utf-8")
        requisicao = urllib.request.Request(
            self.url + caminho, data=corpo,
            headers={"Content-Type": "application/json"}, method="POST",
        )
        try:
            with urllib.request.urlopen(requisicao, timeout=5) as resposta:
                return resposta.status, json.loads(resposta.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def _delete(self, caminho: str):
        requisicao = urllib.request.Request(self.url + caminho, method="DELETE")
        try:
            with urllib.request.urlopen(requisicao, timeout=5) as resposta:
                return resposta.status, json.loads(resposta.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_preferencias(self):
        status, dados = self._get("/v1/preferencias")
        self.assertEqual(status, 200)
        self.assertEqual(dados["qualidade"][0], 2160)
        status, dados = self._post("/v1/preferencias", {
            "qualidade": [720, 1080], "audio": ["legendado", "dublado"],
        })
        self.assertEqual(status, 200)
        self.assertEqual(dados["qualidade"], [720, 1080])
        status, dados = self._post("/v1/preferencias/redefinir", {})
        self.assertEqual(status, 200)
        self.assertEqual(dados["qualidade"][0], 2160)

    def test_favoritos(self):
        status, dados = self._post("/v1/favoritos", {
            "tmdb_id": 603, "tipo": "movie", "titulo": "Matrix",
            "ano": 1999, "provedores": ["alfa"],
        })
        self.assertEqual(status, 201)
        chave = dados["chave"]
        status, dados = self._get("/v1/favoritos?tipo=movie")
        self.assertEqual(status, 200)
        self.assertEqual(dados["resumo"]["total"], 1)
        status, dados = self._delete("/v1/favoritos/" + chave)
        self.assertEqual(status, 200)
        self.assertEqual(dados["removido"]["chave"], chave)

    def test_comparar(self):
        status, dados = self._get("/v1/comparar?tmdb_id=603&tipo=movie&verificar=0")
        self.assertEqual(status, 200)
        self.assertEqual(dados["total_fontes"], 3)
        self.assertIn("gama", {fonte["provedor"] for fonte in dados["fontes"]})
        self.assertIn("preferencias", dados)

    def test_backup_inclui_preferencias_e_favoritos(self):
        self._post("/v1/favoritos", {"tmdb_id": 603, "tipo": "movie", "titulo": "Matrix"})
        status, dados = self._get("/v1/backup")
        self.assertEqual(status, 200)
        self.assertIn("preferencias", dados)
        self.assertEqual(dados["favoritos"]["itens"]["tmdb:movie:603"]["chave"], "tmdb:movie:603")

    def test_raiz_abre_studio_com_dois_embeds_de_exemplo(self):
        requisicao = urllib.request.Request(self.url + "/")
        with urllib.request.urlopen(requisicao, timeout=5) as resposta:
            pagina = resposta.read().decode("utf-8")
            self.assertEqual(resposta.status, 200)
            self.assertIn("text/html", resposta.headers.get("Content-Type", ""))
            self.assertIn("frame-src 'self'", resposta.headers.get("Content-Security-Policy", ""))
        for asset in ("/assets/app.css", "/assets/app.js"):
            self.assertRegex(pagina, re.escape(asset) + r"[?]v=[a-f0-9]{12}")
        self.assertIn('id="panel-player"', pagina)
        self.assertIn('id="panel-docs"', pagina)
        self.assertIn("Stranger Things", pagina)
        self.assertIn("Clube da Luta", pagina)
        self.assertIn("tmdb:tv:66732", pagina)
        self.assertIn("TMDB 550", pagina)
        self.assertIn('id="player-frame"', pagina)
        self.assertIn('data-example="fight-club"', pagina)
        self.assertIn("image.tmdb.org/t/p/w1280/56v2KjBlU4XaOv9rVYEQypROD7P.jpg", pagina)
        self.assertIn("image.tmdb.org/t/p/w1280/rr7E0NoGKxvbkb89eR1GwfoYjpA.jpg", pagina)
        self.assertIn("/api/v1/embed/movie/{tmdb_id}", pagina)
        self.assertIn("/api/v1/embed/series/{tmdb_id}", pagina)
        with urllib.request.urlopen(self.url + "/assets/app.js", timeout=5) as resposta:
            script = resposta.read().decode("utf-8")
        self.assertIn("/embed/series/66732?season=1&episode=1", script)
        self.assertIn("/embed/movie/550", script)
        self.assertIn("function snippetFor(example", script)

        requisicao = urllib.request.Request(self.url + "/docs")
        with urllib.request.urlopen(requisicao, timeout=5) as resposta:
            self.assertIn("id=\"panel-docs\"", resposta.read().decode("utf-8"))

    def test_assets_da_interface_sao_servidos(self):
        for caminho, tipo in (
            ("/assets/app.css", "text/css"),
            ("/assets/app.js", "text/javascript"),
        ):
            with self.subTest(caminho=caminho):
                requisicao = urllib.request.Request(self.url + caminho + "?v=0123456789ab")
                with urllib.request.urlopen(requisicao, timeout=5) as resposta:
                    self.assertEqual(resposta.status, 200)
                    self.assertIn(tipo, resposta.headers.get("Content-Type", ""))
                    self.assertGreater(len(resposta.read()), 100)

    def test_embed_tem_endpoints_curto_para_filme_e_serie(self):
        status, filme = self._get("/api/v1/embed/movie/550")
        self.assertEqual(status, 200, filme)
        self.assertEqual(filme["type"], "movie")
        self.assertEqual(filme["embed_url"], self.url + "/embed/movie/550")
        self.assertIn("<iframe", filme["iframe"])

        status, serie = self._get("/api/v1/embed/series/66732?season=1&episode=1")
        self.assertEqual(status, 200, serie)
        self.assertEqual(serie["type"], "tv")
        self.assertEqual(
            serie["embed_url"],
            self.url + "/embed/series/66732?season=1&episode=1",
        )

        identificador = urllib.parse.quote("tmdb:tv:66732", safe="")
        for path, season, episode in (
            ("/embed/movie/550", None, None),
            ("/embed/series/66732?season=1&episode=1", 1, 1),
            (f"/embed/{identificador}", None, None),
        ):
            request = urllib.request.Request(
                self.url + path,
                headers={"Sec-Fetch-Dest": "iframe"},
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                page = response.read().decode("utf-8")
            for asset in ("/assets/player.css", "/assets/hls.min.js", "/assets/player.js"):
                self.assertRegex(page, re.escape(asset) + r"[?]v=[a-f0-9]{12}")
            match = re.search(r"window\.KDKL_PLAYER = (\{.*?\});", page)
            self.assertIsNotNone(match, path)
            config = json.loads(match.group(1))
            if "series" in path or "tmdb%3Atv" in path:
                self.assertEqual(config["type"], "tv")
                self.assertEqual(config["season"], season)
                self.assertEqual(config["episode"], episode)
            else:
                self.assertEqual(config["type"], "movie")

        status, dados = self._get("/api/v1/embed/movie/550?type=tv")
        self.assertEqual(status, 400, dados)
        self.assertEqual(dados["erro"], "validacao")

    def test_api_lista_rotas(self):
        status, dados = self._get("/api")
        self.assertEqual(status, 200)
        self.assertEqual(dados["servico"], "kdkl-api")
        caminhos = {rota["caminho"] for rota in dados["rotas"]}
        chaves = [(rota["metodo"], rota["caminho"]) for rota in dados["rotas"]]
        self.assertEqual(len(chaves), len(set(chaves)))
        self.assertIn("/v1/busca?q=termo", caminhos)
        self.assertIn("/api/v1/search?q=termo", caminhos)
        self.assertIn("/api/v1/embed/movie/{tmdb_id}", caminhos)
        self.assertIn("/api/v1/embed/series/{tmdb_id}?season=1&episode=1", caminhos)

    def test_api_publica_continua_aberta_e_api_privada_exige_chave(self):
        self.config.api_chave = "chave-privada"
        status, dados = self._get("/api/v1/content/tmdb%3Amovie%3A603")
        self.assertEqual(status, 200, dados)
        self.assertEqual(dados["ids"]["tmdb"], 603)
        self.assertNotIn("refs", dados)
        with urllib.request.urlopen(self.url + "/", timeout=5) as resposta:
            self.assertEqual(resposta.status, 200)
            self.assertIn("text/html", resposta.headers.get("Content-Type", ""))

        status, dados = self._get("/v1/provedores")
        self.assertEqual(status, 401, dados)
        status, dados = self._get("/api", {})
        self.assertEqual(status, 200, dados)
        self.assertTrue(dados["autenticacao_privada"])
        self.assertEqual(dados["rotas"], dados["rotas_publicas"])

    def test_api_publica_resolve_url_tmdb_codificada(self):
        url = urllib.parse.quote(
            "https://www.themoviedb.org/movie/603-the-matrix", safe="",
        )
        status, dados = self._get(f"/api/v1/resolve/{url}")
        self.assertEqual(status, 200, dados)
        self.assertEqual(dados["id"], "tmdb:movie:603")

    def test_player_retorna_503_em_vez_de_502_se_todas_as_fontes_falham(self):
        self.alfa.falhar = True
        self.beta.falhar = True
        self.gama.falhar = True
        identifier = urllib.parse.quote("tmdb:movie:603", safe="")
        request = urllib.request.Request(
            f"{self.url}/embed/{identifier}",
            headers={"Sec-Fetch-Dest": "iframe"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            pagina = response.read().decode("utf-8")
        match = re.search(r"window\.KDKL_PLAYER = (\{.*?\});", pagina)
        self.assertIsNotNone(match)
        config_player = json.loads(match.group(1))

        status, dados = self._get(
            f"/api/v1/playback/{identifier}?type=movie",
            {"X-KDKL-Embed-Token": config_player["token"]},
        )
        self.assertEqual(status, 503, dados)
        self.assertEqual(dados["erro"], "servico_indisponivel")
        self.assertIn("fontes de reprodução", dados["mensagem"])
        self.assertEqual(dados["diagnostico"], "fontes_indisponiveis")
        self.assertTrue(dados["proxima_acao"])
        self.assertTrue(dados["requisicao_id"])

    def test_playback_503_orienta_configuracao_tmdb_sem_expor_detalhe(self):
        request = urllib.request.Request(
            self.url + "/embed/movie/550",
            headers={"Sec-Fetch-Dest": "iframe"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            page = response.read().decode("utf-8")
        match = re.search(r"window\.KDKL_PLAYER = (\{.*?\});", page)
        self.assertIsNotNone(match)
        player_config = json.loads(match.group(1))
        identifier = urllib.parse.quote("tmdb:movie:550", safe="")
        upstream_detail = "fontes sem vínculo; configure TMDB_API_KEY ou TMDB_BEARER; private-provider-secret"
        failure = ProvedorIndisponivel("unificado", "sem faixa", detalhe=upstream_detail)

        with mock.patch.object(self.registro.reproducao, "tocar", side_effect=failure):
            status, dados = self._get(
                f"/api/v1/playback/{identifier}?type=movie",
                {"X-KDKL-Embed-Token": player_config["token"]},
            )
        self.assertEqual(status, 503, dados)
        self.assertEqual(dados["diagnostico"], "metadados_necessarios")
        self.assertIn("TMDB_API_KEY", dados["proxima_acao"])
        self.assertNotIn("private-provider-secret", json.dumps(dados))
        self.assertNotIn("detalhe", dados)

    def test_health_publico_e_rotas_de_liveness(self):
        for path in ("/api/v1/health", "/health/live", "/health/ready"):
            with self.subTest(path=path):
                status, dados = self._get(path)
                self.assertEqual(status, 200, dados)
                self.assertIn(dados["status"], {"ok", "ready"})

    def test_player_so_responde_dentro_de_iframe(self):
        url = self.url + "/embed/tmdb%3Amovie%3A603"
        request = urllib.request.Request(url)
        try:
            urllib.request.urlopen(request, timeout=5)
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 403)
            self.assertIn("iframe", exc.read().decode("utf-8"))
        else:
            self.fail("o player deve rejeitar navegação fora de iframe")

        request = urllib.request.Request(url, headers={"Sec-Fetch-Dest": "iframe"})
        with urllib.request.urlopen(request, timeout=5) as response:
            self.assertEqual(response.status, 200)
            self.assertIn("window.KDKL_PLAYER", response.read().decode("utf-8"))

    def test_playback_publico_requer_token_do_embed(self):
        status, dados = self._get("/api/v1/playback/tmdb%3Amovie%3A603?type=movie")
        self.assertEqual(status, 403, dados)
        self.assertEqual(dados["erro"], "acesso_negado")

    def test_api_publica_rejeita_chamada_excessiva(self):
        handler = self.servidor.RequestHandlerClass
        handler.public_api.limitador.limite = 1
        status, _ = self._get("/api/v1/search?q=matrix")
        self.assertEqual(status, 200)
        status, dados = self._get("/api/v1/search?q=matrix")
        self.assertEqual(status, 429, dados)
        self.assertEqual(dados["erro"], "limite_requisicoes")
        requisicao = urllib.request.Request(self.url + "/api/v1/search?q=matrix")
        with self.assertRaises(urllib.error.HTTPError) as contexto:
            urllib.request.urlopen(requisicao, timeout=5)
        self.assertEqual(contexto.exception.code, 429)
        self.assertEqual(contexto.exception.headers.get("Retry-After"), "60")
        self.assertEqual(contexto.exception.headers.get("X-RateLimit-Limit"), "1")

    def test_saude(self):
        status, dados = self._get("/v1/saude")
        self.assertEqual(status, 200)
        self.assertTrue(dados["ok"])
        self.assertEqual(len(dados["provedores"]), 3)

    def test_busca(self):
        status, dados = self._get("/v1/busca?q=matrix&tmdb=0")
        self.assertEqual(status, 200)
        self.assertEqual(dados["total"], 1)
        self.assertEqual(sorted(dados["resultados"][0]["fontes"]), ["alfa", "beta", "gama"])

    def test_titulo(self):
        status, dados = self._get("/v1/titulo/tmdb/movie/603?tmdb=0")
        self.assertEqual(status, 200)
        self.assertEqual(dados["titulo"], "Matrix")

    def test_tocar(self):
        status, dados = self._get("/v1/tocar?tmdb_id=603&tipo=movie&verificar=0&audio=dublado")
        self.assertEqual(status, 200)
        self.assertIn("recomendada", dados)
        self.assertIn("servidores", dados)
        self.assertGreaterEqual(len(dados["faixas"]), 2)
        self.assertEqual(dados["servidores"][0]["nome"], "Servidor Principal")
        self.assertTrue(dados["servidor_principal"]["principal"])
        self.assertEqual(dados["audio_solicitado"], "dublado")

    def test_progresso_e_historico(self):
        status, dados = self._post("/v1/progresso", {
            "tmdb_id": 603, "tipo": "movie", "posicao": 900, "duracao": 8160,
            "provedor": "alfa", "ref": {"id": "a1"}, "titulo": "Matrix", "ano": 1999,
            "enviar": True,
        })
        self.assertEqual(status, 201)
        chave = dados["historico"]["chave"]
        self.assertTrue(dados["envio"]["ok"])
        status, dados = self._get("/v1/continuar")
        self.assertEqual(status, 200)
        self.assertEqual(dados["itens"][0]["chave"], chave)

        requisicao = urllib.request.Request(
            self.url + "/v1/historico/" + chave, method="DELETE",
        )
        with urllib.request.urlopen(requisicao, timeout=5) as resposta:
            self.assertEqual(resposta.status, 200)

    def test_vinculo_manual_e_identidade(self):
        status, dados = self._post("/v1/vinculos", {
            "tmdb_id": 603, "tipo": "movie", "provedor": "gama",
            "ref": {"id": "g1"}, "confianca": 0.9, "fonte": "teste-http",
        })
        self.assertEqual(status, 201)
        self.assertIn("gama", dados["provedores"])
        status, dados = self._get("/v1/identidade/movie/603")
        self.assertEqual(status, 200)
        self.assertTrue(dados["consistente"])

    def test_rota_inexistente(self):
        status, dados = self._get("/v1/nao-existe")
        self.assertEqual(status, 404)
        self.assertEqual(dados["erro"], "rota")

    def test_chave_de_api(self):
        self.config.api_chave = "segredo"
        status, _ = self._get("/v1/provedores")
        self.assertEqual(status, 401)
        status, dados = self._get("/v1/provedores", {"X-API-Key": "segredo"})
        self.assertEqual(status, 200)
        self.assertEqual(len(dados["provedores"]), 3)

    def test_progresso_rejeita_numeros_e_booleanos_invalidos(self):
        base = {"tmdb_id": 603, "tipo": "movie", "provedor": "alfa", "ref": {"id": "a1"}}
        for extra in (
            {"posicao": -1},
            {"posicao": "nan"},
            {"duracao": -5},
            {"concluido": "talvez"},
            {"tmdb_id": True},
        ):
            with self.subTest(extra=extra):
                status, dados = self._post("/v1/progresso", {**base, **extra})
                self.assertEqual(status, 400, dados)

    def test_tocar_rejeita_verificar_e_limite_invalidos(self):
        status, dados = self._get("/v1/tocar?tmdb_id=603&tipo=movie&verificar=talvez")
        self.assertEqual(status, 400, dados)
        status, dados = self._get("/v1/tocar?tmdb_id=603&tipo=movie&limite=0")
        self.assertEqual(status, 400, dados)

    def test_vinculos_paginacao_e_total_filtrado(self):
        status, dados = self._get("/v1/vinculos?tipo=movie&limite=1")
        self.assertEqual(status, 200)
        self.assertEqual(dados["total"], 1)
        self.assertEqual(dados["offset"], 0)
        self.assertEqual(dados["limite"], 1)
        self.assertEqual(len(dados["itens"]), 1)

        status, dados = self._get("/v1/vinculos?tipo=movie&limite=1&offset=1")
        self.assertEqual(status, 200)
        self.assertEqual(dados["total"], 1)
        self.assertEqual(dados["offset"], 1)
        self.assertEqual(dados["itens"], [])

    def test_compressao_e_identificador_de_requisicao(self):
        self.registro.grafo.registrar(
            tmdb_id=999, tipo="movie", provedor="alfa", ref={"id": "a999"},
            titulo="T" * 2000, confianca=0.9, verificado=True,
        )
        requisicao = urllib.request.Request(
            self.url + "/v1/backup", headers={"Accept-Encoding": "gzip"},
        )
        with urllib.request.urlopen(requisicao, timeout=5) as resposta:
            self.assertEqual(resposta.status, 200)
            self.assertEqual(resposta.headers.get("Content-Encoding"), "gzip")
            self.assertEqual(len(resposta.headers.get("X-Request-ID")), 16)
            corpo = gzip.decompress(resposta.read())
        self.assertEqual(json.loads(corpo.decode("utf-8"))["schema"], "kdkl/backup/v1")

    def test_erro_inclui_identificador_de_requisicao(self):
        status, dados = self._get("/v1/tocar")
        self.assertEqual(status, 400)
        self.assertEqual(len(dados["requisicao_id"]), 16)

    def test_url_servidor_para_bind_curinga_e_ipv6(self):
        self.assertEqual(_url_servidor("0.0.0.0", 8787), "http://127.0.0.1:8787")
        self.assertEqual(_url_servidor("::", 8787), "http://[::1]:8787")
        self.assertEqual(_url_servidor("::1", 8787), "http://[::1]:8787")

    def test_sonda_bloqueia_destino_privado(self):
        url = urllib.parse.quote("http://127.0.0.1/", safe="")
        status, dados = self._get("/v1/sonda?url=" + url)
        self.assertEqual(status, 400, dados)
        self.assertIn("privado", dados["mensagem"])

    def test_json_invalido(self):
        requisicao = urllib.request.Request(
            self.url + "/v1/progresso", data=b"{nao-e-json}",
            headers={"Content-Type": "application/json"}, method="POST",
        )
        try:
            urllib.request.urlopen(requisicao, timeout=5)
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 400)
        else:
            self.fail("esperava 400")