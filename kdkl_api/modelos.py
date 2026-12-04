"""Modelos canônicos usados por todos os provedores e pela fusão."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .util import ano_valido, detectar_qualidade, flutuante, inferir_midia, inteiro

TIPOS = ("movie", "tv")


def normalizar_tipo(valor: Any) -> str | None:
    """Converte rótulos dos aplicativos para ``movie``/``tv``."""
    if valor is None:
        return None
    texto = str(valor).strip().lower()
    if texto in {"movie", "filme", "film", "movies", "filmes"} or texto == "1":
        return "movie"
    if texto in {"tv", "serie", "série", "series", "show", "shows", "tvshow", "anime", "animes", "dorama", "novela"} or texto in {"2", "5"}:
        return "tv"
    return None


def chave_tmdb(tmdb_id: int, tipo: str) -> str:
    return f"tmdb:{tipo}:{int(tmdb_id)}"


def chave_episodio(tmdb_id: int | None, tipo: str, temporada: int | None, episodio: int | None) -> str:
    base = f"tmdb:{tipo}:{tmdb_id}" if tmdb_id else "local"
    return f"{base}:{temporada or 0}:{episodio or 0}"


@dataclass
class Referencia:
    """Identificador nativo de um título/episódio dentro de um provedor."""

    provedor: str
    id: str
    tipo: str = "movie"
    temporada: int | None = None
    episodio: int | None = None
    extras: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.id = str(self.id)
        self.provedor = str(self.provedor)

    def para_dict(self) -> dict:
        return {
            "provedor": self.provedor,
            "id": self.id,
            "tipo": self.tipo,
            "temporada": self.temporada,
            "episodio": self.episodio,
            "extras": dict(self.extras or {}),
        }

    @classmethod
    def de_dict(cls, dados: dict | "Referencia", provedor: str | None = None) -> "Referencia":
        if isinstance(dados, Referencia):
            return dados
        if isinstance(dados, str):
            dados = {"id": dados}
        if not isinstance(dados, dict):
            raise TypeError("referencia precisa ser texto ou objeto")
        extras = dados.get("extras")
        if not isinstance(extras, dict):
            extras = {}
        return cls(
            provedor=str(dados.get("provedor") or provedor or ""),
            id=str(dados.get("id") or dados.get("ref") or ""),
            tipo=normalizar_tipo(dados.get("tipo")) or "movie",
            temporada=inteiro(dados.get("temporada")),
            episodio=inteiro(dados.get("episodio")),
            extras=dict(extras),
        )

    def com(self, temporada: int | None = None, episodio: int | None = None) -> "Referencia":
        return Referencia(
            provedor=self.provedor,
            id=self.id,
            tipo=self.tipo,
            temporada=temporada if temporada is not None else self.temporada,
            episodio=episodio if episodio is not None else self.episodio,
            extras=dict(self.extras),
        )


@dataclass
class Legenda:
    idioma: str = ""
    rotulo: str = ""
    url: str = ""
    formato: str = ""
    padrao: bool = False
    provedor: str = ""

    def para_dict(self) -> dict:
        return {
            "idioma": self.idioma,
            "rotulo": self.rotulo,
            "url": self.url,
            "formato": self.formato or (self.url.rsplit(".", 1)[-1].lower() if "." in self.url else ""),
            "padrao": self.padrao,
            "provedor": self.provedor,
        }


@dataclass
class Faixa:
    """Uma URL reproduzível (HLS/MP4/DASH) devolvida por um provedor."""

    provedor: str
    url: str
    midia: str = ""
    qualidade: int | None = None
    rotulo: str = ""
    tamanho_bytes: int | None = None
    vip: bool = False
    expira_em: float | None = None
    legendas: list[Legenda] = field(default_factory=list)
    audios: list[dict] = field(default_factory=list)
    cabecalhos: dict[str, str] = field(default_factory=dict)
    extras: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.url = str(self.url or "")
        if not self.midia:
            self.midia = inferir_midia(self.url)
        self.qualidade = detectar_qualidade(self.qualidade)

    def para_dict(self) -> dict:
        return {
            "provedor": self.provedor,
            "url": self.url,
            "midia": self.midia,
            "qualidade": self.qualidade,
            "rotulo": self.rotulo,
            "tamanho_bytes": self.tamanho_bytes,
            "vip": self.vip,
            "expira_em": self.expira_em,
            "legendas": [l.para_dict() for l in self.legendas],
            "audios": list(self.audios),
            "cabecalhos": dict(self.cabecalhos),
            "extras": dict(self.extras),
        }


@dataclass
class Reproducao:
    provedor: str
    ref: Referencia
    titulo: str = ""
    faixas: list[Faixa] = field(default_factory=list)
    legendas: list[Legenda] = field(default_factory=list)
    audios: list[dict] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)
    extras: dict[str, Any] = field(default_factory=dict)

    def para_dict(self) -> dict:
        return {
            "provedor": self.provedor,
            "ref": self.ref.para_dict(),
            "titulo": self.titulo,
            "faixas": [f.para_dict() for f in self.faixas],
            "legendas": [l.para_dict() for l in self.legendas],
            "audios": list(self.audios),
            "avisos": list(self.avisos),
            "extras": dict(self.extras),
        }


@dataclass
class Episodio:
    numero: int
    titulo: str = ""
    temporada: int | None = None
    duracao_seg: int | None = None
    poster: str = ""
    ref: Referencia | None = None
    extras: dict[str, Any] = field(default_factory=dict)

    def para_dict(self) -> dict:
        return {
            "numero": self.numero,
            "titulo": self.titulo,
            "temporada": self.temporada,
            "duracao_seg": self.duracao_seg,
            "poster": self.poster,
            "ref": self.ref.para_dict() if self.ref else None,
            "extras": dict(self.extras),
        }


@dataclass
class Titulo:
    provedor: str
    ref: Referencia
    titulo: str
    titulo_original: str = ""
    ano: int | None = None
    tipo: str = "movie"
    poster: str = ""
    fundo: str = ""
    sinopse: str = ""
    nota: float | None = None
    generos: list[str] = field(default_factory=list)
    duracao_min: int | None = None
    temporadas: list[int] = field(default_factory=list)
    temporada: int | None = None
    episodios: list[Episodio] = field(default_factory=list)
    elenco: list[str] = field(default_factory=list)
    extras: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.tipo = normalizar_tipo(self.tipo) or "movie"
        self.ano = ano_valido(self.ano)
        self.nota = flutuante(self.nota)

    def para_dict(self) -> dict:
        return {
            "provedor": self.provedor,
            "ref": self.ref.para_dict(),
            "titulo": self.titulo,
            "titulo_original": self.titulo_original,
            "ano": self.ano,
            "tipo": self.tipo,
            "poster": self.poster,
            "fundo": self.fundo,
            "sinopse": self.sinopse,
            "nota": self.nota,
            "generos": list(self.generos),
            "duracao_min": self.duracao_min,
            "temporadas": list(self.temporadas),
            "temporada": self.temporada,
            "episodios": [ep.para_dict() for ep in self.episodios],
            "elenco": list(self.elenco),
            "extras": dict(self.extras),
        }


@dataclass
class ItemBusca:
    provedor: str
    ref: Referencia
    titulo: str
    ano: int | None = None
    tipo: str | None = None
    poster: str = ""
    nota: float | None = None
    sinopse: str = ""
    extras: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.tipo = normalizar_tipo(self.tipo)
        self.ano = ano_valido(self.ano)

    def para_dict(self) -> dict:
        return {
            "provedor": self.provedor,
            "ref": self.ref.para_dict(),
            "titulo": self.titulo,
            "ano": self.ano,
            "tipo": self.tipo,
            "poster": self.poster,
            "nota": self.nota,
            "sinopse": self.sinopse,
            "extras": dict(self.extras),
        }