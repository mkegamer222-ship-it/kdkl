"""Índice persistente de vínculos entre ``movieId`` (app) e ``tmdbId``.

Arquivo único JSON, escrito de forma atômica (tmp + ``os.replace``), sem
dependências externas. O índice é a fonte de verdade local: nenhuma consulta à
TMDB é feita para ler um vínculo já gravado.

Formato (schema ``carnavalflicks.tmdb.index/v1``)::

    {
      "schema": "carnavalflicks.tmdb.index/v1",
      "updatedAt": "2026-11-25T12:00:00Z",
      "generator": "carnavalflicks-tmdb/1.0.0",
      "metadata": {},
      "links": [
        {"movieId": "10262227602414184", "tmdbId": 291507, "kind": "tv",
         "season": null, "episode": null, "imdbId": null,
         "title": "The Body", "originalTitle": null, "year": 2026,
         "confidence": 0.98, "status": "confirmed",
         "source": "seed:tmdb-web", "notes": null,
         "updatedAt": "2026-11-25T12:00:00Z"}
      ]
    }

Regras de unicidade:

* um ``movieId`` tem no máximo um vínculo por ``kind`` (``movie``/``tv``/
  ``tv_season``/``tv_episode``);
* uma entidade TMDB (``movie:603``, ``tv:1396``, ``tv:1396:s1``,
  ``tv:1396:s1e1``) aponta para no máximo um ``movieId``.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "carnavalflicks.tmdb.index/v1"
GENERATOR = "carnavalflicks-tmdb/1.0.0"
KINDS = ("movie", "tv", "tv_season", "tv_episode")
STATUSES = ("confirmed", "probable", "pending", "rejected")
_STATUS_PRIORITY = {"confirmed": 0, "probable": 1, "pending": 2, "rejected": 3}
_MOVIE_ID_RE = re.compile(r"^\d{1,25}$")
_IMDB_RE = re.compile(r"^tt\d{5,9}$")


def utc_now() -> str:
    """Carimbo de tempo ISO-8601 em UTC, sempre com sufixo ``Z``."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class TmdbIndexError(Exception):
    """Erro base do índice."""


class LinkValidationError(TmdbIndexError, ValueError):
    """Vínculo inválido (campo ausente, tipo errado, combinação inconsistente)."""


class LinkConflict(TmdbIndexError):
    """Violação de unicidade (movieId+kind ou entidade TMDB)."""


class IndexValidationError(TmdbIndexError):
    """Arquivo de índice inválido (schema errado, duplicatas, campos ruins)."""


def entity_key(kind: str, tmdb_id: int, season: int | None = None, episode: int | None = None) -> str:
    """Chave canônica da entidade TMDB (usada na busca reversa)."""
    if kind == "movie":
        return f"movie:{tmdb_id}"
    if kind == "tv":
        return f"tv:{tmdb_id}"
    if kind == "tv_season":
        return f"tv:{tmdb_id}:s{season}"
    if kind == "tv_episode":
        return f"tv:{tmdb_id}:s{season}e{episode}"
    raise LinkValidationError(f"kind desconhecido: {kind!r}")


def kind_for(tmdb_type: str, season: int | None = None, episode: int | None = None) -> str:
    """Converte o tipo TMDB (+ temporada/episódio) no ``kind`` local."""
    media = str(tmdb_type or "").strip().lower()
    if media == "movie":
        return "movie"
    if media in ("tv", "series"):
        if season is not None and episode is not None:
            return "tv_episode"
        if season is not None:
            return "tv_season"
        return "tv"
    raise LinkValidationError(f"tipo TMDB desconhecido: {tmdb_type!r}")


