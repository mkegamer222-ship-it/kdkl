"""Cliente mínimo da API v3 do TMDB, opcional e com cache em disco."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from ..config import Configuracao
from ..erros import ErroConfiguracao, ErroNaoEncontrado, ErroTMDB, ErroValidacao
from ..util import ano_valido, primeiro

BASE = "https://api.themoviedb.org/3"
IMAGEM = "https://image.tmdb.org/t/p"


class ClienteTMDB:
    """Metadados oficiais do TMDB (usado para enriquecer a fusão).

    Funciona com API key (v3) ou bearer token (v4). Sem credencial,
    ``configurado`` é falso e a camada de fusão segue apenas com os dados
    nativos dos provedores.
    """

    def __init__(self, config: Configuracao, ttl: int = 86400):
        self.config = config
        self.ttl = ttl
        self._cache_dir = config.caminho("cache", "tmdb")

    @property
    def configurado(self) -> bool:
        return bool(self.config.tmdb_chave or self.config.tmdb_token)

    def _cache(self, chave: str) -> dict | None:
        arquivo = self._cache_dir / (chave + ".json")
        if not arquivo.exists():
            return None
        try:
            dados = json.loads(arquivo.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(dados, dict):
            return None
        try:
            gravado_em = float(dados.get("_gravadoEm", 0))
        except (TypeError, ValueError):
            return None
        if not (gravado_em >= 0) or time.time() - gravado_em > self.ttl:
            return None
        conteudo = dados.get("dados")
        return conteudo if isinstance(conteudo, dict) else None

    def _guardar_cache(self, chave: str, dados: Any) -> None:
        try:
            self._cache_dir.mkdir(parents=True, exist_ok=True)
            arquivo = self._cache_dir / (chave + ".json")
            temporario = arquivo.with_name(arquivo.name + ".tmp")
            temporario.write_text(
                json.dumps({"_gravadoEm": time.time(), "dados": dados}, ensure_ascii=False),
                encoding="utf-8",
            )
            os.replace(temporario, arquivo)
        except OSError:
            # Cache e opcional: uma falha de disco nao deve derrubar a consulta.
            return

    def requisitar(self, caminho: str, params: dict | None = None, ttl: int | None = None) -> dict:
        if not self.configurado:
            raise ErroConfiguracao(
                "TMDB nao configurado: defina TMDB_API_KEY ou TMDB_BEARER",
            )
        parametros = dict(params or {})
        parametros.setdefault("language", self.config.idioma_metadados)
        assinatura = hashlib.sha1(
            json.dumps([caminho, sorted(parametros.items())], ensure_ascii=False).encode()
        ).hexdigest()
        guardado = self._cache(assinatura)
        if guardado is not None:
            return guardado

        parametros_busca = dict(parametros)
        headers = {"Accept": "application/json", "User-Agent": "KDKL-API/2.2.0"}
        if self.config.tmdb_token:
            headers["Authorization"] = f"Bearer {self.config.tmdb_token}"
        else:
            parametros_busca["api_key"] = self.config.tmdb_chave
        url = f"{BASE}/{caminho.lstrip('/')}?" + urllib.parse.urlencode(parametros_busca)
        requisicao = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(requisicao, timeout=self.config.timeout_rede) as resposta:
                dados = json.loads(resposta.read().decode("utf-8"))
            if not isinstance(dados, dict):
                raise ErroTMDB("TMDB devolveu uma resposta inesperada")
        except urllib.error.HTTPError as exc:
            raise ErroTMDB(f"TMDB respondeu HTTP {exc.code} em {caminho}") from exc
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            raise ErroTMDB(f"falha ao consultar o TMDB: {exc}") from exc
        self._guardar_cache(assinatura, dados)
        return dados

    # ------------------------------------------------------------ leitura
    def detalhes(self, tmdb_id: int, tipo: str) -> dict:
        tipo = "tv" if str(tipo).lower() in {"tv", "serie", "series", "show"} else "movie"
        dados = self.requisitar(f"{tipo}/{int(tmdb_id)}")
        return self._normalizar(dados, tipo)

    def temporada(self, tmdb_id: int, numero: int) -> dict:
        dados = self.requisitar(f"tv/{int(tmdb_id)}/season/{int(numero)}")
        episodios = []
        for ep in (dados.get("episodes") if isinstance(dados.get("episodes"), list) else []):
            if not isinstance(ep, dict):
                continue
            episodios.append({
                "numero": ep.get("episode_number"),
                "temporada": ep.get("season_number") or numero,
                "titulo": ep.get("name") or "",
                "sinopse": ep.get("overview") or "",
                "duracao_min": ep.get("runtime"),
                "imagem": self.imagem(ep.get("still_path"), "w300"),
                "nota": ep.get("vote_average"),
            })
        return {"temporada": numero, "titulo": dados.get("name") or "", "episodios": episodios}

    def buscar(self, consulta: str, tipo: str | None = None) -> list[dict]:
        if tipo in {"movie", "tv"}:
            dados = self.requisitar(f"search/{tipo}", {"query": consulta, "include_adult": "false"})
        else:
            dados = self.requisitar("search/multi", {"query": consulta, "include_adult": "false"})
        saida = []
        for item in (dados.get("results") if isinstance(dados.get("results"), list) else []):
            if not isinstance(item, dict):
                continue
            tipo_item = item.get("media_type") or tipo or "movie"
            if tipo_item not in {"movie", "tv"}:
                continue
            if not isinstance(item.get("id"), int) or item["id"] <= 0:
                continue
            saida.append({
                "tmdb_id": item.get("id"),
                "tipo": tipo_item,
                "titulo": item.get("title") or item.get("name") or "",
                "titulo_original": item.get("original_title") or item.get("original_name") or "",
                "ano": ano_valido(str(item.get("release_date") or item.get("first_air_date") or "")[:4]),
                "poster": self.imagem(item.get("poster_path")),
                "sinopse": item.get("overview") or "",
                "nota": item.get("vote_average"),
            })
        return saida

    def buscar_por_imdb(self, imdb_id: str, tipo: str | None = None) -> dict:
        """Resolve an IMDb ``tt...`` id using TMDB's ``/find`` endpoint.

        The API credential is attached only by :meth:`requisitar` and is never
        included in this return value or sent to the browser.
        """
        imdb_id = str(imdb_id or "").strip().lower()
        if not re.fullmatch(r"tt[0-9]{5,12}", imdb_id):
            raise ErroValidacao("ID IMDb inválido; use o formato tt1234567")
        tipo = str(tipo or "").strip().lower() or None
        if tipo not in (None, "movie", "tv"):
            raise ErroValidacao("tipo deve ser movie ou tv")

        encontrados = self.requisitar(
            f"find/{urllib.parse.quote(imdb_id, safe='')}",
            {"external_source": "imdb_id"},
        )
        candidatos: list[dict] = []
        for grupo, tipo_resultado in (("movie_results", "movie"), ("tv_results", "tv")):
            if tipo and tipo != tipo_resultado:
                continue
            itens = encontrados.get(grupo)
            if not isinstance(itens, list):
                continue
            for item in itens:
                if not isinstance(item, dict):
                    continue
                tmdb_id = item.get("id")
                if isinstance(tmdb_id, bool) or not isinstance(tmdb_id, int) or tmdb_id <= 0:
                    continue
                candidatos.append({"tmdb_id": tmdb_id, "tipo": tipo_resultado})

        unicos = {(item["tipo"], item["tmdb_id"]): item for item in candidatos}
        candidatos = list(unicos.values())
        if not candidatos:
            raise ErroNaoEncontrado(f"IMDb {imdb_id} não foi localizado no TMDB")
        if len(candidatos) > 1:
            raise ErroValidacao(
                f"IMDb {imdb_id} corresponde a mais de um tipo; informe type=movie ou type=tv"
            )
        return {**candidatos[0], "imdb_id": imdb_id}

    def identificadores_externos(self, tmdb_id: int, tipo: str) -> dict:
        """Return external IDs associated with one TMDB item, including IMDb."""
        if isinstance(tmdb_id, bool) or not isinstance(tmdb_id, int) or tmdb_id <= 0:
            raise ErroValidacao("tmdb_id precisa ser um inteiro positivo")
        tipo = str(tipo or "").strip().lower()
        if tipo not in ("movie", "tv"):
            raise ErroValidacao("tipo deve ser movie ou tv")
        if tipo == "movie":
            dados = self.requisitar(f"movie/{tmdb_id}")
            return {
                "imdb_id": dados.get("imdb_id"),
                "wikidata_id": (dados.get("external_ids") or {}).get("wikidata_id")
                if isinstance(dados.get("external_ids"), dict) else None,
            }
        dados = self.requisitar(f"tv/{tmdb_id}/external_ids", {})
        return {
            "imdb_id": dados.get("imdb_id"),
            "tvdb_id": dados.get("tvdb_id"),
            "wikidata_id": dados.get("wikidata_id"),
        }

    def imagem(self, caminho: str | None, tamanho: str = "w500") -> str:
        if not caminho:
            return ""
        if str(caminho).startswith("http"):
            return str(caminho)
        return f"{IMAGEM}/{tamanho}{caminho}"

    @staticmethod
    def _normalizar(dados: dict, tipo: str) -> dict:
        titulo = dados.get("title") or dados.get("name") or ""
        original = dados.get("original_title") or dados.get("original_name") or ""
        data = dados.get("release_date") or dados.get("first_air_date") or ""
        temporadas = []
        for temporada in (dados.get("seasons") if isinstance(dados.get("seasons"), list) else []):
            if not isinstance(temporada, dict):
                continue
            numero = temporada.get("season_number")
            if isinstance(numero, int) and numero > 0:
                temporadas.append(numero)
        duracao = dados.get("runtime")
        if not duracao:
            execucao = dados.get("episode_run_time") if isinstance(dados.get("episode_run_time"), list) else []
            duracao = execucao[0] if execucao else None
        creditos = dados.get("credits") if isinstance(dados.get("credits"), dict) else {}
        elenco_bruto = creditos.get("cast") if isinstance(creditos.get("cast"), list) else []
        return {
            "tmdb_id": dados.get("id"),
            "tipo": tipo,
            "titulo": titulo,
            "titulo_original": original,
            "ano": ano_valido(str(data)[:4]),
            "poster": ClienteTMDB.imagem(dados.get("poster_path")),
            "fundo": ClienteTMDB.imagem(dados.get("backdrop_path"), "w1280"),
            "sinopse": dados.get("overview") or "",
            "nota": dados.get("vote_average"),
            "generos": [g.get("name") for g in (dados.get("genres") if isinstance(dados.get("genres"), list) else []) if isinstance(g, dict) and g.get("name")],
            "duracao_min": duracao,
            "temporadas": sorted(temporadas),
            "elenco": [p.get("name") for p in elenco_bruto if isinstance(p, dict) and p.get("name")][:10],
            "original": dados,
        }