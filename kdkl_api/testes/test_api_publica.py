"""Tests for public identity, embed-session and playback boundaries."""

from __future__ import annotations

import json
import re
import unittest

from ..api.identificadores import parsear_identificador
from ..api.limites import LimitadorJanela
from ..api.publica import APIPublica
from ..api.tokens import TokenEmbed
from ..erros import ErroAcessoNegado, ErroValidacao
from .test_fusao import BaseFusao


class TestIdentificadoresPublicos(unittest.TestCase):
    def test_aceita_tmdb_numerico_e_canonico(self):
        self.assertEqual(parsear_identificador("603", "movie").valor, 603)
        self.assertEqual(parsear_identificador("tmdb:tv:1622").tipo, "tv")
        self.assertEqual(parsear_identificador("tmdb:603", "filme").tipo, "movie")

    def test_aceita_imdb_com_ou_sem_prefixo(self):
        self.assertEqual(parsear_identificador("tt0133093").origem, "imdb")
        self.assertEqual(parsear_identificador("imdb:TT0133093", "movie").valor, "tt0133093")

    def test_exige_tipo_para_tmdb_numerico(self):
        with self.assertRaises(ErroValidacao):
            parsear_identificador("603")

    def test_rejeita_ids_malformados_e_tipo_contraditorio(self):
        for value in ("", "tt-no-id", "tmdb:movie:0", "tmdb:tv:603:extra"):
            with self.subTest(value=value), self.assertRaises(ErroValidacao):
                parsear_identificador(value, "movie" if value == "603" else None)
        with self.assertRaises(ErroValidacao):
            parsear_identificador("tmdb:tv:603", "movie")

    def test_aceita_urls_de_titulo_tmdb_e_imdb(self):
        imdb = parsear_identificador(
            "https://www.imdb.com/title/TT0133093/?ref_=fn_al_tt_1#title"
        )
        self.assertEqual((imdb.origem, imdb.valor, imdb.tipo), ("imdb", "tt0133093", None))

        filme = parsear_identificador("https://www.themoviedb.org/movie/603-the-matrix")
        self.assertEqual((filme.origem, filme.valor, filme.tipo), ("tmdb", 603, "movie"))

        serie = parsear_identificador("themoviedb.org/tv/66732-stranger-things")
        self.assertEqual((serie.origem, serie.valor, serie.tipo), ("tmdb", 66732, "tv"))

        codificada = parsear_identificador(
            "https%3A%2F%2Fwww.imdb.com%2Ftitle%2Ftt0133093"
        )
        self.assertEqual(codificada.valor, "tt0133093")

    def test_urls_tmdb_validam_origem_tipo_e_esquema(self):
        with self.assertRaises(ErroValidacao):
            parsear_identificador("https://www.themoviedb.org/tv/66732", "movie")
        for value in (
            "https://example.com/title/tt0133093",
            "https://evil@www.imdb.com/title/tt0133093",
            "https://www.imdb.com:8443/title/tt0133093",
            "ftp://www.imdb.com/title/tt0133093",
        ):
            with self.subTest(value=value), self.assertRaises(ErroValidacao):
                parsear_identificador(value)


class TestTokenEmbed(unittest.TestCase):
    def test_token_tem_escopo_e_expira(self):
        signer = TokenEmbed("chave de teste suficientemente longa", ttl_seconds=60)
        token = signer.criar(
            identidade="tmdb:movie:603", tipo="movie", temporada=None, episodio=None, agora=100,
        )
        claims = signer.verificar(
            token,
            identidade="tmdb:movie:603",
            tipo="movie",
            temporada=None,
            episodio=None,
            agora=120,
        )
        self.assertEqual(claims["exp"], 160)
        with self.assertRaises(ErroAcessoNegado):
            signer.verificar(
                token,
                identidade="tmdb:tv:1622",
                tipo="tv",
                temporada=None,
                episodio=None,
                agora=120,
            )
        with self.assertRaises(ErroAcessoNegado):
            signer.verificar(
                token,
                identidade="tmdb:movie:603",
                tipo="movie",
                temporada=None,
                episodio=None,
                agora=160,
            )