def _clean_text(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _positive_int(value, field: str) -> int | None:
    if value is None or value == "":
        return None
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        raise LinkValidationError(f"{field} deve ser inteiro positivo: {value!r}") from None
    if number <= 0:
        raise LinkValidationError(f"{field} deve ser inteiro positivo: {value!r}")
    return number


def normalize_link(link: dict) -> dict:
    """Valida e devolve um vínculo completo (campos normalizados)."""
    if not isinstance(link, dict):
        raise LinkValidationError("vínculo deve ser um objeto")

    movie_id = str(link.get("movieId", "")).strip()
    if not _MOVIE_ID_RE.match(movie_id):
        raise LinkValidationError(f"movieId inválido (esperado só dígitos): {movie_id!r}")

    tmdb_id = _positive_int(link.get("tmdbId"), "tmdbId")
    if tmdb_id is None:
        raise LinkValidationError("tmdbId é obrigatório")

    kind = str(link.get("kind", "")).strip().lower()
    if kind not in KINDS:
        raise LinkValidationError(f"kind inválido: {kind!r} (use {'/'.join(KINDS)})")

    season = _positive_int(link.get("season"), "season")
    episode = _positive_int(link.get("episode"), "episode")
    if kind in ("movie", "tv") and (season is not None or episode is not None):
        raise LinkValidationError(f"kind {kind!r} não aceita season/episode")
    if kind == "tv_season" and season is None:
        raise LinkValidationError("tv_season exige season")
    if kind == "tv_episode" and (season is None or episode is None):
        raise LinkValidationError("tv_episode exige season e episode")
    if kind == "tv_season" and episode is not None:
        raise LinkValidationError("tv_season não aceita episode")

    imdb_id = _clean_text(link.get("imdbId"))
    if imdb_id is not None and not _IMDB_RE.match(imdb_id):
        raise LinkValidationError(f"imdbId inválido: {imdb_id!r} (esperado tt1234567)")

    year = link.get("year")
    if year in (None, ""):
        year = None
    else:
        try:
            year = int(str(year).strip())
        except (TypeError, ValueError):
            raise LinkValidationError(f"year inválido: {year!r}") from None
        if not 1800 <= year <= 2200:
            raise LinkValidationError(f"year fora de faixa: {year!r}")

    status = str(link.get("status", "probable")).strip().lower()
    if status not in STATUSES:
        raise LinkValidationError(f"status inválido: {status!r} (use {'/'.join(STATUSES)})")

    try:
        confidence = float(link.get("confidence", 0.0))
    except (TypeError, ValueError):
        raise LinkValidationError(f"confidence inválida: {link.get('confidence')!r}") from None
    if not 0.0 <= confidence <= 1.0:
        raise LinkValidationError(f"confidence fora de 0..1: {confidence!r}")

    return {
        "movieId": movie_id,
        "tmdbId": tmdb_id,
        "kind": kind,
        "season": season,
        "episode": episode,
        "imdbId": imdb_id,
        "title": _clean_text(link.get("title")),
        "originalTitle": _clean_text(link.get("originalTitle")),
        "year": year,
        "confidence": round(confidence, 4),
        "status": status,
        "source": _clean_text(link.get("source")) or "manual",
        "notes": _clean_text(link.get("notes")),
        "updatedAt": _clean_text(link.get("updatedAt")) or utc_now(),
    }


def _sort_key(link: dict):
    return (
        int(link["movieId"]),
        link["kind"],
        int(link["tmdbId"]),
        link.get("season") or 0,
        link.get("episode") or 0,
    )


class TmdbIndex:
    """Coleção de vínculos com busca direta (por movieId) e reversa (TMDB)."""

    def __init__(self, path: str | Path | None = None, links=None, metadata=None):
        self.path = Path(path) if path is not None else None
        self.metadata: dict = dict(metadata or {})
        self.updated_at: str = utc_now()
        self.links: list[dict] = []
        self._by_movie: dict[str, list[dict]] = {}
        self._by_entity: dict[str, dict] = {}
        for link in links or []:
            self.links.append(normalize_link(link))
        self._reindex()

    # ------------------------------------------------------------------ IO
    @classmethod
    def load(cls, path: str | Path | None = None, *, missing_ok: bool = False,
             strict: bool = True) -> "TmdbIndex":
        """Carrega um índice; ``missing_ok`` devolve um índice vazio."""
        target = Path(path) if path is not None else None
        if target is None or not target.exists():
            if missing_ok:
                return cls(path=target)
            raise FileNotFoundError(f"índice TMDB não encontrado: {target}")
        with target.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return cls.from_dict(data, path=target, strict=strict)

    @classmethod
    def from_dict(cls, data: dict, *, path: str | Path | None = None,
                  strict: bool = True) -> "TmdbIndex":
        if not isinstance(data, dict):
            raise IndexValidationError("índice deve ser um objeto JSON")
        schema = data.get("schema")
        if schema != SCHEMA:
            raise IndexValidationError(f"schema inesperado: {schema!r} (esperado {SCHEMA!r})")
        links = data.get("links")
        if links is None:
            raise IndexValidationError("campo obrigatório ausente: links")
        if not isinstance(links, list):
            raise IndexValidationError("campo links deve ser uma lista")
        index = cls(path=path, links=links, metadata=data.get("metadata") or {})
        index.updated_at = _clean_text(data.get("updatedAt")) or index.updated_at
        problems = index.validate()
        if problems and strict:
            preview = "; ".join(problems[:5])
            suffix = "" if len(problems) <= 5 else f" (+{len(problems) - 5})"
            raise IndexValidationError(f"índice inválido: {preview}{suffix}")
        return index

    def to_dict(self) -> dict:
        return {
            "schema": SCHEMA,
            "updatedAt": self.updated_at,
            "generator": GENERATOR,
            "metadata": self.metadata,
            "links": [dict(link) for link in sorted(self.links, key=_sort_key)],
        }

    def save(self, path: str | Path | None = None) -> Path:
        """Grava o índice de forma atômica e devolve o caminho usado."""
        target = Path(path) if path is not None else self.path
        if target is None:
            raise ValueError("caminho do índice não definido (passe path=)")
        target.parent.mkdir(parents=True, exist_ok=True)
        self.updated_at = utc_now()
        payload = json.dumps(self.to_dict(), ensure_ascii=False, indent=1) + "\n"
        handle = tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=str(target.parent),
            prefix=target.name + ".", suffix=".tmp", delete=False,
        )
        tmp_name = handle.name
        try:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        finally:
            handle.close()
        os.replace(tmp_name, target)
        self.path = target
        return target

    # ------------------------------------------------------------- consulta
    def _reindex(self) -> None:
        by_movie: dict[str, list[dict]] = {}
        by_entity: dict[str, dict] = {}
        for link in self.links:
            by_movie.setdefault(link["movieId"], []).append(link)
            by_entity[entity_key(link["kind"], link["tmdbId"],
                                 link.get("season"), link.get("episode"))] = link
        self._by_movie = by_movie
        self._by_entity = by_entity

    def by_movie(self, movie_id: str | int) -> list[dict]:
        """Todos os vínculos de um ``movieId`` (cópias)."""
        return [dict(link) for link in self._by_movie.get(str(movie_id).strip(), [])]

    def best_for_movie(self, movie_id: str | int) -> dict | None:
        """Vínculo mais confiável de um ``movieId`` (``rejected`` nunca volta)."""
        links = [l for l in self._by_movie.get(str(movie_id).strip(), [])
                 if l["status"] != "rejected"]
        if not links:
            return None
        best = min(links, key=lambda l: (_STATUS_PRIORITY[l["status"]], -l["confidence"]))
        return dict(best)

    def by_tmdb(self, tmdb_id: str | int, kind: str = "movie",
                season: int | None = None, episode: int | None = None) -> list[dict]:
        """Vínculos de uma entidade TMDB (no máximo um por construção)."""
        link = self._by_entity.get(entity_key(kind, int(tmdb_id), season, episode))
        return [dict(link)] if link else []

    def resolved(self, tmdb_id: str | int, kind: str = "movie",
                 season: int | None = None, episode: int | None = None) -> dict | None:
        """``movieId`` correspondente a uma entidade TMDB (ignora ``rejected``)."""
        link = self._by_entity.get(entity_key(kind, int(tmdb_id), season, episode))
        if link is None or link["status"] == "rejected":
            return None
        return dict(link)

    # -------------------------------------------------------------- mutação
    def add(self, link: dict, *, replace: bool = True, force: bool = False) -> dict:
        """Insere/atualiza um vínculo, aplicando as regras de unicidade."""
        entry = normalize_link(link)
        movie_id = entry["movieId"]
        entity = entity_key(entry["kind"], entry["tmdbId"],
                            entry.get("season"), entry.get("episode"))

        same_kind = [l for l in self._by_movie.get(movie_id, [])
                     if l["kind"] == entry["kind"]]
        if same_kind and not replace:
            old = same_kind[0]
            raise LinkConflict(
                f"movieId {movie_id} já possui vínculo {entry['kind']} -> {old['tmdbId']}"
                " (use replace para sobrescrever)"
            )

        holder = self._by_entity.get(entity)
        if holder is not None and holder["movieId"] != movie_id and not force:
            raise LinkConflict(
                f"entidade {entity} já aponta para movieId {holder['movieId']}"
                " (use force para reatribuir)"
            )

        self.links = [
            l for l in self.links
            if not (l["movieId"] == movie_id and l["kind"] == entry["kind"])
        ]
        if holder is not None and holder["movieId"] != movie_id:
            self.links = [
                l for l in self.links
                if entity_key(l["kind"], l["tmdbId"], l.get("season"), l.get("episode")) != entity
            ]
        self.links.append(entry)
        self._reindex()
        self.updated_at = utc_now()
        return dict(entry)

    def remove(self, movie_id: str | int, *, kind: str | None = None,
               tmdb_id: str | int | None = None, season: int | None = None,
               episode: int | None = None, remove_all: bool = False) -> int:
        """Remove vínculos de um ``movieId``; devolve quantos saíram."""
        target = str(movie_id).strip()
        before = len(self.links)

        def keep(link: dict) -> bool:
            if link["movieId"] != target:
                return True
            if remove_all:
                return False
            if kind is not None and link["kind"] != kind:
                return True
            if tmdb_id is not None and link["tmdbId"] != int(tmdb_id):
                return True
            if season is not None and link.get("season") != int(season):
                return True
            if episode is not None and link.get("episode") != int(episode):
                return True
            return False

        self.links = [l for l in self.links if keep(l)]
        removed = before - len(self.links)
        if removed:
            self._reindex()
            self.updated_at = utc_now()
        return removed

    # ------------------------------------------------------------ relatórios
    def stats(self) -> dict:
        by_status: dict[str, int] = {status: 0 for status in STATUSES}
        by_kind: dict[str, int] = {kind: 0 for kind in KINDS}
        for link in self.links:
            by_status[link["status"]] += 1
            by_kind[link["kind"]] += 1
        return {
            "links": len(self.links),
            "movies": len(self._by_movie),
            "entities": len(self._by_entity),
            "withImdb": sum(1 for l in self.links if l["imdbId"]),
            "byStatus": by_status,
            "byKind": by_kind,
            "updatedAt": self.updated_at,
            "path": str(self.path) if self.path else None,
        }

    def validate(self) -> list[str]:
        """Lista problemas encontrados (vazio = índice íntegro)."""
        problems: list[str] = []
        seen_movie_kind: dict[tuple[str, str], int] = {}
        seen_entity: dict[str, str] = {}
        for position, link in enumerate(self.links):
            try:
                entry = normalize_link(link)
            except LinkValidationError as exc:
                problems.append(f"links[{position}]: {exc}")
                continue
            movie_kind = (entry["movieId"], entry["kind"])
            if movie_kind in seen_movie_kind:
                problems.append(
                    f"links[{position}]: movieId {entry['movieId']} duplicado "
                    f"para kind {entry['kind']}"
                )
            seen_movie_kind[movie_kind] = position
            entity = entity_key(entry["kind"], entry["tmdbId"],
                                entry.get("season"), entry.get("episode"))
            if entity in seen_entity:
                problems.append(
                    f"links[{position}]: entidade {entity} também usada por "
                    f"movieId {seen_entity[entity]}"
                )
            seen_entity[entity] = entry["movieId"]
        return problems

    def export_rows(self) -> list[dict]:
        """Linhas achatadas para CSV/TSV (ordem determinística)."""
        columns = [
            "movieId", "tmdbId", "kind", "season", "episode", "imdbId",
            "title", "originalTitle", "year", "confidence", "status",
            "source", "notes", "updatedAt",
        ]
        rows = []
        for link in sorted(self.links, key=_sort_key):
            rows.append({column: link.get(column) for column in columns})
        return rows
