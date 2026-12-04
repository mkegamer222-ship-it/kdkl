"""Roteador da API pública v2, independente do servidor HTTP."""

from __future__ import annotations

import base64
import logging
import re
import time
from typing import Any, Callable

from .. import __version__
from ..erros import ErroUnificado, ErroValidacao
from ..modelos import normalizar_tipo
from ..util import detectar_qualidade
from . import contrato
from .openapi import ENDPOINTS, openapi_spec

logger = logging.getLogger("kdkl.api.publica")


def _inteiro(consulta: dict, nome: str, padrao: int | None = None, minimo: int = 0, maximo: int = 100000) -> int | None:
    valor = consulta.get(nome)
    if valor in (None, ""):
        return padrao
    try:
        numero = int(valor)
    except (TypeError, ValueError) as exc:
        raise ErroValidacao(f"{nome} precisa ser inteiro") from exc
    if numero < minimo or numero > maximo:
        raise ErroValidacao(f"{nome} precisa estar entre {minimo} e {maximo}")
    return numero


def _texto(consulta: dict, nome: str, padrao: str | None = None, maximo: int = 200) -> str | None:
    valor = consulta.get(nome)
    if valor is None:
        return padrao
    if not isinstance(valor, str):
        raise ErroValidacao(f"{nome} precisa ser texto")
    valor = valor.strip()
    if not valor:
        return padrao
    if len(valor) > maximo:
        raise ErroValidacao(f"{nome} aceita no máximo {maximo} caracteres")
    return valor


def _includes(consulta: dict, permitidos: set[str], padrao: set[str]) -> set[str]:
    valor = consulta.get("include")
    if valor in (None, ""):
        return set(padrao)
    if not isinstance(valor, str):
        raise ErroValidacao("include precisa ser texto")
    itens = {item.strip().lower() for item in valor.split(",") if item.strip()}
    invalidos = sorted(itens - permitidos)
    if invalidos:
        raise ErroValidacao(
            "include inválido: " + ", ".join(invalidos),
            detalhe="válidos: " + ", ".join(sorted(permitidos)),
        )
    return itens


def _cursor_para_offset(valor: str | None) -> int:
    if not valor:
        return 0
    try:
        bruto = base64.urlsafe_b64decode(valor + "=" * (-len(valor) % 4)).decode("ascii")
        if not bruto.isdigit():
            raise ValueError
        numero = int(bruto)
    except (ValueError, UnicodeError) as exc:
        raise ErroValidacao("cursor inválido") from exc
    return max(0, min(numero, 100000))


def _offset_para_cursor(offset: int) -> str:
    return base64.urlsafe_b64encode(str(offset).encode("ascii")).decode("ascii").rstrip("=")


def _tipo_path(valor: str) -> str:
    tipo = normalizar_tipo(valor)
    if tipo not in ("movie", "tv"):
        raise ErroValidacao("type precisa ser movie ou tv")
    return tipo


def _id_path(valor: str) -> int:
    try:
        numero = int(valor)
    except (TypeError, ValueError) as exc:
        raise ErroValidacao("id precisa ser um TMDB ID inteiro") from exc
    if numero <= 0:
        raise ErroValidacao("id precisa ser maior que zero")
    return numero


def _temporada(consulta: dict) -> int | None:
    return _inteiro(consulta, "season", None, 0, 1000)


def _episodio(consulta: dict) -> int | None:
    return _inteiro(consulta, "episode", None, 1, 10000)


def _qualidade(consulta: dict) -> int | None:
    valor = consulta.get("quality")
    if valor in (None, ""):
        return None
    qualidade = detectar_qualidade(valor)
    if qualidade is None:
        raise ErroValidacao("quality inválida (use 480, 720, 1080 ou 2160)")
    return qualidade


