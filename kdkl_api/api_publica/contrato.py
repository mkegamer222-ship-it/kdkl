"""Contrato público v2: envelope único e DTOs independentes de provedor."""

from __future__ import annotations

import math
import time
from typing import Any

from ..erros import (
    ErroConfiguracao,
    ErroNaoEncontrado,
    ErroProvedor,
    ErroTMDB,
    ErroUnificado,
    ErroValidacao,
)
from ..modelos import normalizar_tipo
from ..util import inferir_midia

API_VERSION = "2"


def _texto(valor: Any) -> str:
    return valor if isinstance(valor, str) else ("" if valor is None else str(valor))


def _inteiro(valor: Any) -> int | None:
    return valor if isinstance(valor, int) and not isinstance(valor, bool) else None


def _numero(valor: Any) -> float | None:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    try:
        numero = float(valor)
    except (OverflowError, ValueError):
        return None
    return numero if math.isfinite(numero) else None


def _lista_texto(valor: Any) -> list[str]:
    if not isinstance(valor, (list, tuple)):
        return []
    return [item for item in valor if isinstance(item, str) and item]


def _lista_inteiros(valor: Any) -> list[int]:
    if not isinstance(valor, (list, tuple)):
        return []
    return sorted({
        item for item in valor
        if isinstance(item, int) and not isinstance(item, bool)
    })


def _meta(request_id: str, inicio: float, **extra: Any) -> dict:
    return {
        "request_id": request_id,
        "api_version": API_VERSION,
        "took_ms": round((time.perf_counter() - inicio) * 1000, 1),
        **extra,
    }


def envelope(data: Any, request_id: str, inicio: float, **meta: Any) -> dict:
    """Resposta de sucesso sempre com a mesma forma."""
    return {"data": data, "error": None, "meta": _meta(request_id, inicio, **meta)}


def _codigo_publico(exc: Exception) -> tuple[str, int, str]:
    if isinstance(exc, ErroValidacao):
        return "invalid_request", 400, exc.mensagem
    if isinstance(exc, ErroNaoEncontrado):
        return "not_found", 404, "mídia não encontrada nos catálogos disponíveis"
    if isinstance(exc, ErroProvedor):
        return "playback_unavailable", 502, "nenhum servidor conseguiu atender a reprodução"
    if isinstance(exc, ErroTMDB):
        return "metadata_unavailable", 502, "serviço de metadados temporariamente indisponível"
    if isinstance(exc, ErroConfiguracao):
        return "service_unavailable", 503, "serviço temporariamente indisponível"
    return "internal_error", 500, "erro interno do servidor"


def mensagem_publica(exc: Exception) -> str:
    return _codigo_publico(exc)[2]


def envelope_erro(exc: Exception, request_id: str, inicio: float) -> tuple[int, dict]:
    codigo, status, mensagem = _codigo_publico(exc)
    erro: dict[str, Any] = {
        "code": codigo,
        "message": mensagem,
        "request_id": request_id,
    }
    if isinstance(exc, ErroValidacao) and exc.detalhe:
        erro["details"] = exc.detalhe
    return status, {
        "data": None,
        "error": erro,
        "meta": _meta(request_id, inicio),
    }


def disponibilidade(registro, tmdb_id: int | None, tipo: str, temporada: int | None = None) -> dict:
    """Cobertura agregada sem revelar nomes de provedores."""
    total = len(registro.provedores)
    refs = registro.grafo.refs(tmdb_id, tipo, temporada) if tmdb_id else {}
    quantidade = len(refs)
    return {
        "available": quantidade > 0,
        "server_count": quantidade,
        "server_total": total,
        "coverage": round(quantidade / total, 3) if total else 0.0,
        "complete": total > 0 and quantidade >= total,
    }


def episodio(dados: dict) -> dict:
    fontes = dados.get("fontes")
    return {
        "season": _inteiro(dados.get("temporada")),
        "number": _inteiro(dados.get("numero")),
        "title": _texto(dados.get("titulo")),
        "overview": _texto(dados.get("sinopse")),
        "runtime_seconds": _inteiro(dados.get("duracao_seg")),
        "poster": _texto(dados.get("poster")),
        "available": bool(fontes) if isinstance(fontes, (list, tuple)) else False,
    }


def midia(dados: dict, episodios: bool = True) -> dict:
    """Traduz a ficha interna para o modelo público estável."""
    tipo = normalizar_tipo(dados.get("tipo"))
    saida = {
        "id": _texto(dados.get("id")),
        "type": tipo,
        "tmdb_id": _inteiro(dados.get("tmdb_id")),
        "title": _texto(dados.get("titulo")),
        "original_title": _texto(dados.get("titulo_original")),
        "year": _inteiro(dados.get("ano")),
        "poster": _texto(dados.get("poster")),
        "backdrop": _texto(dados.get("fundo")),
        "overview": _texto(dados.get("sinopse")),
        "rating": _numero(dados.get("nota")),
        "genres": _lista_texto(dados.get("generos")),
        "runtime_minutes": _inteiro(dados.get("duracao_min")),
        "seasons": _lista_inteiros(dados.get("temporadas")),
        "cast": _lista_texto(dados.get("elenco")),
    }
    if tipo == "tv" and episodios:
        lista = dados.get("episodios")
        saida["episodes"] = [
            episodio(item) for item in lista if isinstance(item, dict)
        ] if isinstance(lista, list) else []
    return saida


