"""Servidor HTTP da KDKL API (somente biblioteca padrão)."""

from __future__ import annotations

import gzip
import hmac
import json
import math
import secrets
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from . import __version__
from .api import APIPublica
from .api_publica import DOCS_HTML, ENDPOINTS, RoteadorPublico
from .config import Configuracao
from .erros import (
    ErroAcessoNegado,
    ErroConfiguracao,
    ErroLimiteRequisicoes,
    ErroNaoEncontrado,
    ErroUnificado,
    ErroValidacao,
    ProvedorIndisponivel,
)
from .modelos import Referencia, normalizar_tipo
from .registro import Registro
from .util import detectar_qualidade, flutuante, sondar_url, validar_url_sonda

ROTAS_PUBLICAS = [
    ("GET", "/", "interface do player e documentação simplificada"),
    ("GET", "/docs", "documentação simplificada"),
    ("GET", "/api", "índice JSON das rotas"),
    ("GET", "/health/live", "liveness probe"),
    ("GET", "/health/ready", "readiness probe para Render"),
    ("GET", "/api/v1/health", "saude publica do servico"),
    ("GET", "/api/v1/search?q=termo", "busca publica"),
    ("GET", "/api/v1/resolve/{identifier}", "resolve TMDB/IMDb para a identidade canonica"),
    ("GET", "/api/v1/content/{identifier}", "metadados publicos por TMDB ou IMDb"),
    ("GET", "/api/v1/embed/movie/{tmdb_id}", "gera embed para um filme"),
    ("GET", "/api/v1/embed/series/{tmdb_id}?season=1&episode=1", "gera embed para um episódio"),
    ("GET", "/api/v1/embed/{identifier}", "rota compatível para IDs TMDB/IMDb"),
    ("GET", "/api/v1/playback/{identifier}", "fontes; requer token emitido dentro do iframe"),
    ("GET", "/v2/docs", "playground interativo da API v2"),
    ("GET", "/v2/openapi.json", "especificação OpenAPI v2"),
    ("GET", "/embed/movie/{tmdb_id}", "player de filme; exige iframe"),
    ("GET", "/embed/series/{tmdb_id}?season=1&episode=1", "player de série; exige iframe"),
    ("GET", "/embed/{identifier}", "rota compatível do player; exige iframe"),
]

ROTAS = [
    ("GET", "/v1/saude", "saude dos provedores + grafo"),
    ("GET", "/v2", "índice da API pública v2"),
    ("GET", "/v2/health", "estado resumido da API pública v2"),
    ("GET", "/v2/search?q=termo", "busca federada paginada"),
    ("GET", "/v2/media/{type}/{id}", "metadados, disponibilidade e seções opcionais"),
    ("GET", "/v2/media/{type}/{id}/playback", "reprodução com fontes alternativas"),
    ("GET", "/v2/media/{type}/{id}/availability", "cobertura agregada"),
    ("GET", "/v2/resolve/{type}/{id}", "metadados + disponibilidade + reprodução"),
    ("GET", "/v1/saude/reproducao", "teste ponta a ponta em titulos multi-fonte"),
    ("GET", "/v1/provedores", "provedores, disponibilidade e cobertura"),
    ("GET", "/v1/estatisticas", "estatisticas gerais"),
    ("GET", "/v1/busca?q=termo", "busca federada com deduplicacao"),
    ("GET", "/v1/titulo/tmdb/{tipo}/{id}", "ficha fundida por TMDB"),
    ("GET", "/v1/titulo/{provedor}/{ref}", "ficha de um provedor especifico"),
    ("GET", "/v1/tocar?tmdb_id=..&tipo=..", "reproducao federada com ranking"),
    ("GET", "/v1/tocar/{provedor}/{ref}", "reproducao direta sem vinculo"),
    ("POST", "/v1/progresso", "grava progresso e opcionalmente envia ao provedor"),
    ("GET", "/v1/continuar", "retomada unificada"),
    ("GET", "/v1/historico", "historico recente"),
    ("POST", "/v1/historico/sincronizar", "reenvia progresso aos provedores"),
    ("DELETE", "/v1/historico/{chave}", "remove uma entrada do historico"),
    ("GET", "/v1/disponibilidade", "matriz de disponibilidade"),
    ("GET", "/v1/lacunas", "titulos ausentes em cada catalogo"),
    ("GET", "/v1/vinculos?q=..&offset=0", "grafo de vinculos TMDB paginado"),
    ("POST", "/v1/vinculos", "cria/atualiza um vinculo"),
    ("POST", "/v1/vinculos/sincronizar", "importa mapas dos provedores"),
    ("GET", "/v1/vinculos/sugerir", "sugere vinculos por similaridade"),
    ("GET", "/v1/identidade/{tipo}/{id}", "triangula titulo/ano entre fontes"),
    ("GET", "/v1/conflitos", "mesmo titulo apontando para TMDB diferente"),
    ("GET", "/v1/sonda?url=..", "testa uma URL de midia (Range)"),
    ("GET", "/v1/preferencias", "qualidade e audio prioritarios"),
    ("POST", "/v1/preferencias", "atualiza preferencias de qualidade/audio"),
    ("POST", "/v1/preferencias/redefinir", "volta as preferencias padrao"),
    ("GET", "/v1/favoritos", "lista de favoritos/minha lista"),
    ("POST", "/v1/favoritos", "adiciona ou atualiza um favorito"),
    ("DELETE", "/v1/favoritos/{chave}", "remove um favorito"),
    ("GET", "/v1/comparar?tmdb_id=..&tipo=..", "compara qualidade/audio por provedor"),
    ("GET", "/v1/backup", "exporta grafo, historico, preferencias e favoritos"),
]


