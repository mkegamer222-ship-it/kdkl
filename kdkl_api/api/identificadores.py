"""Parsing and resolution for TMDB and IMDb identifiers.

The public API uses TMDB as its canonical identity. IMDb identifiers are
resolved server-side through the configured TMDB account; no TMDB credential
is returned to callers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import unquote

from ..erros import ErroValidacao
from ..modelos import normalizar_tipo

_IMDB_ID = re.compile(r"^tt[0-9]{5,12}$", re.IGNORECASE)
_TMDB_ID = re.compile(r"^[0-9]{1,15}$")


@dataclass(frozen=True)
class IdentificadorMidia:
    """A syntactically validated, but not yet resolved, media identifier."""

    origem: str
    valor: int | str
    tipo: str | None


@dataclass(frozen=True)
class MidiaResolvida:
    """Canonical TMDB identity with the original IMDb identifier if known."""

    tmdb_id: int
    tipo: str
    imdb_id: str | None = None
    origem_solicitada: str = "tmdb"

    @property
    def canonico(self) -> str:
        return f"tmdb:{self.tipo}:{self.tmdb_id}"

    def para_dict(self) -> dict:
        return {
            "id": self.canonico,
            "ids": {"tmdb": self.tmdb_id, "imdb": self.imdb_id},
            "tipo": self.tipo,
            "origem_solicitada": self.origem_solicitada,
        }


def parsear_identificador(valor: str, tipo: str | None = None) -> IdentificadorMidia:
    """Parse ``603``, ``tmdb:movie:603``, ``imdb:tt0133093`` or ``tt...``.

    Numeric TMDB IDs require a media type because the same numeric value can
    identify a movie and a TV show independently. An explicit type embedded in
    the identifier takes precedence only when it agrees with the query string.
    """

    bruto = unquote(str(valor or "")).strip()
    if not bruto or len(bruto) > 128:
        raise ErroValidacao("informe um identificador TMDB ou IMDb válido")

    tipo_consulta = None
    if tipo not in (None, ""):
        tipo_consulta = normalizar_tipo(tipo)
        if tipo_consulta not in {"movie", "tv"}:
            raise ErroValidacao("type deve ser movie ou tv")

    prefixo, separador, resto = bruto.partition(":")
    prefixo = prefixo.lower()

    if separador and prefixo == "tmdb":
        partes = resto.split(":")
        if len(partes) == 2:
            tipo_embutido = normalizar_tipo(partes[0])
            if tipo_embutido not in {"movie", "tv"}:
                raise ErroValidacao("use tmdb:movie:{id} ou tmdb:tv:{id}")
            if tipo_consulta and tipo_consulta != tipo_embutido:
                raise ErroValidacao("o type informado não corresponde ao tipo do ID TMDB")
            tipo_final = tipo_embutido
            identificador = partes[1]
        elif len(partes) == 1:
            tipo_final = tipo_consulta
            identificador = partes[0]
        else:
            raise ErroValidacao("use tmdb:{id} ou tmdb:movie:{id}")
        if not _TMDB_ID.fullmatch(identificador):
            raise ErroValidacao("ID TMDB precisa ser um inteiro positivo")
        if not tipo_final:
            raise ErroValidacao("informe type=movie|tv ou use tmdb:movie:{id}/tmdb:tv:{id}")
        tmdb_id = int(identificador)
        if tmdb_id <= 0:
            raise ErroValidacao("ID TMDB precisa ser maior que zero")
        return IdentificadorMidia("tmdb", tmdb_id, tipo_final)

    if separador and prefixo == "imdb":
        imdb_id = resto.strip()
        if not _IMDB_ID.fullmatch(imdb_id):
            raise ErroValidacao("ID IMDb inválido; use o formato tt1234567")
        return IdentificadorMidia("imdb", imdb_id.lower(), tipo_consulta)

    if _IMDB_ID.fullmatch(bruto):
        return IdentificadorMidia("imdb", bruto.lower(), tipo_consulta)

    if _TMDB_ID.fullmatch(bruto):
        if not tipo_consulta:
            raise ErroValidacao("ID TMDB numérico exige type=movie|tv")
        tmdb_id = int(bruto)
        if tmdb_id <= 0:
            raise ErroValidacao("ID TMDB precisa ser maior que zero")
        return IdentificadorMidia("tmdb", tmdb_id, tipo_consulta)

    raise ErroValidacao("identificador inválido; use tmdb:movie:{id}, tmdb:tv:{id} ou imdb:tt1234567")


def resolver_identificador(registro, valor: str, tipo: str | None = None) -> MidiaResolvida:
    """Resolve an identifier against the private TMDB client in ``registro``."""

    identificador = parsear_identificador(valor, tipo)
    if identificador.origem == "tmdb":
        return MidiaResolvida(
            tmdb_id=int(identificador.valor),
            tipo=str(identificador.tipo),
            origem_solicitada="tmdb",
        )

    encontrado = registro.tmdb.buscar_por_imdb(str(identificador.valor), tipo=identificador.tipo)
    return MidiaResolvida(
        tmdb_id=int(encontrado["tmdb_id"]),
        tipo=str(encontrado["tipo"]),
        imdb_id=str(identificador.valor),
        origem_solicitada="imdb",
    )