def item_busca(grupo: dict, cobertura: dict | None = None) -> dict:
    tipo = normalizar_tipo(grupo.get("tipo"))
    fontes = grupo.get("fontes")
    quantidade = 0
    if isinstance(fontes, (list, tuple)):
        quantidade = len([fonte for fonte in fontes if isinstance(fonte, str) and fonte != "tmdb"])
    saida = {
        "id": _texto(grupo.get("id")),
        "type": tipo,
        "tmdb_id": _inteiro(grupo.get("tmdb_id")),
        "title": _texto(grupo.get("titulo")),
        "year": _inteiro(grupo.get("ano")),
        "poster": _texto(grupo.get("poster")),
        "overview": _texto(grupo.get("sinopse")),
        "rating": _numero(grupo.get("nota")),
        "server_count": quantidade,
    }
    if cobertura is not None:
        saida["availability"] = cobertura
    return saida


def legenda(dados: dict) -> dict:
    return {
        "language": _texto(dados.get("idioma")),
        "label": _texto(dados.get("rotulo")),
        "url": _texto(dados.get("url")),
        "format": _texto(dados.get("formato")),
        "default": bool(dados.get("padrao")),
    }


def _lista_legendas(valor: Any) -> list[dict]:
    if not isinstance(valor, (list, tuple)):
        return []
    return [legenda(item) for item in valor if isinstance(item, dict) and item.get("url")]


def _verificacao(item: dict) -> tuple[str, bool | None]:
    dados = item.get("verificacao")
    if not isinstance(dados, dict) or "ok" not in dados:
        return "unknown", None
    estado = dados.get("ok")
    if estado is True:
        return "ok", True
    if estado is False:
        return "failed", False
    return "unknown", None


def _servidor(item: dict, indice: int) -> dict:
    estado, verificado = _verificacao(item)
    url = _texto(item.get("url"))
    nome = _texto(item.get("nome")) or ("Servidor Principal" if indice == 1 else f"Servidor {indice - 1}")
    cabecalhos = item.get("cabecalhos")
    headers = {
        chave: valor
        for chave, valor in cabecalhos.items()
        if isinstance(chave, str) and isinstance(valor, str)
    } if isinstance(cabecalhos, dict) else {}
    return {
        "id": f"server-{indice}",
        "name": nome,
        "primary": bool(item.get("principal")) or indice == 1,
        "quality": _inteiro(item.get("qualidade")),
        "audio": _texto(item.get("audio") or item.get("audio_principal")),
        "audio_label": _texto(item.get("audio_rotulo") or item.get("audio_label")),
        "url": url,
        "format": inferir_midia(url),
        "expires_at": _numero(item.get("expira_em") or item.get("expires_at")),
        "verified": verificado,
        "verification": estado,
        "headers": headers,
        "subtitles": _lista_legendas(item.get("legendas")),
    }


def _retomada(dados: Any) -> dict | None:
    if not isinstance(dados, dict):
        return None
    return {
        "position": _numero(dados.get("posicao")),
        "duration": _numero(dados.get("duracao")),
        "percent": _numero(dados.get("percentual")),
        "completed": bool(dados.get("concluido")),
        "updated_at": _texto(dados.get("atualizadoEm")) or None,
    }


def playback(dados: dict) -> dict:
    """Playback normalizado: apenas servidores neutros e URLs."""
    # O resumo interno ``servidores`` mostra uma faixa por provedor; para
    # failover real, consumidores precisam receber todas as faixas ranqueadas.
    brutos = dados.get("faixas")
    if not isinstance(brutos, list) or not brutos:
        brutos = dados.get("servidores")
    servidores = [
        _servidor(item, indice)
        for indice, item in enumerate(brutos, start=1)
        if isinstance(item, dict)
    ] if isinstance(brutos, list) else []
    retomada = _retomada(dados.get("retomar"))
    melhor = None
    if servidores:
        melhor = dict(servidores[0])
        if retomada is not None:
            melhor["resume"] = retomada
    avisos_internos = dados.get("avisos")
    faixas_descartadas = (
        isinstance(avisos_internos, list)
        and any(
            isinstance(aviso, str) and "faixa ignorada" in aviso
            for aviso in avisos_internos
        )
    )
    avisos = []
    if dados.get("erros") or faixas_descartadas:
        avisos.append({
            "code": "partial_sources",
            "message": "algumas fontes foram descartadas ou não responderam",
        })
    return {
        "media_id": _texto(dados.get("id")),
        "season": _inteiro(dados.get("temporada")),
        "episode": _inteiro(dados.get("episodio")),
        "best": melhor,
        "servers": servidores,
        "subtitles": _lista_legendas(dados.get("legendas")),
        "resume": retomada,
        "checked": bool(dados.get("verificacao")),
        "warnings": avisos,
        "took_ms": _numero(dados.get("duracao_ms")),
    }