class TestLimitePublico(unittest.TestCase):
    def test_janela_deslizante_e_chaves_independentes(self):
        now = [0.0]
        limiter = LimitadorJanela(2, 10, relogio=lambda: now[0])
        self.assertTrue(limiter.verificar("client-a").permitido)
        self.assertTrue(limiter.verificar("client-a").permitido)
        bloqueado = limiter.verificar("client-a")
        self.assertFalse(bloqueado.permitido)
        self.assertEqual(bloqueado.retry_after, 10)
        self.assertTrue(limiter.verificar("client-b").permitido)
        now[0] = 10.1
        self.assertTrue(limiter.verificar("client-a").permitido)


class _TMDBFake:
    configurado = True

    def buscar_por_imdb(self, imdb_id: str, tipo: str | None = None) -> dict:
        self.last_lookup = (imdb_id, tipo)
        return {"tmdb_id": 603, "tipo": "movie", "imdb_id": imdb_id}

    def identificadores_externos(self, tmdb_id: int, tipo: str) -> dict:
        return {"imdb_id": "tt0133093"}

    def detalhes(self, tmdb_id: int, tipo: str) -> dict:
        return {
            "tmdb_id": tmdb_id,
            "tipo": tipo,
            "titulo": "Matrix",
            "titulo_original": "The Matrix",
            "ano": 1999,
            "poster": "https://image.tmdb.org/t/p/w500/matrix.jpg",
            "fundo": "",
            "sinopse": "Uma sinopse de teste.",
            "nota": 8.7,
            "generos": ["Ação"],
            "duracao_min": 136,
            "temporadas": [],
            "elenco": [],
            "original": {"imdb_id": "tt0133093"},
        }


