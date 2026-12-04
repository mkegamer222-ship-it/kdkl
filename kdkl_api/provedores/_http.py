"""Cliente HTTP mínimo compartilhado pelos adaptadores novos (stdlib)."""

from __future__ import annotations

import gzip
import json
import urllib.error
import urllib.request
import zlib
from dataclasses import dataclass, field
from typing import Any

AGENTE = "KDKL-API/3.1.0"


@dataclass
class Resposta:
    """Resposta HTTP já decodificada; ``dados`` fica None quando não há JSON."""

    status: int
    dados: Any = None
    texto: str = ""
    cabecalhos: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300


def _descomprimir(corpo: bytes, codificacao: str) -> bytes:
    codificacao = (codificacao or "").lower().strip()
    try:
        if codificacao == "gzip":
            return gzip.decompress(corpo)
        if codificacao == "deflate":
            return zlib.decompress(corpo)
    except (OSError, zlib.error):
        return corpo
    return corpo


def obter_json(
    url: str,
    cabecalhos: dict[str, str] | None = None,
    timeout: float = 20.0,
    limite_bytes: int = 8_000_000,
) -> Resposta:
    """GET que devolve status, JSON e texto sem transformar HTTP 4xx em exceção."""
    headers = {"Accept": "application/json", "User-Agent": AGENTE}
    headers.update(cabecalhos or {})
    requisicao = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(requisicao, timeout=timeout) as resposta:
            status = int(resposta.status)
            headers_resposta = {
                str(chave).lower(): str(valor)
                for chave, valor in resposta.headers.items()
            }
            corpo = resposta.read(limite_bytes)
    except urllib.error.HTTPError as exc:
        status = int(exc.code)
        headers_resposta = {
            str(chave).lower(): str(valor)
            for chave, valor in (exc.headers or {}).items()
        }
        try:
            corpo = exc.read(limite_bytes)
        except OSError:
            corpo = b""
    corpo = _descomprimir(corpo, headers_resposta.get("content-encoding", ""))
    texto = corpo.decode("utf-8", "replace")
    try:
        dados = json.loads(texto) if texto.strip() else None
    except json.JSONDecodeError:
        dados = None
    return Resposta(status=status, dados=dados, texto=texto, cabecalhos=headers_resposta)
