"""Casamento entre títulos do app e entidades da TMDB.

O app não expõe ``tmdbId`` em nenhuma rota; o vínculo é construído aqui por
similaridade de título (inclusive título original), ano, gêneros e país, com
pesos explícitos e limiar configurável. Tudo é determinístico e testável sem
rede: as funções recebem dicionários já carregados.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from .client import TmdbError
from .config import Config
from .normalize import (
    clamp,
    normalize_text,
    normalize_title,
    overlap_score,
    parse_year,
    title_similarity,
    year_from_ms,
)
from .store import TmdbIndex, kind_for

# movieType do app -> tipo TMDB (1 = TV shows, 2 = Movies, 5 = Anime).
APP_MOVIE_TYPE_KIND = {1: "tv", 2: "movie", 5: "tv"}

TMDB_MOVIE_GENRES = {
    28: "Action", 12: "Adventure", 16: "Animation", 35: "Comedy", 80: "Crime",
    99: "Documentary", 18: "Drama", 10751: "Family", 14: "Fantasy", 36: "History",
    27: "Horror", 10402: "Music", 9648: "Mystery", 10749: "Romance",
    878: "Science Fiction", 10770: "TV Movie", 53: "Thriller", 10752: "War",
    37: "Western",
}

TMDB_TV_GENRES = {
    10759: "Action & Adventure", 16: "Animation", 35: "Comedy", 80: "Crime",
    99: "Documentary", 18: "Drama", 10751: "Family", 10762: "Kids", 9648: "Mystery",
    10763: "News", 10764: "Reality", 10765: "Sci-Fi & Fantasy", 10766: "Soap",
    10767: "Talk", 10768: "War & Politics", 37: "Western",
}

COUNTRY_NAME_TO_CODE = {
    "united states": "US", "united states of america": "US", "usa": "US",
    "united kingdom": "GB", "great britain": "GB", "england": "GB",
    "brazil": "BR", "brasil": "BR", "canada": "CA", "australia": "AU",
    "france": "FR", "germany": "DE", "italy": "IT", "spain": "ES",
    "portugal": "PT", "mexico": "MX", "argentina": "AR", "chile": "CL",
    "colombia": "CO", "india": "IN", "japan": "JP", "south korea": "KR",
    "korea": "KR", "china": "CN", "hong kong": "HK", "taiwan": "TW",
    "thailand": "TH", "indonesia": "ID", "philippines": "PH", "turkey": "TR",
    "russia": "RU", "ukraine": "UA", "poland": "PL", "netherlands": "NL",
    "belgium": "BE", "sweden": "SE", "norway": "NO", "denmark": "DK",
    "finland": "FI", "ireland": "IE", "switzerland": "CH", "austria": "AT",
    "south africa": "ZA", "nigeria": "NG", "egypt": "EG", "israel": "IL",
    "new zealand": "NZ", "czech republic": "CZ", "czechia": "CZ",
    "hungary": "HU", "romania": "RO", "greece": "GR", "iceland": "IS",
}

def _country_names() -> dict[str, str]:
    """Código ISO -> nome exibível (a primeira grafia cadastrada vence)."""
    names: dict[str, str] = {}
    for name, code in COUNTRY_NAME_TO_CODE.items():
        names.setdefault(code, name.title())
    return names


COUNTRY_CODE_TO_NAME = _country_names()

TITLE_WEIGHT = 0.62
YEAR_WEIGHT = 0.16
GENRE_WEIGHT = 0.12
COUNTRY_WEIGHT = 0.10

DEFAULT_THRESHOLD = 0.72
CONFIRM_THRESHOLD = 0.90
AMBIGUITY_MARGIN = 0.05


def _text(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _as_int(value) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError, AttributeError):
        return None


def _as_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _strings(values) -> list[str]:
    if not values:
        return []
    if isinstance(values, str):
        return [values] if values.strip() else []
    out = []
    for item in values:
        if isinstance(item, dict):
            label = item.get("name") or item.get("english_name")
        else:
            label = item
        text = _text(label)
        if text:
            out.append(text)
    return out


def unwrap_detail(payload: dict) -> dict:
    """Aceita o envelope ``{code,msg,data}`` do app ou só o objeto ``data``."""
    if not isinstance(payload, dict):
        return {}
    data = payload.get("data")
    if isinstance(data, dict) and (data.get("id") or data.get("title")):
        return data
    return payload


def app_meta_from_detail(payload: dict) -> dict:
    """Extrai os campos do app usados no casamento (detalhe ou linha de busca)."""
    data = unwrap_detail(payload)
    movie_type = _as_int(data.get("movieType"))
    kind = APP_MOVIE_TYPE_KIND.get(movie_type)
    if kind is None:
        type_name = normalize_text(data.get("movieTypeName"))
        if "movie" in type_name and "tv" not in type_name:
            kind = "movie"
        elif data.get("seasons") or data.get("episodes") or data.get("totalNumber"):
            kind = "tv"
        else:
            kind = "movie"

    year = year_from_ms(data.get("publishTime"))
    if year is None:
        year = parse_year(data.get("year") or data.get("releaseYear"))

    return {
        "movieId": _text(data.get("id") or data.get("movieId")),
        "title": _text(data.get("title") or data.get("name")),
        "originalTitle": _text(data.get("originalTitle") or data.get("originalName")),
        "kind": kind,
        "year": year,
        "countries": _strings(data.get("countries")),
        "tags": _strings(data.get("tags")),
        "movieType": movie_type,
    }


def app_meta_from_search_row(row: dict) -> dict:
    """Linha de busca do app (``movies[]``) -> metadados para casamento."""
    return app_meta_from_detail(row)


def tmdb_candidate(raw: dict, kind: str) -> dict:
    """Normaliza um objeto de ``/search``, ``/movie`` ou ``/tv`` da TMDB."""
    is_movie = str(kind).lower() == "movie"
    genre_table = TMDB_MOVIE_GENRES if is_movie else TMDB_TV_GENRES

    genres = _strings(raw.get("genres"))
    if not genres:
        genres = [
            genre_table[code]
            for code in (_as_int(code) for code in raw.get("genre_ids") or [])
            if code in genre_table
        ]

    production = [
        str(country.get("name")).strip()
        for country in raw.get("production_countries") or []
        if isinstance(country, dict) and country.get("name")
    ]
    codes = [str(code).upper() for code in raw.get("origin_country") or [] if code]
    codes += [
        str(country.get("iso_3166_1")).upper()
        for country in raw.get("production_countries") or []
        if isinstance(country, dict) and country.get("iso_3166_1")
    ]
    countries = production or [COUNTRY_CODE_TO_NAME[c] for c in codes if c in COUNTRY_CODE_TO_NAME]

    imdb_id = _text(raw.get("imdb_id"))
    if imdb_id is None and isinstance(raw.get("external_ids"), dict):
        imdb_id = _text(raw["external_ids"].get("imdb_id"))

    return {
        "kind": "movie" if is_movie else "tv",
        "tmdbId": _as_int(raw.get("id")),
        "title": _text(raw.get("title") if is_movie else raw.get("name")),
        "originalTitle": _text(
            raw.get("original_title") if is_movie else raw.get("original_name")
        ),
        "year": parse_year(
            raw.get("release_date") if is_movie else raw.get("first_air_date")
        ),
        "genres": genres,
        "countries": countries,
        "countryCodes": sorted(set(codes)),
        "imdbId": imdb_id,
        "popularity": _as_float(raw.get("popularity")),
        "voteAverage": _as_float(raw.get("vote_average")),
        "posterPath": _text(raw.get("poster_path")),
        "backdropPath": _text(raw.get("backdrop_path")),
    }


def country_overlap(app_countries, candidate: dict) -> float | None:
    """Interseção por nome ou, se preciso, por código ISO do país."""
    score = overlap_score(app_countries, candidate.get("countries"))
    if score:
        return score
    app_codes = {
        COUNTRY_NAME_TO_CODE.get(normalize_text(name))
        for name in app_countries or []
    }
    app_codes.discard(None)
    candidate_codes = {str(code).upper() for code in candidate.get("countryCodes") or []}
    if app_codes and candidate_codes:
        return round(len(app_codes & candidate_codes) / min(len(app_codes), len(candidate_codes)), 4)
    return score


def score_candidate(app: dict, candidate: dict) -> dict:
    """Calcula 0..1 com pesos + explicação legível do resultado."""
    app_titles = [app.get("title"), app.get("originalTitle")]
    candidate_titles = [candidate.get("title"), candidate.get("originalTitle")]

    title_score = 0.0
    exact = False
    for left in app_titles:
        for right in candidate_titles:
            if not left or not right:
                continue
            similarity = title_similarity(left, right)
            title_score = max(title_score, similarity)
            if normalize_title(left) == normalize_title(right):
                exact = True

    app_year, candidate_year = app.get("year"), candidate.get("year")
    if app_year and candidate_year:
        delta = candidate_year - app_year
        year_score = 1.0 if delta == 0 else (0.5 if abs(delta) == 1 else 0.0)
    else:
        delta = None
        year_score = None

    genre_score = overlap_score(app.get("tags"), candidate.get("genres"))
    country_score = country_overlap(app.get("countries"), candidate)

    parts = [
        ("title", title_score, TITLE_WEIGHT),
        ("year", year_score, YEAR_WEIGHT),
        ("genre", genre_score, GENRE_WEIGHT),
        ("country", country_score, COUNTRY_WEIGHT),
    ]
    available = [(name, score, weight) for name, score, weight in parts if score is not None]
    total_weight = sum(weight for _, _, weight in available)
    raw_score = sum(score * weight for _, score, weight in available) / total_weight

    if title_score < 0.55:
        raw_score = min(raw_score, 0.45)
    if exact and (delta in (None, 0)):
        raw_score = max(raw_score, 0.92)
    score = round(clamp(raw_score), 4)

    reasons = []
    if exact:
        reasons.append("título idêntico após normalização")
    else:
        reasons.append(f"similaridade de título {title_score:.2f}")
    if delta is None:
        reasons.append("ano ausente em um dos lados")
    elif delta == 0:
        reasons.append(f"ano {candidate_year} confere")
    else:
        reasons.append(f"ano {candidate_year} vs {app_year} (delta {delta:+d})")
    if genre_score:
        shared = sorted({normalize_text(g) for g in candidate.get("genres") or []}
                        & {normalize_text(g) for g in app.get("tags") or []})
        reasons.append("gêneros em comum: " + ", ".join(shared))
    if country_score:
        reasons.append("país em comum")

    return {
        "score": score,
        "titleScore": round(title_score, 4),
        "yearScore": None if year_score is None else round(year_score, 4),
        "genreScore": None if genre_score is None else round(genre_score, 4),
        "countryScore": None if country_score is None else round(country_score, 4),
        "yearDelta": delta,
        "exactTitle": exact,
        "reasons": reasons,
        "candidate": candidate,
    }


def rank_candidates(app: dict, candidates: Iterable[dict]) -> list[dict]:
    """Pontua e ordena candidatos (score desc, popularidade desc)."""
    ranked = [score_candidate(app, candidate) for candidate in candidates]
    ranked.sort(
        key=lambda item: (item["score"], item["candidate"].get("popularity") or 0.0),
        reverse=True,
    )
    return ranked


@dataclass
class MatchResult:
    """Resultado do casamento de um título do app com a TMDB."""

    app: dict
    best: dict | None = None
    score: float = 0.0
    status: str = "pending"
    ambiguous: bool = False
    threshold: float = DEFAULT_THRESHOLD
    alternatives: list[dict] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)

    @property
    def movie_id(self) -> str | None:
        return self.app.get("movieId")

    @property
    def tmdb_id(self) -> int | None:
        return self.best.get("tmdbId") if self.best else None

    def as_dict(self) -> dict:
        return {
            "movieId": self.movie_id,
            "title": self.app.get("title"),
            "kind": self.app.get("kind"),
            "year": self.app.get("year"),
            "tmdbId": self.tmdb_id,
            "tmdbTitle": self.best.get("title") if self.best else None,
            "score": self.score,
            "status": self.status,
            "ambiguous": self.ambiguous,
            "threshold": self.threshold,
            "reasons": self.reasons,
            "alternatives": [
                {
                    "tmdbId": alt["candidate"]["tmdbId"],
                    "title": alt["candidate"]["title"],
                    "year": alt["candidate"]["year"],
                    "score": alt["score"],
                }
                for alt in self.alternatives
            ],
        }


class TmdbMatcher:
    """Orquestra busca na TMDB, pontuação e gravação no índice local."""

    def __init__(self, client=None, index: TmdbIndex | None = None,
                 config: Config | None = None, threshold: float | None = None):
        self.client = client
        self.index = index
        self.config = config or (getattr(client, "config", None) or Config.from_env())
        self.threshold = DEFAULT_THRESHOLD if threshold is None else float(threshold)

    # ------------------------------------------------------------- busca
    def candidates(self, app: dict, *, limit: int = 16,
                   language: str | None = None) -> list[dict]:
        """Consulta a TMDB pelo título e pelo título original (sem filtro de ano)."""
        if self.client is None:
            raise TmdbError("nenhum TmdbClient configurado para buscar candidatos")

        queries = []
        for value in (app.get("title"), app.get("originalTitle")):
            if value and value not in queries:
                queries.append(value)
        if not queries:
            return []

        raw_results = []
        for query in queries:
            if app.get("kind") == "movie":
                raw_results += self.client.search_movies(query, language=language)
            else:
                raw_results += self.client.search_tv(query, language=language)

        unique: dict[int, dict] = {}
        for raw in raw_results:
            candidate = tmdb_candidate(raw, app.get("kind", "tv"))
            if not candidate.get("tmdbId"):
                continue
            existing = unique.get(candidate["tmdbId"])
            if existing is None:
                unique[candidate["tmdbId"]] = candidate
            else:
                for key, value in candidate.items():
                    if not existing.get(key) and value:
                        existing[key] = value
        return list(unique.values())[:max(1, limit)]

    def match(self, app: dict, candidates: list[dict] | None = None, *,
              threshold: float | None = None, limit: int = 16,
              language: str | None = None) -> MatchResult:
        """Escolhe o melhor candidato e classifica o vínculo."""
        threshold = self.threshold if threshold is None else float(threshold)
        pool = candidates if candidates is not None else self.candidates(
            app, limit=limit, language=language
        )
        ranked = rank_candidates(app, pool)
        if not ranked:
            return MatchResult(app=app, threshold=threshold, reasons=["nenhum candidato na TMDB"])

        best = ranked[0]
        runner_up = ranked[1] if len(ranked) > 1 else None
        ambiguous = bool(
            runner_up
            and best["score"] >= threshold
            and best["score"] < 0.99
            and (best["score"] - runner_up["score"]) < AMBIGUITY_MARGIN
        )

        if best["score"] >= max(CONFIRM_THRESHOLD, threshold) and not ambiguous:
            status = "confirmed"
        elif best["score"] >= threshold:
            status = "probable"
        else:
            status = "pending"

        return MatchResult(
            app=app,
            best=best["candidate"],
            score=best["score"],
            status=status,
            ambiguous=ambiguous,
            threshold=threshold,
            alternatives=ranked[1:6],
            reasons=list(best["reasons"]),
        )

    # ----------------------------------------------------------- gravação
    def build_link(self, result: MatchResult, *, source: str = "tmdb:match",
                   status: str | None = None, notes: str | None = None) -> dict:
        """Converte um ``MatchResult`` em vínculo pronto para o índice."""
        if not result.best or not result.movie_id:
            raise TmdbError("resultado sem candidato ou sem movieId")
        chosen = status or result.status
        note = notes
        if result.ambiguous and not note:
            note = "candidato ambíguo: confira as alternativas antes de usar"
        return {
            "movieId": result.movie_id,
            "tmdbId": result.best["tmdbId"],
            "kind": result.best.get("kind") or result.app.get("kind") or "tv",
            "imdbId": result.best.get("imdbId"),
            "title": result.app.get("title") or result.best.get("title"),
            "originalTitle": result.best.get("originalTitle"),
            "year": result.best.get("year") or result.app.get("year"),
            "confidence": result.score,
            "status": chosen,
            "source": source,
            "notes": note,
        }

    def apply(self, result: MatchResult, *, index: TmdbIndex | None = None,
              source: str = "tmdb:match", status: str | None = None,
              allow_pending: bool = False) -> dict | None:
        """Grava o vínculo (se confiável) e devolve o que foi salvo."""
        target = index or self.index
        if target is None:
            raise TmdbError("nenhum índice configurado para gravar")
        chosen = status or result.status
        if chosen == "pending" and not allow_pending:
            return None
        entry = target.add(self.build_link(result, source=source, status=chosen), replace=True)
        target.save()
        return entry