class TestAPIPublica(BaseFusao):
    def setUp(self):
        super().setUp()
        self.config.embed_secret = "segredo-fixo-de-teste"
        self.public = APIPublica(self.registro)

    def test_conteudo_publico_nao_expoe_refs_privadas(self):
        dados = self.public.titulo("tmdb:movie:603")
        self.assertEqual(dados["ids"]["tmdb"], 603)
        self.assertEqual(dados["title"], "Matrix")
        self.assertTrue(dados["availability"]["available"])
        self.assertEqual(dados["availability"]["source_count"], 2)
        self.assertNotIn("refs", dados)
        self.assertNotIn("provedores", dados)

    def test_resolve_imdb_usa_cliente_tmdb_privado(self):
        fake = _TMDBFake()
        self.registro.tmdb = fake
        dados = self.public.resolver("imdb:tt0133093")
        self.assertEqual(dados["id"], "tmdb:movie:603")
        self.assertEqual(dados["ids"], {"tmdb": 603, "imdb": "tt0133093"})
        self.assertEqual(fake.last_lookup, ("tt0133093", None))

    def test_resolve_url_imdb_usa_cliente_tmdb_privado(self):
        fake = _TMDBFake()
        self.registro.tmdb = fake
        dados = self.public.resolver("https://www.imdb.com/title/tt0133093/")
        self.assertEqual(dados["id"], "tmdb:movie:603")
        self.assertEqual(fake.last_lookup, ("tt0133093", None))

    def test_busca_publica_remove_refs_e_nomes_de_provedor(self):
        dados = self.public.buscar("matrix", limite=10)
        self.assertEqual(dados["total"], 1)
        item = dados["results"][0]
        self.assertEqual(item["ids"]["tmdb"], 603)
        self.assertNotIn("refs", item)
        self.assertNotIn("fontes", item)

    def test_embed_exige_iframe_e_reproduz_com_sessao_assinada(self):
        with self.assertRaises(ErroAcessoNegado):
            self.public.renderizar_player("tmdb:movie:603", query={}, headers={"Host": "api.example"})

        pagina, csp = self.public.renderizar_player(
            "tmdb:movie:603",
            query={},
            headers={"Host": "api.example", "Sec-Fetch-Dest": "iframe"},
        )
        self.assertIn("frame-ancestors", csp)
        match = re.search(r"window\.KDKL_PLAYER = (\{.*?\});", pagina)
        self.assertIsNotNone(match)
        config = json.loads(match.group(1))
        self.assertEqual(config["identifier"], "tmdb:movie:603")
        self.assertTrue(config["token"])

        playback = self.public.reproduzir(
            "tmdb:movie:603",
            tipo="movie",
            temporada=None,
            episodio=None,
            qualidade=None,
            audio=None,
            limite=10,
            verificar=False,
            token=config["token"],
        )
        self.assertEqual(playback["ids"]["tmdb"], 603)
        self.assertGreaterEqual(len(playback["streams"]), 2)
        self.assertNotIn("provedor", playback["streams"][0])
        self.assertNotIn("ref", playback["streams"][0])

    def test_embed_movie_series_usa_rotas_curta_e_snippet_compativel(self):
        headers = {"Host": "api.example"}
        movie = self.public.criar_embed(
            "550", tipo="movie", temporada=None, episodio=None, headers=headers,
        )
        self.assertEqual(movie["embed_url"], "http://api.example/embed/movie/550")
        self.assertIn('src="http://api.example/embed/movie/550"', movie["iframe"])

        series = self.public.criar_embed(
            "66732", tipo="tv", temporada=1, episodio=1, headers=headers,
        )
        self.assertEqual(
            series["embed_url"],
            "http://api.example/embed/series/66732?season=1&episode=1",
        )
        self.assertEqual(series["type"], "tv")

    def test_embed_token_nao_autoriza_outro_conteudo(self):
        pagina, _ = self.public.renderizar_player(
            "tmdb:movie:603",
            query={},
            headers={"Host": "api.example", "Sec-Fetch-Dest": "iframe"},
        )
        config = json.loads(re.search(r"window\.KDKL_PLAYER = (\{.*?\});", pagina).group(1))
        with self.assertRaises(ErroAcessoNegado):
            self.public.reproduzir(
                "tmdb:tv:1622",
                tipo="tv",
                temporada=None,
                episodio=None,
                qualidade=None,
                audio=None,
                limite=10,
                verificar=False,
                token=config["token"],
            )

    def test_allowlist_de_embed(self):
        self.config.embed_allowed_origins = ("https://site.example",)
        self.public = APIPublica(self.registro)
        for headers in (
            {
                "Host": "api.example",
                "Sec-Fetch-Dest": "iframe",
                "Referer": "https://outro.example/pagina",
            },
            {"Host": "api.example", "Sec-Fetch-Dest": "iframe"},
        ):
            with self.subTest(headers=headers), self.assertRaises(ErroAcessoNegado):
                self.public.renderizar_player("tmdb:movie:603", query={}, headers=headers)

        self.config.embed_allowed_origins = ("https://site.example:443",)
        self.public = APIPublica(self.registro)
        pagina, _ = self.public.renderizar_player(
            "tmdb:movie:603",
            query={},
            headers={
                "Host": "api.example",
                "Sec-Fetch-Dest": "iframe",
                "Referer": "https://site.example/pagina",
            },
        )
        self.assertIn("KDKL_PLAYER", pagina)

    def test_allowlist_nao_bloqueia_player_na_origem_da_propria_api(self):
        self.config.embed_allowed_origins = ("https://site.example",)
        self.public = APIPublica(self.registro)
        pagina, _ = self.public.renderizar_player(
            "tmdb:movie:603",
            query={},
            headers={
                "Host": "api.example",
                "Sec-Fetch-Dest": "iframe",
                "Referer": "http://api.example/",
            },
        )
        self.assertIn("KDKL_PLAYER", pagina)


if __name__ == "__main__":
    unittest.main()
