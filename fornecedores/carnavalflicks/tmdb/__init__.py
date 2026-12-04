"""Suporte a TMDB IDs para o pacote CarnavalFlicks 2.1.3.

Camada independente do app, em quatro peças:

* :mod:`tmdb.store` — índice local persistente ``movieId <-> tmdbId``;
* :mod:`tmdb.client` — cliente da API TMDB v3 com cache/limites;
* :mod:`tmdb.mapper` — casamento por título/ano/gênero/país com pesos;
* :mod:`tmdb.appsearch` — busca no catálogo do app para o caminho reverso.

Importar o pacote não faz rede e não exige credencial: apenas o
:class:`TmdbClient` precisa de ``TMDB_API_KEY``/``TMDB_ACCESS_TOKEN`` quando for
efetivamente consultar a TMDB.

Exemplo offline (índice):

    from tmdb import TmdbIndex
    index = TmdbIndex.load()
    print(index.resolved(291507, "tv")["movieId"])
"""
from __future__ import annotations

__version__ = "1.0.0"

__all__ = [
    "Config",
    "default_config",
    "TmdbIndex",
    "LinkConflict",
    "IndexValidationError",
    "TmdbClient",
    "TmdbError",
    "TmdbAuthError",
    "TmdbNotFound",
    "TmdbMatcher",
    "MatchResult",
    "app_meta_from_detail",
    "app_meta_from_search_row",
    "tmdb_candidate",
    "score_candidate",
    "rank_candidates",
    "kind_for",
    "refine_kind",
    "entity_key",
]

from .config import Config, default_config
from .store import (
    IndexValidationError,
    LinkConflict,
    TmdbIndex,
    entity_key,
    kind_for,
)
from .client import TmdbAuthError, TmdbClient, TmdbError, TmdbNotFound
from .mapper import (
    MatchResult,
    TmdbMatcher,
    app_meta_from_detail,
    app_meta_from_search_row,
    rank_candidates,
    score_candidate,
    tmdb_candidate,
)


def refine_kind(kind: str, season: int | None = None, episode: int | None = None) -> str:
    """``tv`` + temporada/episódio -> ``tv_season``/``tv_episode``."""
    if kind == "tv" and season is not None:
        return "tv_episode" if episode is not None else "tv_season"
    return kind