def _booleano(valor: Any, padrao: bool | None = True) -> bool | None:
    """Converte booleanos de verdade, em vez de aceitar qualquer texto como falso."""
    if valor is None or valor == "":
        return padrao
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, int) and valor in (0, 1):
        return bool(valor)
    if isinstance(valor, str):
        texto = valor.strip().lower()
        if texto in {"1", "true", "sim", "yes", "on", "verdadeiro"}:
            return True
        if texto in {"0", "false", "nao", "não", "no", "off", "falso"}:
            return False
    raise ErroValidacao("valor booleano invalido")


class Servidor(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class Manipulador(BaseHTTPRequestHandler):
    server_version = f"KDKLAPI/{__version__}"
    sys_version = ""
    timeout = 30
    registro: Registro
    public_api: APIPublica
    _request_id = ""

    # -------------------------------------------------------------- infra
    def log_message(self, formato: str, *args) -> None:  # noqa: A003
        identificador = self._request_id or "sem-id"
        sys.stderr.write(
            "%s [%s] - %s\n" % (self.address_string(), identificador, formato % args)
        )

    @staticmethod
    def _rota_publica(caminho: str) -> bool:
        return (
            caminho in {"/", "/docs", "/api", "/health/live", "/health/ready"}
            or caminho.startswith("/api/v1/")
            or caminho.startswith("/embed/")
            or caminho.startswith("/assets/")
        )

    def _autorizado(self, caminho: str) -> bool:
        # The public facade has its own short-lived embed permission. It must
        # never receive the private KDKL_CHAVE used by the internal API.
        if self._rota_publica(caminho):
            return True
        chave = self.registro.config.api_chave
        if not chave:
            return True
        enviada = self.headers.get("X-API-Key") or ""
        autorizacao = self.headers.get("Authorization") or ""
        if autorizacao.lower().startswith("bearer "):
            enviada = autorizacao[7:].strip()
        return hmac.compare_digest(enviada.encode("utf-8"), chave.encode("utf-8"))

    def _roteador_v2(self) -> RoteadorPublico:
        roteador = getattr(self.server, "roteador_publico", None)
        if roteador is None:
            roteador = RoteadorPublico(self.registro)
            self.server.roteador_publico = roteador
        return roteador

    def _despachar_v2(self, metodo: str, caminho: str, consulta: dict[str, str]) -> None:
        status, dados = self._roteador_v2().despachar(
            metodo, caminho, consulta, self._request_id,
        )
        self._responder(status, dados, {"X-API-Version": "2"})

    def _cabecalhos(
        self, status: int, tamanho: int, extras: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(tamanho))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Vary", "Accept-Encoding")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header(
            "Access-Control-Allow-Headers",
            "Content-Type, X-API-Key, X-KDKL-Embed-Token, Authorization, X-Request-ID",
        )
        self.send_header(
            "Access-Control-Expose-Headers",
            "X-Request-ID, X-API-Version, Content-Encoding, X-RateLimit-Limit, X-RateLimit-Remaining, Retry-After",
        )
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("X-Request-ID", self._request_id or "sem-id")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        for nome, valor in (extras or {}).items():
            self.send_header(nome, valor)
        self.end_headers()

    def _responder(
        self,
        status: int,
        dados: Any,
        cabecalhos: dict[str, str] | None = None,
    ) -> None:
        corpo = json.dumps(dados, ensure_ascii=False, default=str).encode("utf-8")
        extras: dict[str, str] = dict(getattr(self, "_rate_headers", {}) or {})
        extras.update(cabecalhos or {})
        aceita_gzip = "gzip" in (self.headers.get("Accept-Encoding") or "").lower()
        if aceita_gzip and len(corpo) >= 1024:
            comprimido = gzip.compress(corpo, compresslevel=6, mtime=0)
            if len(comprimido) < len(corpo):
                corpo = comprimido
                extras["Content-Encoding"] = "gzip"
        self._cabecalhos(status, len(corpo), extras)
        self.wfile.write(corpo)

    def _responder_html(
        self,
        status: int,
        html: str,
        csp: str | None = None,
        extras: dict[str, str] | None = None,
    ) -> None:
        corpo = html.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Request-ID", self._request_id or "sem-id")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Content-Security-Policy", csp or "default-src 'none'; frame-ancestors 'none'")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        for nome, valor in (extras or {}).items():
            self.send_header(nome, valor)
        self.end_headers()
        self.wfile.write(corpo)

    def _responder_bytes(
        self,
        status: int,
        corpo: bytes,
        content_type: str,
        *,
        cache_control: str = "public, max-age=86400",
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", cache_control)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Request-ID", self._request_id or "sem-id")
        self.end_headers()
        self.wfile.write(corpo)

    def _erro_publico(self, exc: Exception) -> None:
        request_id = self._request_id or "sem-id"
        if isinstance(exc, ErroValidacao):
            self._responder(exc.status_http, {
                "erro": exc.codigo,
                "mensagem": exc.mensagem,
                "requisicao_id": request_id,
            })
            return
        if isinstance(exc, ErroAcessoNegado):
            self._responder(exc.status_http, {
                "erro": exc.codigo,
                "mensagem": exc.mensagem,
                "requisicao_id": request_id,
            })
            return
        if isinstance(exc, ErroLimiteRequisicoes):
            self._responder(
                exc.status_http,
                {
                    "erro": exc.codigo,
                    "mensagem": exc.mensagem,
                    "requisicao_id": request_id,
                },
                {"Retry-After": str(exc.detalhe or "60")},
            )
            return
        if isinstance(exc, ErroNaoEncontrado):
            self._responder(404, {
                "erro": "nao_encontrado",
                "mensagem": "conteúdo não encontrado ou indisponível",
                "requisicao_id": request_id,
            })
            return
        if isinstance(exc, ErroConfiguracao):
            self._responder(503, {
                "erro": "configuracao",
                "mensagem": "serviço de catálogo não configurado; confira as variáveis de ambiente necessárias",
                "requisicao_id": request_id,
            })
            return
        if isinstance(exc, ProvedorIndisponivel):
            detalhe = str(getattr(exc, "detalhe", "") or "")
            requer_metadados = "configure tmdb_api_key" in detalhe.lower() or "tmdb_bearer" in detalhe.lower()
            proxima_acao = (
                "Configure TMDB_API_KEY ou TMDB_BEARER, ou sincronize os vínculos para buscar fontes alternativas."
                if requer_metadados
                else "Verifique a disponibilidade das fontes configuradas e tente novamente."
            )
            if detalhe:
                self.log_error("playback sem fontes (%s): %s", request_id, detalhe[:1200])
            self._responder(503, {
                "erro": "servico_indisponivel",
                "mensagem": "as fontes de reprodução estão temporariamente indisponíveis; tente novamente mais tarde",
                "diagnostico": "metadados_necessarios" if requer_metadados else "fontes_indisponiveis",
                "proxima_acao": proxima_acao,
                "requisicao_id": request_id,
            })
            return
        if isinstance(exc, ErroUnificado):
            status = exc.status_http if exc.status_http in {401, 403, 429, 503} else 502
            self._responder(status, {
                "erro": "servico_indisponivel",
                "mensagem": "um serviço de catálogo está temporariamente indisponível",
                "requisicao_id": request_id,
            })
            return
        self.log_error("erro inesperado na API pública: %s", type(exc).__name__)
        self._responder(500, {
            "erro": "interno",
            "mensagem": "erro interno do serviço público",
            "requisicao_id": request_id,
        })

    def _erro(self, exc: Exception) -> None:
        if isinstance(exc, ErroUnificado):
            dados = exc.para_dict()
            dados.setdefault("requisicao_id", self._request_id or "sem-id")
            self._responder(exc.status_http, dados)
            return
        self.log_error("erro inesperado: %s", type(exc).__name__)
        self._responder(500, {
            "erro": "interno",
            "mensagem": "erro interno do servidor",
            "requisicao_id": self._request_id or "sem-id",
        })

    def _corpo(self) -> dict:
        transferencia = (self.headers.get("Transfer-Encoding") or "").strip().lower()
        bruto_tamanho = self.headers.get("Content-Length")
        if transferencia:
            raise ErroValidacao("use Content-Length em vez de Transfer-Encoding")
        if bruto_tamanho in (None, ""):
            return {}
        try:
            tamanho = int(bruto_tamanho)
        except (TypeError, ValueError) as exc:
            raise ErroValidacao("Content-Length invalido") from exc
        if tamanho < 0:
            raise ErroValidacao("Content-Length invalido")
        if tamanho == 0:
            return {}
        if tamanho > 2 * 1024 * 1024:
            raise ErroValidacao("corpo grande demais (limite de 2 MiB)")
        bruto = self.rfile.read(tamanho)
        if len(bruto) != tamanho:
            raise ErroValidacao("corpo incompleto")
        try:
            dados = json.loads(bruto.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
            raise ErroValidacao(f"JSON invalido: {exc}") from exc
        if not isinstance(dados, dict):
            raise ErroValidacao("o corpo precisa ser um objeto JSON")
        return dados

    def _consulta(self) -> dict[str, str]:
        partes = urllib.parse.urlparse(self.path)
        if len(partes.query) > 8192:
            raise ErroValidacao("consulta grande demais")
        return {chave: valores[-1] for chave, valores in urllib.parse.parse_qs(partes.query).items()}

    def _caminho(self) -> str:
        if len(self.path) > 8192:
            raise ErroValidacao("url grande demais")
        return urllib.parse.urlparse(self.path).path.rstrip("/") or "/"

    def _inteiro(
        self, valor: Any, nome: str, obrigatorio: bool = False,
        minimo: int | None = None, maximo: int | None = None,
    ) -> int | None:
        if valor in (None, ""):
            if obrigatorio:
                raise ErroValidacao(f"informe {nome}")
            return None
        if isinstance(valor, bool):
            raise ErroValidacao(f"{nome} precisa ser inteiro")
        try:
            numero = int(valor)
        except (TypeError, ValueError) as exc:
            raise ErroValidacao(f"{nome} precisa ser inteiro") from exc
        if minimo is not None and numero < minimo:
            raise ErroValidacao(f"{nome} precisa ser maior ou igual a {minimo}")
        if maximo is not None and numero > maximo:
            raise ErroValidacao(f"{nome} precisa ser menor ou igual a {maximo}")
        return numero

    def _flutuante(
        self, valor: Any, nome: str, obrigatorio: bool = False,
        minimo: float | None = None, maximo: float | None = None,
    ) -> float | None:
        if valor in (None, ""):
            if obrigatorio:
                raise ErroValidacao(f"informe {nome}")
            return None
        if isinstance(valor, bool):
            raise ErroValidacao(f"{nome} precisa ser numero")
        try:
            numero = float(valor)
        except (TypeError, ValueError) as exc:
            raise ErroValidacao(f"{nome} precisa ser numero") from exc
        if not math.isfinite(numero):
            raise ErroValidacao(f"{nome} precisa ser finito")
        if minimo is not None and numero < minimo:
            raise ErroValidacao(f"{nome} precisa ser maior ou igual a {minimo}")
        if maximo is not None and numero > maximo:
            raise ErroValidacao(f"{nome} precisa ser menor ou igual a {maximo}")
        return numero

    @staticmethod
    def _qualidade(valor: Any) -> int | None:
        if valor in (None, ""):
            return None
        qualidade = detectar_qualidade(valor)
        if qualidade is None:
            raise ErroValidacao("qualidade invalida (use 480, 720, 1080, 2160, 4k...)")
        return qualidade

    @staticmethod
    def _lista_texto(valor: Any, nome: str, limite: int = 50) -> list[str]:
        if valor in (None, ""):
            return []
        if isinstance(valor, str):
            itens = [parte.strip() for parte in valor.split(",") if parte.strip()]
        elif isinstance(valor, (list, tuple)):
            itens = []
            for item in valor:
                if not isinstance(item, str):
                    raise ErroValidacao(f"{nome} precisa ser uma lista de textos")
                if item.strip():
                    itens.append(item.strip())
        else:
            raise ErroValidacao(f"{nome} precisa ser uma lista de textos")
        saida = []
        for item in itens:
            if item not in saida:
                saida.append(item)
        if len(saida) > limite:
            raise ErroValidacao(f"{nome} aceita no maximo {limite} itens")
        return saida

    # ------------------------------------------------------------ verbos
    def do_OPTIONS(self) -> None:  # noqa: N802
        self._request_id = secrets.token_hex(8)
        self._cabecalhos(204, 0)

    def do_GET(self) -> None:  # noqa: N802
        self._despachar("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._despachar("POST")

    def do_DELETE(self) -> None:  # noqa: N802
        self._despachar("DELETE")

    def _despachar(self, metodo: str) -> None:
        self._request_id = secrets.token_hex(8)
        self._rate_headers: dict[str, str] = {}
        caminho = "/"
        consulta: dict[str, str] = {}
        try:
            caminho = self._caminho()
            consulta = self._consulta()

            # O playground e o documento OpenAPI são públicos; os endpoints de
            # dados da v2 continuam sujeitos a KDKL_CHAVE quando configurada.
            if caminho == "/v2/docs":
                if metodo != "GET":
                    self._responder(
                        405,
                        {
                            "data": None,
                            "error": {
                                "code": "method_not_allowed",
                                "message": "método não permitido",
                                "request_id": self._request_id,
                            },
                            "meta": {
                                "request_id": self._request_id,
                                "api_version": "2",
                                "took_ms": 0.0,
                            },
                        },
                        {"X-API-Version": "2", "Allow": "GET"},
                    )
                    return
                self._responder_html(
                    200,
                    DOCS_HTML,
                    csp=(
                        "default-src 'self'; script-src 'unsafe-inline'; "
                        "style-src 'unsafe-inline'; img-src data:; connect-src 'self'; "
                        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
                    ),
                    extras={"X-API-Version": "2"},
                )
                return
            if caminho == "/v2/openapi.json":
                self._despachar_v2(metodo, caminho, consulta)
                return
            if caminho == "/v2" or caminho.startswith("/v2/"):
                if not self._autorizado(caminho):
                    self._responder(
                        401,
                        {
                            "data": None,
                            "error": {
                                "code": "unauthorized",
                                "message": "informe X-API-Key ou Bearer",
                                "request_id": self._request_id,
                            },
                            "meta": {
                                "request_id": self._request_id,
                                "api_version": "2",
                                "took_ms": 0.0,
                            },
                        },
                        {"X-API-Version": "2", "WWW-Authenticate": "Bearer"},
                    )
                    return
                self._despachar_v2(metodo, caminho, consulta)
                return

            if metodo == "GET" and caminho.startswith("/embed/"):
                limite = self.public_api.limitador.verificar(self._ip_cliente())
                self._rate_headers = {
                    "X-RateLimit-Limit": str(self.public_api.limitador.limite),
                    "X-RateLimit-Remaining": str(limite.restante),
                }
                if not limite.permitido:
                    raise ErroLimiteRequisicoes(
                        "limite de requisições públicas excedido",
                        detalhe=str(limite.retry_after),
                    )
                identificador, consulta_player = self._rota_embed(caminho, consulta)
                pagina, csp = self.public_api.renderizar_player(
                    identificador, query=consulta_player, headers=self.headers,
                )
                self._responder_html(200, pagina, csp)
                return

            if metodo == "GET" and caminho.startswith("/assets/"):
                conteudo = self.public_api.asset(caminho)
                if conteudo is not None:
                    corpo, content_type = conteudo
                    self._responder_bytes(200, corpo, content_type)
                    return

            if not self._autorizado(caminho):
                self._responder(401, {"erro": "nao_autorizado", "mensagem": "informe X-API-Key ou Bearer"})
                return

            if metodo == "GET" and caminho in {"/", "/docs"}:
                pagina, csp = self.public_api.renderizar_aplicacao()
                self._responder_html(200, pagina, csp)
                return

            if metodo == "GET" and caminho in {"/api/v1/health", "/health/live", "/health/ready"}:
                if caminho == "/health/ready":
                    pronto, dados = self.public_api.readiness()
                    self._responder(200 if pronto else 503, dados)
                else:
                    self._responder(200, self.public_api.health())
                return

            if metodo == "GET" and caminho.startswith("/api/v1/") and caminho != "/api/v1/health":
                limite = self.public_api.limitador.verificar(self._ip_cliente())
                self._rate_headers = {
                    "X-RateLimit-Limit": str(self.public_api.limitador.limite),
                    "X-RateLimit-Remaining": str(limite.restante),
                }
                if not limite.permitido:
                    raise ErroLimiteRequisicoes(
                        "limite de requisições públicas excedido",
                        detalhe=str(limite.retry_after),
                    )

            if metodo == "GET" and caminho == "/api":
                rotas = ROTAS_PUBLICAS if self.registro.config.api_chave else ROTAS_PUBLICAS + ROTAS
                self._responder(200, {
                    "servico": "kdkl-api",
                    "versao": __version__,
                    "rotas_publicas": [
                        {"metodo": m, "caminho": c, "descricao": d}
                        for m, c, d in ROTAS_PUBLICAS
                    ],
                    "rotas": [
                        {"metodo": m, "caminho": c, "descricao": d}
                        for m, c, d in rotas
                    ],
                    "autenticacao_privada": bool(self.registro.config.api_chave),
                })
                return

            if metodo == "GET" and caminho.startswith("/api/v1/"):
                resultado = self._rotear_publico(caminho, consulta)
            else:
                resultado = self._rotear(metodo, caminho, consulta)
            if resultado is None:
                self._responder(404, {"erro": "rota", "mensagem": f"rota não encontrada: {metodo} {caminho}"})
                return
            status, dados = resultado
            self._responder(status, dados)
        except Exception as exc:  # noqa: BLE001
            if caminho.startswith("/embed/"):
                status = exc.status_http if isinstance(exc, ErroUnificado) else 500
                if isinstance(exc, (ErroValidacao, ErroAcessoNegado, ErroNaoEncontrado)):
                    mensagem = exc.mensagem
                else:
                    mensagem = "o serviço de catálogo está temporariamente indisponível"
                self._responder_html(
                    status,
                    self.public_api.pagina_erro(mensagem),
                    self.public_api.csp_erro(),
                )
            elif self._rota_publica(caminho):
                self._erro_publico(exc)
            else:
                self._erro(exc)

    @staticmethod
    def _rota_embed(caminho: str, consulta: dict[str, str]) -> tuple[str, dict[str, str]]:
        """Aceita as rotas curtas e mantém compatibilidade com /embed/{id}."""
        restante = caminho[len("/embed/"):]
        segmentos = restante.split("/")
        if len(segmentos) == 2 and segmentos[0] in {"movie", "series"}:
            tipo = "movie" if segmentos[0] == "movie" else "tv"
            parametros = dict(consulta)
            tipo_informado = parametros.get("type") or parametros.get("tipo")
            if tipo_informado and normalizar_tipo(tipo_informado) != tipo:
                raise ErroValidacao("o tipo da rota não corresponde ao parâmetro type")
            parametros["type"] = tipo
            return urllib.parse.unquote(segmentos[1]), parametros
        return urllib.parse.unquote(restante), dict(consulta)

    def _ip_cliente(self) -> str:
        endereco = str(self.client_address[0] if self.client_address else "desconhecido")
        if not self.registro.config.trust_proxy:
            return endereco
        encaminhado = str(self.headers.get("X-Forwarded-For") or "").split(",")
        if encaminhado:
            candidato = encaminhado[-1].strip()
            if candidato and len(candidato) <= 64:
                return candidato
        return endereco

    def _rotear_publico(self, caminho: str, q: dict[str, str]):
        tipo = q.get("type") or q.get("tipo")
        if caminho == "/api/v1/search":
            return 200, self.public_api.buscar(
                q.get("q") or q.get("query") or "",
                tipo=tipo,
                limite=self._inteiro(q.get("limit") or q.get("limite"), "limit", minimo=1, maximo=50) or 20,
            )

        prefixo_embed = "/api/v1/embed/"
        if caminho.startswith(prefixo_embed):
            segmentos_embed = caminho[len(prefixo_embed):].split("/")
            if len(segmentos_embed) == 2 and segmentos_embed[0] in {"movie", "series"}:
                tipo_embed = "movie" if segmentos_embed[0] == "movie" else "tv"
                if tipo and normalizar_tipo(tipo) != tipo_embed:
                    raise ErroValidacao("o tipo da rota não corresponde ao parâmetro type")
                return 200, self.public_api.criar_embed(
                    urllib.parse.unquote(segmentos_embed[1]),
                    tipo=tipo_embed,
                    temporada=self._inteiro(q.get("season") or q.get("temporada"), "season", minimo=0, maximo=100),
                    episodio=self._inteiro(q.get("episode") or q.get("episodio"), "episode", minimo=1, maximo=1000),
                    headers=self.headers,
                )

        prefixo = "/api/v1/"
        caminho_relativo = caminho[len(prefixo):]
        recurso, separador, identificador_codificado = caminho_relativo.partition("/")
        if not separador or not identificador_codificado:
            return None
        identificador = urllib.parse.unquote(identificador_codificado)

        if recurso == "resolve":
            return 200, self.public_api.resolver(identificador, tipo=tipo)
        if recurso == "content":
            return 200, self.public_api.titulo(
                identificador,
                tipo=tipo,
                temporada=self._inteiro(q.get("season") or q.get("temporada"), "season", minimo=0, maximo=100),
            )
        if recurso == "embed":
            return 200, self.public_api.criar_embed(
                identificador,
                tipo=tipo,
                temporada=self._inteiro(q.get("season") or q.get("temporada"), "season", minimo=0, maximo=100),
                episodio=self._inteiro(q.get("episode") or q.get("episodio"), "episode", minimo=1, maximo=1000),
                headers=self.headers,
            )
        if recurso == "playback":
            return 200, self.public_api.reproduzir(
                identificador,
                tipo=tipo,
                temporada=self._inteiro(q.get("season") or q.get("temporada"), "season", minimo=0, maximo=100),
                episodio=self._inteiro(q.get("episode") or q.get("episodio"), "episode", minimo=1, maximo=1000),
                qualidade=self._qualidade(q.get("quality") or q.get("qualidade")),
                audio=q.get("audio"),
                limite=self._inteiro(q.get("limit") or q.get("limite"), "limit", minimo=1, maximo=20) or 10,
                verificar=_booleano(q.get("verify") or q.get("verificar"), False),
                token=self.headers.get("X-KDKL-Embed-Token") or "",
            )
        return None

    @staticmethod
    def _ids(valor: str | None) -> list[dict]:
        if not valor:
            return []
        itens = []
        vistos = set()
        for parte in str(valor).split(","):
            parte = parte.strip()
            if not parte:
                continue
            pedacos = parte.split(":")
            if len(pedacos) == 3 and pedacos[0] == "tmdb":
                tipo, identificador = pedacos[1], pedacos[2]
            elif len(pedacos) == 2:
                tipo, identificador = pedacos[0], pedacos[1]
            else:
                raise ErroValidacao(f"id invalido: {parte} (use tmdb:movie:603)")
            if tipo not in ("movie", "tv"):
                raise ErroValidacao(f"tipo invalido em {parte}")
            try:
                tmdb_id = int(identificador)
            except (TypeError, ValueError) as exc:
                raise ErroValidacao(f"id invalido: {parte}") from exc
            if tmdb_id <= 0:
                raise ErroValidacao(f"id precisa ser positivo: {parte}")
            if (tipo, tmdb_id) in vistos:
                continue
            vistos.add((tipo, tmdb_id))
            itens.append({"tmdb_id": tmdb_id, "tipo": tipo})
            if len(itens) > 200:
                raise ErroValidacao("no maximo 200 ids por consulta")
        return itens

    # ------------------------------------------------------------ rotas
    def _rotear(self, metodo: str, caminho: str, q: dict[str, str]):
        registro = self.registro
        if metodo == "GET" and caminho == "/v1/saude":
            return 200, registro.saude.verificar(q.get("provedores"))
        if metodo == "GET" and caminho == "/v1/saude/reproducao":
            return 200, registro.saude.teste_reproducao(
                self._inteiro(q.get("limite"), "limite", minimo=1, maximo=20) or 3,
            )
        if metodo == "GET" and caminho == "/v1/provedores":
            estatisticas = registro.grafo.estatisticas()
            return 200, {
                "provedores": [
                    {
                        **item,
                        "vinculos": estatisticas["por_provedor"].get(item["nome"], 0),
                    }
                    for item in registro.disponiveis()
                ],
                "preferencia": list(registro.config.preferencia),
                "grafo": estatisticas,
                "tmdb": {"configurado": registro.tmdb.configurado},
            }
        if metodo == "GET" and caminho == "/v1/estatisticas":
            return 200, registro.estatisticas()
        if metodo == "GET" and caminho == "/v1/busca":
            return 200, registro.busca.buscar(
                q.get("q") or q.get("consulta") or "",
                provedores=q.get("provedores"),
                limite=self._inteiro(q.get("limite"), "limite", minimo=1, maximo=100),
                incluir_tmdb=_booleano(q.get("tmdb"), True),
            )
        if metodo == "GET" and caminho == "/v1/tocar":
            return 200, registro.reproducao.tocar(
                self._inteiro(q.get("tmdb_id"), "tmdb_id", obrigatorio=True, minimo=1),
                q.get("tipo") or "movie",
                temporada=self._inteiro(q.get("temporada"), "temporada", minimo=0),
                episodio=self._inteiro(q.get("episodio"), "episodio", minimo=1),
                qualidade=self._qualidade(q.get("qualidade")),
                provedores=q.get("provedores"),
                verificar=_booleano(q.get("verificar")),
                limite_faixas=self._inteiro(q.get("limite"), "limite", minimo=1, maximo=100) or 10,
                audio=q.get("audio"),
            )
        if metodo == "GET" and caminho == "/v1/continuar":
            return 200, {
                "itens": registro.historico.continuar(
                    self._inteiro(q.get("limite"), "limite", minimo=1, maximo=200) or 20,
                    q.get("tipo"),
                ),
                "resumo": registro.historico.resumo(),
            }
        if metodo == "GET" and caminho == "/v1/historico":
            return 200, {
                "itens": registro.historico.recentes(
                    self._inteiro(q.get("limite"), "limite", minimo=1, maximo=500) or 50,
                    q.get("tipo"),
                ),
                "resumo": registro.historico.resumo(),
            }
        if metodo == "GET" and caminho == "/v1/disponibilidade":
            itens = self._ids(q.get("ids"))
            if itens:
                return 200, registro.disponibilidade.matriz(
                    itens, temporada=self._inteiro(q.get("temporada"), "temporada", minimo=0),
                )
            if q.get("tipo") or q.get("limite"):
                limite = self._inteiro(q.get("limite"), "limite", minimo=1, maximo=1000) or 100
                entradas = registro.grafo.listar(tipo=q.get("tipo"), limite=limite)
                itens = []
                for entrada in entradas:
                    if not isinstance(entrada, dict):
                        continue
                    tmdb_id = entrada.get("tmdb_id")
                    tipo_entrada = normalizar_tipo(entrada.get("tipo"))
                    if (
                        isinstance(tmdb_id, int)
                        and not isinstance(tmdb_id, bool)
                        and tmdb_id > 0
                        and tipo_entrada in ("movie", "tv")
                    ):
                        itens.append({"tmdb_id": tmdb_id, "tipo": tipo_entrada})
                return 200, registro.disponibilidade.matriz(
                    itens,
                    temporada=self._inteiro(q.get("temporada"), "temporada", minimo=0),
                )
            return 200, registro.disponibilidade.cobertura()
        if metodo == "GET" and caminho == "/v1/lacunas":
            return 200, registro.disponibilidade.lacunas(
                tipo=q.get("tipo"),
                limite=self._inteiro(q.get("limite"), "limite", minimo=1, maximo=1000) or 50,
                temporada=self._inteiro(q.get("temporada"), "temporada", minimo=0),
            )
        if metodo == "GET" and caminho == "/v1/vinculos":
            limite = self._inteiro(q.get("limite"), "limite", minimo=1, maximo=5000) or 100
            deslocamento = self._inteiro(q.get("offset"), "offset", minimo=0, maximo=5000) or 0
            itens = registro.grafo.listar(
                consulta=q.get("q"), tipo=q.get("tipo"), limite=5000,
            )
            return 200, {
                "total": len(itens),
                "offset": deslocamento,
                "limite": limite,
                "itens": itens[deslocamento:deslocamento + limite],
            }
        if metodo == "GET" and caminho == "/v1/vinculos/sugerir":
            return 200, registro.identidade.sugerir(
                tmdb_id=self._inteiro(q.get("tmdb_id"), "tmdb_id", minimo=1),
                tipo=q.get("tipo"),
                provedores=q.get("provedores"),
                limite=self._inteiro(q.get("limite"), "limite", minimo=1, maximo=100) or 10,
            )
        if metodo == "GET" and caminho == "/v1/conflitos":
            conflitos = registro.grafo.conflitos()
            return 200, {"total": len(conflitos), "itens": conflitos}
        if metodo == "GET" and caminho == "/v1/sonda":
            alvo = q.get("url") or ""
            if not alvo:
                raise ErroValidacao("informe url")
            try:
                alvo = validar_url_sonda(alvo, permitir_privada=registro.config.sonda_privada)
            except ValueError as exc:
                raise ErroValidacao(str(exc)) from exc
            return 200, sondar_url(alvo, timeout=registro.config.timeout_probe)
        if metodo == "GET" and caminho == "/v1/backup":
            return 200, {
                "schema": "kdkl/backup/v1",
                "versao": __version__,
                "grafo": registro.grafo.carregar(),
                "historico": registro.historico.carregar(),
                "preferencias": registro.preferencias.carregar(),
                "favoritos": registro.favoritos.carregar(),
            }
        if metodo == "GET" and caminho == "/v1/preferencias":
            return 200, registro.preferencias.para_dict()
        if metodo == "POST" and caminho == "/v1/preferencias":
            return 200, registro.preferencias.atualizar(self._corpo())
        if metodo == "POST" and caminho == "/v1/preferencias/redefinir":
            return 200, registro.preferencias.redefinir()
        if metodo == "GET" and caminho == "/v1/favoritos":
            return 200, registro.favoritos.para_dict(
                tipo=q.get("tipo"),
                limite=self._inteiro(q.get("limite"), "limite", minimo=1, maximo=1000) or 100,
            )
        if metodo == "POST" and caminho == "/v1/favoritos":
            dados = self._corpo()
            provedores = self._lista_texto(dados.get("provedores"), "provedores")
            item = registro.favoritos.adicionar(
                tmdb_id=self._inteiro(dados.get("tmdb_id"), "tmdb_id", obrigatorio=True, minimo=1),
                tipo=dados.get("tipo"),
                titulo=dados.get("titulo") or "",
                ano=dados.get("ano"),
                poster=dados.get("poster") or "",
                nota=dados.get("nota"),
                provedores=provedores,
                observacao=dados.get("observacao") or "",
            )
            return 201, item
        if metodo == "GET" and caminho == "/v1/comparar":
            return 200, registro.comparador.comparar(
                self._inteiro(q.get("tmdb_id"), "tmdb_id", obrigatorio=True, minimo=1),
                q.get("tipo") or "movie",
                temporada=self._inteiro(q.get("temporada"), "temporada", minimo=0),
                episodio=self._inteiro(q.get("episodio"), "episodio", minimo=1),
                provedores=q.get("provedores"),
                audio=q.get("audio"),
                verificar=_booleano(q.get("verificar"), False),
            )
        if metodo == "POST" and caminho == "/v1/vinculos/sincronizar":
            dados = self._corpo()
            return 200, registro.sincronizar(
                incluir_exemplos=_booleano(dados.get("incluir_exemplos"), True),
            )
        if metodo == "POST" and caminho == "/v1/vinculos":
            dados = self._corpo()
            confianca = flutuante(dados.get("confianca"), 0.99)
            if confianca is None or not 0 <= confianca <= 1:
                raise ErroValidacao("confianca precisa ser um numero entre 0 e 1")
            entrada = registro.identidade.vincular(
                self._inteiro(dados.get("tmdb_id"), "tmdb_id", obrigatorio=True, minimo=1),
                dados.get("tipo") or "movie",
                dados.get("provedor") or "",
                dados.get("ref") or dados.get("id") or "",
                temporada=self._inteiro(dados.get("temporada"), "temporada", minimo=0),
                confianca=confianca,
                verificado=_booleano(dados.get("verificado"), True),
                fonte=dados.get("fonte") or "api",
            )
            return 201, entrada
        if metodo == "POST" and caminho == "/v1/progresso":
            dados = self._corpo()
            concluido = None
            if "concluido" in dados and dados.get("concluido") not in (None, ""):
                concluido = _booleano(dados.get("concluido"))
            enviar = _booleano(dados.get("enviar"), False)
            posicao = dados.get("posicao") if "posicao" in dados else dados.get("segundos")
            posicao = self._flutuante(posicao, "posicao", minimo=0) or 0
            duracao = dados.get("duracao") if "duracao" in dados else dados.get("duracao_segundos")
            duracao = self._flutuante(duracao, "duracao", minimo=0)
            entrada = registro.historico.registrar(
                tmdb_id=self._inteiro(dados.get("tmdb_id"), "tmdb_id", minimo=1),
                tipo=dados.get("tipo"),
                temporada=self._inteiro(dados.get("temporada"), "temporada", minimo=0),
                episodio=self._inteiro(dados.get("episodio"), "episodio", minimo=1),
                posicao=posicao,
                duracao=duracao,
                provedor=dados.get("provedor") or "",
                ref=dados.get("ref"),
                titulo=dados.get("titulo") or "",
                ano=dados.get("ano"),
                poster=dados.get("poster") or "",
                concluido=concluido,
            )
            resposta = {"historico": entrada}
            if enviar and entrada.get("provedor") and entrada.get("ref"):
                try:
                    resposta["envio"] = registro.provedor(entrada["provedor"]).registrar_progresso(
                        Referencia.de_dict(entrada["ref"]),
                        entrada.get("temporada"), entrada.get("episodio"),
                        entrada.get("posicao") or 0, entrada.get("duracao"),
                    )
                except Exception as exc:  # noqa: BLE001
                    resposta["envio"] = {"ok": False, "erro": f"{type(exc).__name__}: {exc}"}
            return 201, resposta
        if metodo == "POST" and caminho == "/v1/historico/sincronizar":
            return 200, registro.historico.sincronizar(registro.provedores)
        if metodo == "GET" and caminho and caminho.startswith("/v1/identidade/"):
            partes = caminho.split("/")
            if len(partes) == 5:
                return 200, registro.identidade.validar(
                    self._inteiro(partes[4], "tmdb_id", obrigatorio=True, minimo=1), partes[3],
                )
        if metodo == "GET" and caminho and caminho.startswith("/v1/titulo/tmdb/"):
            partes = caminho.split("/")
            if len(partes) == 6:
                return 200, registro.titulos.detalhar(
                    self._inteiro(partes[5], "tmdb_id", obrigatorio=True, minimo=1), partes[4],
                    temporada=self._inteiro(q.get("temporada"), "temporada", minimo=0),
                    provedores=q.get("provedores"),
                    incluir_episodios=_booleano(q.get("episodios"), True),
                    incluir_tmdb=_booleano(q.get("tmdb"), True),
                )
        if metodo == "GET" and caminho and caminho.startswith("/v1/titulo/"):
            partes = caminho.split("/")
            if len(partes) == 5:
                return 200, registro.titulos.detalhar_por_ref(
                    partes[3], urllib.parse.unquote(partes[4]),
                    temporada=self._inteiro(q.get("temporada"), "temporada", minimo=0),
                    episodio=self._inteiro(q.get("episodio"), "episodio", minimo=1),
                )
        if metodo == "GET" and caminho and caminho.startswith("/v1/tocar/"):
            partes = caminho.split("/")
            if len(partes) == 5:
                return 200, registro.reproducao.tocar_por_ref(
                    partes[3], urllib.parse.unquote(partes[4]),
                    temporada=self._inteiro(q.get("temporada"), "temporada", minimo=0),
                    episodio=self._inteiro(q.get("episodio"), "episodio", minimo=1),
                    qualidade=self._qualidade(q.get("qualidade")),
                    verificar=_booleano(q.get("verificar")),
                    audio=q.get("audio"),
                )
        if metodo == "DELETE" and caminho and caminho.startswith("/v1/favoritos/"):
            chave = urllib.parse.unquote(caminho[len("/v1/favoritos/"):]).strip()
            if not chave:
                raise ErroValidacao("informe a chave do favorito")
            return 200, {"removido": registro.favoritos.remover(chave)}
        if metodo == "DELETE" and caminho and caminho.startswith("/v1/historico/"):
            chave = urllib.parse.unquote(caminho[len("/v1/historico/"):]).strip()
            if not chave:
                raise ErroValidacao("informe a chave do historico")
            if registro.historico.remover(chave):
                return 200, {"removido": chave}
            return 404, {"erro": "nao_encontrado", "mensagem": chave}
        return None


def _url_servidor(host: str, porta: int) -> str:
    """Monta uma URL clicável, inclusive quando o bind usa curinga ou IPv6."""
    visivel = str(host or "127.0.0.1").strip()
    if visivel in ("", "0.0.0.0"):
        visivel = "127.0.0.1"
    elif visivel == "::":
        visivel = "::1"
    if ":" in visivel and not visivel.startswith("["):
        visivel = f"[{visivel}]"
    return f"http://{visivel}:{porta}"


class ServidorAPI:
    def __init__(self, registro: Registro | None = None, config: Configuracao | None = None):
        self.registro = registro or Registro(config)
        self.config = self.registro.config

    def criar(self) -> Servidor:
        try:
            porta = int(self.config.porta)
        except (TypeError, ValueError) as exc:
            raise ErroConfiguracao("porta invalida") from exc
        if not 0 <= porta <= 65535:
            raise ErroConfiguracao("porta precisa estar entre 0 e 65535")
        if not isinstance(self.config.host, str) or not self.config.host.strip():
            raise ErroConfiguracao("host nao pode ser vazio")
        manipulador = type("ManipuladorAPI", (Manipulador,), {
            "registro": self.registro,
            "public_api": APIPublica(self.registro),
        })
        return Servidor((self.config.host, porta), manipulador)

    def iniciar(self, abrir: bool = False) -> None:
        servidor = self.criar()
        host, porta = servidor.server_address[:2]
        if host not in ("127.0.0.1", "localhost", "::1") and not self.config.api_chave:
            print("AVISO: servidor exposto sem KDKL_CHAVE; defina uma chave de API")
        url = _url_servidor(host, porta)
        print(f"KDKL API {__version__} em {url}")
        print("encerre com Ctrl+C")
        if abrir:
            import webbrowser
            webbrowser.open(url + "/")
        try:
            servidor.serve_forever()
        except KeyboardInterrupt:
            print("\nencerrando...")
        finally:
            servidor.server_close()