class RoteadorPublico:
    """Contrato HTTP v2 sem dependência de ``BaseHTTPRequestHandler``."""

    def __init__(self, registro):
        self.registro = registro
        self._rotas: list[tuple[str, re.Pattern[str], Callable[..., Any]]] = [
            ("GET", re.compile(r"^/v2$"), self._raiz),
            ("GET", re.compile(r"^/v2/health$"), self._saude),
            ("GET", re.compile(r"^/v2/search$"), self._buscar),
            ("GET", re.compile(r"^/v2/media/(movie|tv)/([1-9][0-9]*)$"), self._midia_handler),
            ("GET", re.compile(r"^/v2/media/(movie|tv)/([1-9][0-9]*)/playback$"), self._playback_handler),
            ("GET", re.compile(r"^/v2/media/(movie|tv)/([1-9][0-9]*)/availability$"), self._disponibilidade_handler),
            ("GET", re.compile(r"^/v2/resolve/(movie|tv)/([1-9][0-9]*)$"), self._resolver_handler),
        ]

    # ------------------------------------------------------------ entrada
    def despachar(self, metodo: str, caminho: str, consulta: dict[str, str], request_id: str) -> tuple[int, dict]:
        inicio = time.perf_counter()
        try:
            if caminho == "/v2/openapi.json":
                if metodo != "GET":
                    return 405, self._erro_simples("method_not_allowed", 405, "método não permitido", request_id, inicio)
                return 200, openapi_spec()
            for verbo, padrao, manipulador in self._rotas:
                achado = padrao.match(caminho)
                if not achado:
                    continue
                if verbo != metodo:
                    return 405, self._erro_simples("method_not_allowed", 405, "método não permitido", request_id, inicio)
                resultado = manipulador(*achado.groups(), consulta=consulta)
                dados, meta = resultado if isinstance(resultado, tuple) else (resultado, {})
                return 200, contrato.envelope(dados, request_id, inicio, **meta)
            return 404, self._erro_simples("route_not_found", 404, "rota não encontrada", request_id, inicio)
        except ErroUnificado as exc:
            return contrato.envelope_erro(exc, request_id, inicio)
        except Exception:  # noqa: BLE001
            logger.exception("falha inesperada na API pública request_id=%s", request_id)
            return 500, self._erro_simples("internal_error", 500, "erro interno do servidor", request_id, inicio)

    @staticmethod
    def _erro_simples(codigo: str, status: int, mensagem: str, request_id: str, inicio: float) -> dict:
        return {
            "data": None,
            "error": {"code": codigo, "message": mensagem, "request_id": request_id},
            "meta": {
                "request_id": request_id,
                "api_version": contrato.API_VERSION,
                "took_ms": round((time.perf_counter() - inicio) * 1000, 1),
            },
        }

    # ------------------------------------------------------------ handlers
    def _raiz(self, consulta: dict[str, str] | None = None) -> dict:
        return {
            "service": "kdkl-api",
            "api_version": "2",
            "version": __version__,
            "docs": "/v2/docs",
            "openapi": "/v2/openapi.json",
            "legacy": "/v1",
            "endpoints": list(ENDPOINTS),
        }

    def _saude(self, consulta: dict[str, str] | None = None) -> dict:
        provedores = self.registro.disponiveis()
        total = len(provedores)
        ativos = sum(1 for item in provedores if item.get("disponivel"))
        grafo = self.registro.grafo.estatisticas()
        return {
            "status": "ok" if total > 0 and ativos == total else "degraded",
            "version": __version__,
            "providers_total": total,
            "providers_available": ativos,
            "graph_titles": grafo.get("total", 0),
            "tmdb_configured": bool(self.registro.tmdb.configurado),
            "playback_status": "not_checked",
            "playback_probe": "/v1/saude/reproducao (API privada)",
        }

    def _buscar(self, consulta: dict[str, str]) -> tuple[dict, dict]:
        termo = _texto(consulta, "q", maximo=200)
        if not termo or len(termo) < 2:
            raise ErroValidacao("q precisa ter ao menos 2 caracteres")
        limite = _inteiro(consulta, "limit", 10, 1, 50) or 10
        deslocamento = _cursor_para_offset(_texto(consulta, "cursor", maximo=512))
        filtro = _texto(consulta, "type", maximo=20)
        tipo_filtro = normalizar_tipo(filtro) if filtro else None
        if filtro and tipo_filtro not in ("movie", "tv"):
            raise ErroValidacao("type precisa ser movie ou tv")
        includes = _includes(consulta, {"availability"}, set())
        resultado = self.registro.busca.buscar(termo, limite=100, incluir_tmdb=True)
        grupos = [
            grupo for grupo in resultado.get("resultados", [])
            if isinstance(grupo, dict)
            and normalizar_tipo(grupo.get("tipo")) in ("movie", "tv")
            and (not tipo_filtro or normalizar_tipo(grupo.get("tipo")) == tipo_filtro)
        ]
        total = len(grupos)
        fatia = grupos[deslocamento:deslocamento + limite]
        itens = []
        for grupo in fatia:
            cobertura = None
            if "availability" in includes and isinstance(grupo.get("tmdb_id"), int):
                cobertura = contrato.disponibilidade(
                    self.registro, grupo["tmdb_id"], normalizar_tipo(grupo.get("tipo")),
                )
            itens.append(contrato.item_busca(grupo, cobertura))
        proximo = deslocamento + len(fatia)
        meta = {
            "total": total,
            "returned": len(itens),
            "next_cursor": _offset_para_cursor(proximo) if proximo < total else None,
        }
        if resultado.get("erros"):
            meta["partial"] = True
        return {
            "items": itens,
            "query": termo,
        }, meta

    def _midia_handler(self, tipo: str, identificador: str, consulta: dict[str, str]) -> tuple[dict, dict]:
        tipo = _tipo_path(tipo)
        tmdb_id = _id_path(identificador)
        includes = _includes(consulta, {"availability", "playback", "episodes"}, {"availability"})
        return self._montar_midia(tipo, tmdb_id, consulta, includes)

    def _resolver_handler(self, tipo: str, identificador: str, consulta: dict[str, str]) -> tuple[dict, dict]:
        tipo = _tipo_path(tipo)
        tmdb_id = _id_path(identificador)
        return self._montar_midia(tipo, tmdb_id, consulta, {"availability", "playback"})

    def _montar_midia(self, tipo: str, tmdb_id: int, consulta: dict[str, str], includes: set[str]) -> tuple[dict, dict]:
        temporada = _temporada(consulta)
        dados = self.registro.titulos.detalhar(
            tmdb_id, tipo, temporada=temporada,
            incluir_episodios=("episodes" in includes),
            incluir_tmdb=True,
        )
        if not isinstance(dados, dict):
            raise ErroValidacao("resposta interna inválida ao montar a mídia")
        saida = contrato.midia(dados, episodios=("episodes" in includes))
        if "availability" in includes:
            saida["availability"] = contrato.disponibilidade(self.registro, tmdb_id, tipo, temporada)
        meta = {}
        if "playback" in includes:
            try:
                bruto = self._tocar(tipo, tmdb_id, consulta)
                saida["playback"] = contrato.playback(bruto)
                cobertura = saida.get("availability")
                if isinstance(cobertura, dict) and saida["playback"] and saida["playback"].get("servers"):
                    cobertura["available"] = True
                    cobertura["server_count"] = max(
                        int(cobertura.get("server_count") or 0),
                        len(saida["playback"]["servers"]),
                    )
                    cobertura["complete"] = cobertura["server_count"] >= int(cobertura.get("server_total") or 0)
            except ErroUnificado as exc:
                saida["playback"] = None
                saida["warnings"] = [{
                    "code": "playback_unavailable",
                    "message": contrato.mensagem_publica(exc),
                }]
                meta["partial"] = True
        return saida, meta

    def _playback_handler(self, tipo: str, identificador: str, consulta: dict[str, str]) -> dict:
        tipo = _tipo_path(tipo)
        tmdb_id = _id_path(identificador)
        return contrato.playback(self._tocar(tipo, tmdb_id, consulta))

    def _disponibilidade_handler(self, tipo: str, identificador: str, consulta: dict[str, str]) -> dict:
        tipo = _tipo_path(tipo)
        tmdb_id = _id_path(identificador)
        return contrato.disponibilidade(self.registro, tmdb_id, tipo, _temporada(consulta))

    def _tocar(self, tipo: str, tmdb_id: int, consulta: dict[str, str]) -> dict:
        temporada = _temporada(consulta)
        episodio = _episodio(consulta)
        qualidade = _qualidade(consulta)
        audio = _texto(consulta, "audio", maximo=40)
        return self.registro.reproducao.tocar(
            tmdb_id, tipo, temporada=temporada, episodio=episodio,
            qualidade=qualidade, verificar=None, limite_faixas=20, audio=audio,
        )
