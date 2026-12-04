"""Ponte entre o catálogo do app e a TMDB.

Duas direções:

* ``search_movies``/``movie_detail``: consultam a API do CarnavalFlicks
  reaproveitando :class:`tools.api_client.CarnavalClient`;
* ``resolve_tmdb``: dado um ``tmdbId`` que ainda não está no índice, descobre o
  ``movieId`` do app (busca por título + revalidação do detalhe) e devolve os
  candidatos pontuados.

Nada aqui roda sem rede; para uso offline prefira ``TmdbIndex`` diretamente.
"""
from __future__ import annotations

from .client import TmdbError
from .mapper import (
    TmdbMatcher,
    app_meta_from_detail,
    app_meta_from_search_row,
    rank_candidates,
    tmdb_candidate,
)
from .store import TmdbIndex

SEARCH_PATH = "film-api/v2.1.2/movie/searchByKeywordAndHighLight"
DETAIL_PATH = "film-api/v2.1.2/movie"


def rows_from_search_payload(payload: dict) -> list[dict]:
    """Extrai as linhas de ``data.movies`` (fallback ``rows``/``list``)."""
    data = payload.get("data") if isinstance(payload, dict) else payload
    if isinstance(data, dict):
        for key in ("movies", "rows", "list"):
            value = data.get(key)
            if isinstance(value, list):
                return value
    if isinstance(data, list):
        return data
    return []


def search_movies(app_client, keyword: str, *, content_lang: str = "en-US",
                  app_market: str = "Google", mode: int = 0) -> list[dict]:
    """Busca por palavra-chave no catálogo do app (linhas com ``id``/``title``)."""
    payload = app_client.get(
        SEARCH_PATH,
        keyword=keyword,
        mode=str(mode),
        appMarket=app_market,
        contentLang=content_lang,
    )
    return [row for row in rows_from_search_payload(payload) if row.get("id")]


def movie_detail(app_client, movie_id, *, content_lang: str = "en-US",
                 app_market: str = "Google", mode: int = 0) -> dict:
    """Detalhe completo de um título do app (envelope já decifrado)."""
    return app_client.get(
        DETAIL_PATH,
        movieId=str(movie_id),
        mode=str(mode),
        appMarket=app_market,
        contentLang=content_lang,
    )


def resolve_tmdb(tmdb_id: int, kind: str = "tv", *, tmdb_client, app_client,
                 index: TmdbIndex | None = None, threshold: float | None = None,
                 verify_top: int = 3, language: str | None = None) -> dict:
    """TMDB id -> candidatos ``movieId`` do app (índice primeiro, API depois).

    Devolve um dicionário::

        {"found": bool, "source": "index"|"tmdb", "candidate": dict|None,
         "matches": [dict, ...], "best": dict|None, "result": MatchResult|None}

    ``result`` (quando ``found``) é o :class:`tmdb.mapper.MatchResult` já pronto
    para ``TmdbMatcher.apply``. ``matches`` lista os candidatos revalidados com o
    detalhe completo, ordenados por score.
    """
    kind = "movie" if str(kind).lower() == "movie" else "tv"
    if index is not None:
        link = index.resolved(int(tmdb_id), kind)
        if link is not None:
            return {
                "found": True,
                "source": "index",
                "candidate": None,
                "matches": [],
                "best": {
                    "movieId": link["movieId"],
                    "title": link.get("title"),
                    "score": link.get("confidence"),
                    "status": link.get("status"),
                    "reasons": ["vínculo já existente no índice"],
                },
                "result": None,
                "link": link,
            }

    if tmdb_client is None:
        raise TmdbError("é preciso um TmdbClient para resolver um tmdbId fora do índice")

    details = tmdb_client.details(int(tmdb_id), kind, language=language)
    candidate = tmdb_candidate(details, kind)
    if not candidate.get("tmdbId"):
        raise TmdbError(f"TMDB não devolveu id para {kind}:{tmdb_id}")

    keywords: list[str] = []
    for value in (candidate.get("title"), candidate.get("originalTitle")):
        if value and value not in keywords:
            keywords.append(value)

    rows: list[dict] = []
    seen: set[str] = set()
    for keyword in keywords:
        for row in search_movies(app_client, keyword):
            movie_id = str(row.get("id"))
            if movie_id in seen:
                continue
            seen.add(movie_id)
            rows.append(row)

    matcher = TmdbMatcher(tmdb_client, index, threshold=threshold)
    preliminary = []
    for row in rows:
        meta = app_meta_from_search_row(row)
        meta["kind"] = kind  # a linha de busca não traz movieType
        result = matcher.match(meta, candidates=[candidate], threshold=threshold)
        preliminary.append((result.score, meta))
    preliminary.sort(key=lambda item: item[0], reverse=True)

    matches: list[dict] = []
    best: dict | None = None
    best_result = None
    for _, meta in preliminary[: max(1, int(verify_top))]:
        try:
            detail = movie_detail(app_client, meta["movieId"])
        except Exception:  # API pode falhar para um título específico
            continue
        full_meta = app_meta_from_detail(detail)
        if not full_meta.get("movieId"):
            full_meta["movieId"] = meta["movieId"]
        result = matcher.match(full_meta, candidates=[candidate], threshold=threshold)
        entry = result.as_dict()
        matches.append(entry)
        if best is None or result.score > best["score"]:
            best = entry
            best_result = result

    return {
        "found": best_result is not None,
        "source": "tmdb",
        "candidate": candidate,
        "matches": matches,
        "best": best,
        "result": best_result,
    }
