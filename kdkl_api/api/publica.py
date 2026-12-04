"""Una facade pública y de solo lectura sobre el registro privado de KDKL.

Los endpoints públicos llaman a los servicios de dominio directamente; nunca
hacen una petición HTTP de vuelta a ``/v1`` ni reciben la clave privada. La
respuesta se normaliza para no publicar referencias internas de proveedores.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import secrets
import time
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from .. import __version__
from ..erros import (
    ErroAcessoNegado,
    ErroConfiguracao,
    ErroNaoEncontrado,
    ErroValidacao,
)
from ..modelos import normalizar_tipo
from ..util import agora_iso
from .identificadores import MidiaResolvida, resolver_identificador
from .limites import LimitadorJanela
from .tokens import TokenEmbed

_PACKAGE_DIR = Path(__file__).resolve().parents[1]
_PLAYER_DIR = _PACKAGE_DIR / "player"
_UI_DIR = _PACKAGE_DIR / "ui"
_ASSETS = {
    "/assets/player.css": (_PLAYER_DIR / "player.css", "text/css; charset=utf-8"),
    "/assets/player.js": (_PLAYER_DIR / "player.js", "text/javascript; charset=utf-8"),
    "/assets/hls.min.js": (_PLAYER_DIR / "hls.min.js", "text/javascript; charset=utf-8"),
    "/assets/app.css": (_UI_DIR / "app.css", "text/css; charset=utf-8"),
    "/assets/app.js": (_UI_DIR / "app.js", "text/javascript; charset=utf-8"),
}
_HOST_RE = re.compile(r"^[A-Za-z0-9.:[\]-]{1,255}$")


@lru_cache(maxsize=None)
def _url_asset_versionada(caminho: str) -> str:
    """Inclui hash no URL para invalidar CSS/JS já armazenado pelo navegador."""
    try:
        arquivo, _ = _ASSETS[caminho]
        versao = hashlib.sha256(arquivo.read_bytes()).hexdigest()[:12]
    except OSError as exc:
        raise ErroConfiguracao(f"arquivo estático ausente: {caminho}") from exc
    return f"{caminho}?v={versao}"


def _versionar_assets(pagina: str, caminhos: tuple[str, ...]) -> str:
    for caminho in caminhos:
        pagina = pagina.replace(f'"{caminho}"', f'"{_url_asset_versionada(caminho)}"')
    return pagina


class APIPublica:
    """Public API, iframe embed, per-process limits, and uptime endpoints."""

    def __init__(self, registro):
        self.registro = registro
        self._iniciada_em = time.monotonic()
        self._iniciada_iso = agora_iso()
        secret = (
            registro.config.embed_secret
            or registro.config.api_chave
            or secrets.token_urlsafe(48)
        )
        self._tokens = TokenEmbed(secret, registro.config.embed_token_ttl)
        self.limitador = LimitadorJanela(
            registro.config.public_rate_limit,
            registro.config.public_rate_window,
        )
        self._origens_embed = tuple(
            self._normalizar_origem(origem)
            for origem in registro.config.embed_allowed_origins
            if str(origem).strip()
        )
        self._base_url_configurada = self._normalizar_base_url(
            registro.config.public_base_url
        ) if registro.config.public_base_url else None

    # ------------------------------------------------------------------
    # Health and public search
    def health(self) -> dict:
        return {
            "status": "ok",
            "service": "kdkl-api",
            "version": __version__,
            "uptime_seconds": round(max(0.0, time.monotonic() - self._iniciada_em), 1),
            "started_at": self._iniciada_iso,
            "timestamp": agora_iso(),
        }

    def readiness(self) -> tuple[bool, dict]:
        data_dir = self.registro.config.dados
        try:
            ready = data_dir.is_dir() and data_dir.exists()
        except OSError:
            ready = False
        result = {
            **self.health(),
            "status": "ready" if ready else "not_ready",
            "checks": {"data_directory": ready},
        }
        return ready, result

    def buscar(self, consulta: str, *, tipo: str | None = None, limite: int = 20) -> dict:
        consulta = str(consulta or "").strip()
        if len(consulta) < 2 or len(consulta) > 200:
            raise ErroValidacao("q precisa ter entre 2 e 200 caracteres")
        tipo_normalizado = self._tipo_opcional(tipo)
        if isinstance(limite, bool) or not isinstance(limite, int) or not 1 <= limite <= 50:
            raise ErroValidacao("limit precisa estar entre 1 e 50")

        resposta = self.registro.busca.buscar(
            consulta,
            limite=limite,
            incluir_tmdb=self.registro.tmdb.configurado,
        )
        resultados = []
        for item in resposta.get("resultados") or []:
            item_tipo = normalizar_tipo(item.get("tipo"))
            if tipo_normalizado and item_tipo != tipo_normalizado:
                continue
            tmdb_id = item.get("tmdb_id")
            if isinstance(tmdb_id, bool) or not isinstance(tmdb_id, int) or tmdb_id <= 0:
                tmdb_id = None
            fontes = item.get("fontes")
            fonte_count = len(fontes) if isinstance(fontes, (list, tuple, set)) else 0
            resultados.append({
                "id": f"tmdb:{item_tipo}:{tmdb_id}" if tmdb_id and item_tipo else item.get("id"),
                "ids": {"tmdb": tmdb_id, "imdb": None},
                "type": item_tipo,
                "title": item.get("titulo") or "",
                "original_title": item.get("titulo_original") or "",
                "year": item.get("ano"),
                "poster": item.get("poster") or "",
                "overview": item.get("sinopse") or "",
                "rating": item.get("nota"),
                "availability": {"available": fonte_count > 0, "source_count": fonte_count},
            })
        return {
            "query": consulta,
            "total": len(resultados),
            "results": resultados,
            "tmdb_enrichment": bool(resposta.get("tmdb_consultado")),
            "partial": bool(resposta.get("avisos")),
        }

    def resolver(self, identifier: str, *, tipo: str | None = None) -> dict:
        media = self._resolver(identifier, tipo)
        if not media.imdb_id:
            media = MidiaResolvida(
                tmdb_id=media.tmdb_id,
                tipo=media.tipo,
                imdb_id=self._imdb_id(media.tmdb_id, media.tipo),
                origem_solicitada=media.origem_solicitada,
            )
        return media.para_dict()

    def titulo(
        self,
        identifier: str,
        *,
        tipo: str | None = None,
        temporada: int | None = None,
    ) -> dict:
        media = self._resolver(identifier, tipo)
        temporada = self._validar_episodio(media.tipo, temporada, None)[0]
        ficha = self.registro.titulos.detalhar(
            media.tmdb_id,
            media.tipo,
            temporada=temporada,
            incluir_episodios=media.tipo == "tv",
            incluir_tmdb=True,
        )
        imdb_id = media.imdb_id or self._imdb_id(media.tmdb_id, media.tipo)
        resumo_tmdb = ficha.get("tmdb") if isinstance(ficha.get("tmdb"), dict) else {}
        disponiveis = ficha.get("disponivel_em")
        fontes = len(disponiveis) if isinstance(disponiveis, (list, tuple, set)) else 0

        episodios = []
        for episodio in ficha.get("episodios") or []:
            if not isinstance(episodio, dict):
                continue
            episodios.append({
                "number": episodio.get("numero"),
                "season": episodio.get("temporada"),
                "title": episodio.get("titulo") or "",
                "overview": episodio.get("sinopse") or "",
                "runtime_seconds": episodio.get("duracao_seg"),
                "poster": episodio.get("poster") or "",
            })

        return {
            "id": media.canonico,
            "ids": {"tmdb": media.tmdb_id, "imdb": imdb_id},
            "type": media.tipo,
            "title": ficha.get("titulo") or resumo_tmdb.get("titulo") or "",
            "original_title": ficha.get("titulo_original") or resumo_tmdb.get("titulo_original") or "",
            "year": ficha.get("ano") or resumo_tmdb.get("ano"),
            "poster": ficha.get("poster") or resumo_tmdb.get("poster") or "",
            "backdrop": ficha.get("fundo") or resumo_tmdb.get("fundo") or "",
            "overview": ficha.get("sinopse") or resumo_tmdb.get("sinopse") or "",
            "rating": ficha.get("nota") if ficha.get("nota") is not None else resumo_tmdb.get("nota"),
            "genres": ficha.get("generos") or resumo_tmdb.get("generos") or [],
            "runtime_minutes": ficha.get("duracao_min") or resumo_tmdb.get("duracao_min"),
            "seasons": ficha.get("temporadas") or resumo_tmdb.get("temporadas") or [],
            "season": temporada,
            "episodes": episodios,
            "availability": {"available": fontes > 0, "source_count": fontes},
        }

    # ------------------------------------------------------------------
    # First-party interface, embed creation and playback
    def renderizar_aplicacao(self) -> tuple[str, str]:
        try:
            pagina = (_UI_DIR / "index.html").read_text(encoding="utf-8")
        except OSError as exc:
            raise ErroConfiguracao("arquivos da interface web não foram encontrados") from exc
        pagina = _versionar_assets(pagina, ("/assets/app.css", "/assets/app.js"))
        csp = (
            "default-src 'self'; "
            "script-src 'self'; style-src 'self'; "
            "img-src 'self' data: https://image.tmdb.org; "
            "connect-src 'self'; frame-src 'self'; "
            "base-uri 'none'; object-src 'none'; form-action 'none'; frame-ancestors 'none'"
        )
        return pagina, csp

    def criar_embed(
        self,
        identifier: str,
        *,
        tipo: str | None,
        temporada: int | None,
        episodio: int | None,
        headers,
    ) -> dict:
        media = self._resolver(identifier, tipo)
        temporada, episodio = self._validar_episodio(media.tipo, temporada, episodio)
        base_url = self._base_url(headers)
        caminho = (
            f"/embed/movie/{media.tmdb_id}"
            if media.tipo == "movie"
            else f"/embed/series/{media.tmdb_id}"
        )
        query: list[tuple[str, str]] = []
        if temporada is not None:
            query.append(("season", str(temporada)))
        if episodio is not None:
            query.append(("episode", str(episodio)))
        suffix = "?" + "&".join(f"{key}={value}" for key, value in query) if query else ""
        embed_url = f"{base_url}{caminho}{suffix}"
        iframe = (
            f'<iframe src="{html.escape(embed_url, quote=True)}" '
            'width="100%" height="480" loading="lazy" '
            'allow="autoplay; fullscreen; picture-in-picture; encrypted-media" '
            'allowfullscreen referrerpolicy="strict-origin-when-cross-origin" '
            'title="KDKL player"></iframe>'
        )
        return {
            "id": media.canonico,
            "ids": {"tmdb": media.tmdb_id, "imdb": media.imdb_id},
            "type": media.tipo,
            "embed_url": embed_url,
            "iframe": iframe,
            "requires_iframe": True,
        }

    def reproduzir(
        self,
        identifier: str,
        *,
        tipo: str | None,
        temporada: int | None,
        episodio: int | None,
        qualidade: int | None,
        audio: str | None,
        limite: int,
        verificar: bool,
        token: str,
    ) -> dict:
        media = self._resolver(identifier, tipo)
        temporada, episodio = self._validar_episodio(media.tipo, temporada, episodio)
        self._tokens.verificar(
            token,
            identidade=media.canonico,
            tipo=media.tipo,
            temporada=temporada,
            episodio=episodio,
        )
        if isinstance(limite, bool) or not isinstance(limite, int) or not 1 <= limite <= 20:
            raise ErroValidacao("limit precisa estar entre 1 e 20")
        if isinstance(qualidade, bool) or (qualidade is not None and not isinstance(qualidade, int)):
            raise ErroValidacao("quality precisa ser um número de resolução")

        dados = self.registro.reproducao.tocar(
            media.tmdb_id,
            media.tipo,
            temporada=temporada,
            episodio=episodio,
            qualidade=qualidade,
            audio=audio,
            limite_faixas=limite,
            verificar=verificar,
        )
        # A lista de servidores resumida traz só a melhor faixa de cada provedor.
        # O player precisa receber todas as faixas já ranqueadas para poder tentar
        # outro CDN/qualidade do mesmo provedor se a primeira URL falhar.
        candidatos = dados.get("faixas") or dados.get("servidores") or []
        streams = []
        for indice, item in enumerate(candidatos):
            if not isinstance(item, dict):
                continue
            url = self._validar_url_stream(item.get("url"))
            if not url:
                continue
            legendas = []
            for legenda in item.get("legendas") or []:
                if not isinstance(legenda, dict):
                    continue
                legenda_url = self._validar_url_stream(legenda.get("url"))
                if not legenda_url:
                    continue
                legendas.append({
                    "url": legenda_url,
                    "language": legenda.get("idioma") or "",
                    "label": legenda.get("rotulo") or legenda.get("idioma") or "Legenda",
                    "format": legenda.get("formato") or "",
                })
            streams.append({
                "id": f"server-{indice + 1}",
                "label": item.get("nome") or ("Servidor Principal" if indice == 0 else f"Servidor {indice}"),
                "url": url,
                "quality": item.get("qualidade"),
                "audio": item.get("audio_rotulo") or item.get("audio") or "",
                "media_type": item.get("midia") or self._inferir_tipo_midia(url),
                "expires_at": item.get("expira_em"),
                "subtitles": legendas,
            })
        if not streams:
            raise ErroNaoEncontrado("nenhuma faixa reproduzível está disponível no momento")

        imdb_id = media.imdb_id or self._imdb_id(media.tmdb_id, media.tipo)
        return {
            "id": media.canonico,
            "ids": {"tmdb": media.tmdb_id, "imdb": imdb_id},
            "type": media.tipo,
            "title": dados.get("titulo") or "",
            "season": dados.get("temporada"),
            "episode": dados.get("episodio"),
            "streams": streams,
            "recommended": streams[0]["id"],
            "resume": self._public_resume(dados.get("retomar")),
            "expires_at": int(time.time()) + self.registro.config.embed_token_ttl,
        }

    def renderizar_player(self, identifier: str, *, query: dict[str, str], headers) -> tuple[str, str]:
        destino = (headers.get("Sec-Fetch-Dest") or "").strip().lower()
        if destino != "iframe":
            raise ErroAcessoNegado("este player precisa ser carregado dentro de um iframe")
        origem_propria = self._origem_requisicao(headers) if self._origens_embed else None
        self._validar_origem_pai(headers.get("Referer") or "", origem_propria)

        media = self._resolver(identifier, query.get("type") or query.get("tipo"))
        temporada = self._parametro_inteiro(query, "season", "temporada", minimo=0)
        episodio = self._parametro_inteiro(query, "episode", "episodio", minimo=1)
        temporada, episodio = self._validar_episodio(media.tipo, temporada, episodio)
        token = self._tokens.criar(
            identidade=media.canonico,
            tipo=media.tipo,
            temporada=temporada,
            episodio=episodio,
        )
        player_config = {
            "identifier": media.canonico,
            "type": media.tipo,
            "season": temporada,
            "episode": episodio,
            "token": token,
            "tokenTtl": self.registro.config.embed_token_ttl,
        }
        json_config = json.dumps(player_config, ensure_ascii=True, separators=(",", ":"))
        json_config = json_config.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
        nonce = secrets.token_urlsafe(18)
        try:
            template = (_PLAYER_DIR / "index.html").read_text(encoding="utf-8")
        except OSError as exc:
            raise ErroConfiguracao("arquivos do player não foram encontrados") from exc
        pagina = template.replace("{{NONCE}}", nonce).replace("{{PLAYER_CONFIG}}", json_config)
        pagina = _versionar_assets(
            pagina,
            ("/assets/player.css", "/assets/hls.min.js", "/assets/player.js"),
        )
        csp = (
            "default-src 'none'; "
            f"script-src 'self' 'nonce-{nonce}'; "
            "style-src 'self'; "
            "img-src 'self' data: https://image.tmdb.org https:; "
            "media-src blob: data: http: https:; "
            "connect-src 'self' http: https:; "
            f"frame-ancestors {self._frame_ancestors()}; "
            "base-uri 'none'; object-src 'none'; form-action 'none'"
        )
        return pagina, csp

    def asset(self, path: str) -> tuple[bytes, str] | None:
        asset = _ASSETS.get(path)
        if not asset:
            return None
        arquivo, content_type = asset
        try:
            return arquivo.read_bytes(), content_type
        except OSError as exc:
            raise ErroConfiguracao(f"arquivo estático ausente: {arquivo.name}") from exc

    def csp_erro(self) -> str:
        return (
            "default-src 'none'; style-src 'unsafe-inline'; "
            f"frame-ancestors {self._frame_ancestors()}; base-uri 'none'"
        )

    def pagina_erro(self, mensagem: str) -> str:
        return (
            "<!doctype html><html lang=\"pt-BR\"><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<title>KDKL Player</title><body style=\"margin:0;background:#080c14;color:#eef2ff;"
            "font:16px system-ui;display:grid;place-items:center;min-height:100vh\">"
            "<main style=\"max-width:34rem;padding:2rem;text-align:center\">"
            "<p style=\"color:#56e0c4;text-transform:uppercase;letter-spacing:.18em\">KDKL PLAYER</p>"
            f"<h1>Player indisponível</h1><p>{html.escape(str(mensagem))}</p>"
            "</main></body></html>"
        )

    # ------------------------------------------------------------------
    # Internal helpers
    def _resolver(self, identifier: str, tipo: str | None) -> MidiaResolvida:
        return resolver_identificador(self.registro, identifier, tipo)

    @staticmethod
    def _tipo_opcional(tipo: str | None) -> str | None:
        if tipo in (None, ""):
            return None
        normalizado = normalizar_tipo(tipo)
        if normalizado not in {"movie", "tv"}:
            raise ErroValidacao("type deve ser movie ou tv")
        return normalizado

    @classmethod
    def _validar_episodio(
        cls,
        tipo: str,
        temporada: int | None,
        episodio: int | None,
    ) -> tuple[int | None, int | None]:
        if temporada is not None and (
            isinstance(temporada, bool) or not isinstance(temporada, int) or temporada < 0
        ):
            raise ErroValidacao("season precisa ser um inteiro maior ou igual a zero")
        if temporada is not None and temporada > 100:
            raise ErroValidacao("season não pode ser maior que 100")
        if episodio is not None and (
            isinstance(episodio, bool) or not isinstance(episodio, int) or episodio < 1
        ):
            raise ErroValidacao("episode precisa ser um inteiro positivo")
        if episodio is not None and episodio > 1000:
            raise ErroValidacao("episode não pode ser maior que 1000")
        if tipo == "movie" and (temporada is not None or episodio is not None):
            raise ErroValidacao("season e episode só podem ser usados com type=tv")
        if tipo == "tv" and episodio is not None and temporada is None:
            temporada = 1
        return temporada, episodio

    @staticmethod
    def _parametro_inteiro(
        query: dict[str, str],
        nome_en: str,
        nome_pt: str,
        *,
        minimo: int,
    ) -> int | None:
        valor = query.get(nome_en)
        if valor in (None, ""):
            valor = query.get(nome_pt)
        if valor in (None, ""):
            return None
        try:
            numero = int(valor)
        except (TypeError, ValueError) as exc:
            raise ErroValidacao(f"{nome_en} precisa ser inteiro") from exc
        if numero < minimo:
            raise ErroValidacao(f"{nome_en} precisa ser maior ou igual a {minimo}")
        return numero

    def _imdb_id(self, tmdb_id: int, tipo: str) -> str | None:
        if not self.registro.tmdb.configurado:
            return None
        try:
            externo = self.registro.tmdb.identificadores_externos(tmdb_id, tipo)
        except Exception:  # noqa: BLE001 - IDs externos são enriquecimento opcional
            return None
        imdb_id = externo.get("imdb_id") if isinstance(externo, dict) else None
        return str(imdb_id).lower() if imdb_id else None

    @staticmethod
    def _public_resume(resume) -> dict | None:
        if not isinstance(resume, dict):
            return None
        return {
            "position_seconds": resume.get("posicao"),
            "duration_seconds": resume.get("duracao"),
            "percent": resume.get("percentual"),
            "completed": resume.get("concluido"),
            "updated_at": resume.get("atualizadoEm"),
        }

    @staticmethod
    def _validar_url_stream(valor) -> str | None:
        texto = str(valor or "").strip()
        if not texto or len(texto) > 8192 or any(ord(char) < 32 for char in texto):
            return None
        try:
            partes = urlsplit(texto)
            if partes.scheme not in {"http", "https"} or not partes.hostname:
                return None
            if partes.username or partes.password:
                return None
            _ = partes.port
        except ValueError:
            return None
        return texto

    @staticmethod
    def _inferir_tipo_midia(url: str) -> str:
        caminho = urlsplit(url).path.lower()
        if ".m3u8" in caminho:
            return "hls"
        if ".mpd" in caminho:
            return "dash"
        return "mp4"

    def _origem_requisicao(self, headers) -> str:
        host = str(headers.get("Host") or "").strip()
        if not _HOST_RE.fullmatch(host):
            raise ErroConfiguracao("não foi possível determinar a origem da requisição")
        proto = "http"
        if self.registro.config.trust_proxy:
            forwarded = str(headers.get("X-Forwarded-Proto") or "").split(",", 1)[0].strip().lower()
            if forwarded in {"http", "https"}:
                proto = forwarded
        return self._normalizar_origem(f"{proto}://{host}")

    def _base_url(self, headers) -> str:
        if self._base_url_configurada:
            return self._base_url_configurada
        return self._origem_requisicao(headers)

    @staticmethod
    def _normalizar_base_url(valor: str) -> str:
        texto = str(valor or "").strip().rstrip("/")
        try:
            partes = urlsplit(texto)
            if (
                partes.scheme not in {"http", "https"}
                or not partes.hostname
                or partes.username
                or partes.password
                or partes.query
                or partes.fragment
            ):
                raise ValueError
            _ = partes.port
        except ValueError as exc:
            raise ErroConfiguracao("KDKL_PUBLIC_BASE_URL precisa ser uma URL http(s) válida") from exc
        return texto

    @staticmethod
    def _normalizar_origem(valor: str) -> str:
        texto = str(valor or "").strip().rstrip("/")
        try:
            partes = urlsplit(texto)
            if (
                partes.scheme not in {"http", "https"}
                or not partes.hostname
                or partes.username
                or partes.password
                or partes.path
                or partes.query
                or partes.fragment
            ):
                raise ValueError
            esquema = partes.scheme.lower()
            numero_porta = partes.port
            if (esquema == "https" and numero_porta == 443) or (esquema == "http" and numero_porta == 80):
                numero_porta = None
            porta = f":{numero_porta}" if numero_porta else ""
            host = partes.hostname.lower()
            if ":" in host and not host.startswith("["):
                host = f"[{host}]"
            return f"{esquema}://{host}{porta}"
        except ValueError as exc:
            raise ErroConfiguracao(
                f"origem inválida em KDKL_EMBED_ALLOWED_ORIGINS: {valor}"
            ) from exc

    def _validar_origem_pai(self, referer: str, origem_propria: str | None = None) -> None:
        if not self._origens_embed:
            return
        if not referer or len(referer) > 4096:
            raise ErroAcessoNegado("este domínio não está autorizado a incorporar o player")
        try:
            partes = urlsplit(referer)
            esquema = partes.scheme.lower()
            numero_porta = partes.port
            if (esquema == "https" and numero_porta == 443) or (esquema == "http" and numero_porta == 80):
                numero_porta = None
            porta = f":{numero_porta}" if numero_porta else ""
            host = (partes.hostname or "").lower()
            if ":" in host and not host.startswith("["):
                host = f"[{host}]"
            origem = f"{esquema}://{host}{porta}"
        except ValueError:
            origem = ""
        if origem not in self._origens_embed and origem != origem_propria:
            raise ErroAcessoNegado("este domínio não está autorizado a incorporar o player")

    def _frame_ancestors(self) -> str:
        if self._origens_embed:
            return " ".join(("'self'", *self._origens_embed))
        # O navegador só permite pais HTTP(S); o endpoint continua exigindo
        # Sec-Fetch-Dest: iframe e a configuração pode restringir domínios.
        return "'self' http: https:"
