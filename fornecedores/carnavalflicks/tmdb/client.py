"""Cliente mínimo da API TMDB v3 (somente biblioteca padrão).

Responsabilidades: credencial (chave v3 ou token v4), rate limit simples,
retentativas em 429/5xx, cache em disco com TTL e erros tipados. A resposta é
sempre o JSON cru da TMDB: a normalização/casamento ficam em
``tmdb.mapper``.

Exemplo::

    from tmdb import Config, TmdbClient
    client = TmdbClient(Config.from_env())
    data = client.search_tv("The Body")
"""
from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .config import Config

BASE_URL = "https://api.themoviedb.org/3"
USER_AGENT = "carnavalflicks-tmdb/1.0 (+research)"


class TmdbError(RuntimeError):
    """Erro genérico da camada TMDB."""


class TmdbAuthError(TmdbError):
    """Credencial ausente, inválida ou modo offline ligado."""


class TmdbNotFound(TmdbError):
    """Recurso inexistente (HTTP 404)."""


class TmdbHTTPError(TmdbError):
    """Resposta HTTP inesperada depois das retentativas."""

    def __init__(self, status: int, path: str, message: str = ""):
        self.status = status
        self.path = path
        self.message = message
        detail = f"HTTP {status} em {path}"
        if message:
            detail += f": {message}"
        super().__init__(detail)


def _urllib_transport(url: str, headers: dict, timeout: float):
    """Transporte padrão: devolve ``(status, corpo, headers)``."""
    request = urllib.request.Request(url, method="GET")
    for name, value in headers.items():
        request.add_header(name, value)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers or {})


class TmdbClient:
    """Acesso à TMDB v3 com cache e credenciais resolvidas em :class:`Config`."""

    def __init__(self, config: Config | None = None, *, transport=None,
                 clock=None, sleep=None):
        self.config = config or Config.from_env()
        self._transport = transport or _urllib_transport
        self._clock = clock or time.time
        self._sleep = sleep or time.sleep
        self._last_call = 0.0

    # ----------------------------------------------------------- utilidades
    def _cache_path(self, key: str) -> Path:
        return Path(self.config.cache_dir) / f"{key}.json"

    def _cache_read(self, key: str, ttl: int | None) -> dict | None:
        path = self._cache_path(key)
        if not path.exists():
            return None
        try:
            with path.open("r", encoding="utf-8") as handle:
                entry = json.load(handle)
            created = float(entry["createdAt"])
            payload = entry["payload"]
        except (OSError, ValueError, KeyError, TypeError):
            path.unlink(missing_ok=True)
            return None
        lifetime = self.config.cache_ttl if ttl is None else ttl
        if lifetime > 0 and self._clock() - created > lifetime:
            return None
        return payload

    def _cache_write(self, key: str, path: str, params: dict, payload: dict) -> None:
        target = self._cache_path(key)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(
                    {"createdAt": self._clock(), "path": path, "params": params,
                     "payload": payload},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            tmp.replace(target)
        except OSError:
            pass  # cache é otimização; falha não pode derrubar a consulta

    def _throttle(self) -> None:
        rate = self.config.rate_limit
        if rate and rate > 0:
            interval = 1.0 / rate
            elapsed = self._clock() - self._last_call
            if elapsed < interval:
                self._sleep(interval - elapsed)
        self._last_call = self._clock()

    def _auth_params_headers(self, params: dict) -> dict:
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        if self.config.api_key:
            params.setdefault("api_key", self.config.api_key)
        elif self.config.access_token:
            headers["Authorization"] = f"Bearer {self.config.access_token}"
        else:
            raise TmdbAuthError(
                "defina TMDB_API_KEY (chave v3) ou TMDB_ACCESS_TOKEN (token v4) "
                "para consultar a TMDB; leituras do índice local não precisam disso"
            )
        return headers

    def _url(self, path: str, params: dict) -> str:
        query = urllib.parse.urlencode(params, doseq=True)
        return f"{BASE_URL}/{path.lstrip('/')}" + (f"?{query}" if query else "")

    # ------------------------------------------------------------------ GET
    def get(self, path: str, params: dict | None = None, *, ttl: int | None = None,
            use_cache: bool = True, language: str | None = None) -> dict:
        """GET com cache; devolve o JSON decodificado (``dict``)."""
        clean_params = {k: v for k, v in (params or {}).items() if v is not None}
        clean_params.setdefault("language", language or self.config.language)

        canonical = json.dumps(
            {"path": path, "params": clean_params}, sort_keys=True, ensure_ascii=False
        )
        cache_key = hashlib.sha1(canonical.encode("utf-8")).hexdigest()

        if use_cache:
            cached = self._cache_read(cache_key, ttl)
            if cached is not None:
                return cached

        if self.config.offline:
            raise TmdbError(
                "modo offline (TMDB_OFFLINE=1): nenhuma consulta à rede foi feita"
            )

        headers = self._auth_params_headers(clean_params)
        url = self._url(path, clean_params)
        attempts = max(1, self.config.retries)
        last_status = 0
        last_body = b""

        for attempt in range(attempts):
            self._throttle()
            try:
                status, body, response_headers = self._transport(
                    url, headers, self.config.timeout
                )
            except (urllib.error.URLError, OSError) as exc:
                if attempt + 1 >= attempts:
                    raise TmdbError(f"falha de rede ao consultar {path}: {exc}") from exc
                self._sleep(min(2 ** attempt, 8))
                continue

            last_status, last_body = status, body
            if status == 200:
                try:
                    payload = json.loads(body.decode("utf-8"))
                except (ValueError, UnicodeDecodeError) as exc:
                    raise TmdbError(f"resposta não-JSON em {path}: {exc}") from exc
                self._cache_write(cache_key, path, clean_params, payload)
                return payload
            if status in (401, 403):
                raise TmdbAuthError(
                    f"credencial TMDB recusada (HTTP {status}); confira "
                    "TMDB_API_KEY/TMDB_ACCESS_TOKEN"
                )
            if status == 404:
                raise TmdbNotFound(f"não encontrado na TMDB: {path}")
            if status == 429:
                retry_after = _header_float(response_headers, "Retry-After", 1.0)
                if attempt + 1 >= attempts:
                    break
                self._sleep(min(max(retry_after, 0.5), 10.0))
                continue
            if 500 <= status < 600:
                if attempt + 1 >= attempts:
                    break
                self._sleep(min(2 ** attempt, 8))
                continue
            raise TmdbHTTPError(status, path, _error_message(last_body))

        raise TmdbHTTPError(last_status, path, _error_message(last_body) or "esgotou tentativas")

    # --------------------------------------------------------------- atalhos
    def search_movies(self, query: str, year: int | None = None,
                      language: str | None = None) -> list[dict]:
        params = {"query": query, "include_adult": "false"}
        if year:
            params["year"] = year
        data = self.get("/search/movie", params, language=language)
        return list(data.get("results") or [])

    def search_tv(self, query: str, year: int | None = None,
                  language: str | None = None) -> list[dict]:
        params = {"query": query, "include_adult": "false"}
        if year:
            params["first_air_date_year"] = year
        data = self.get("/search/tv", params, language=language)
        return list(data.get("results") or [])

    def details(self, tmdb_id: int, kind: str = "movie", *,
                language: str | None = None, append: str | None = None) -> dict:
        params = {}
        if append:
            params["append_to_response"] = append
        path = f"/movie/{int(tmdb_id)}" if kind == "movie" else f"/tv/{int(tmdb_id)}"
        return self.get(path, params, ttl=self.config.details_ttl, language=language)

    def external_ids(self, tmdb_id: int, kind: str = "movie") -> dict:
        path = (f"/movie/{int(tmdb_id)}/external_ids" if kind == "movie"
                else f"/tv/{int(tmdb_id)}/external_ids")
        return self.get(path, {}, ttl=self.config.details_ttl)

    def find(self, external_id: str, source: str = "imdb_id") -> dict:
        return self.get(f"/find/{urllib.parse.quote(str(external_id))}",
                        {"external_source": source}, ttl=self.config.details_ttl)

    def tv_season(self, tmdb_id: int, season: int) -> dict:
        return self.get(f"/tv/{int(tmdb_id)}/season/{int(season)}", {},
                        ttl=self.config.details_ttl)

    def tv_episode(self, tmdb_id: int, season: int, episode: int) -> dict:
        return self.get(f"/tv/{int(tmdb_id)}/season/{int(season)}/episode/{int(episode)}",
                        {}, ttl=self.config.details_ttl)


def _header_float(headers: dict, name: str, default: float) -> float:
    for key, value in (headers or {}).items():
        if str(key).lower() == name.lower():
            try:
                return float(value)
            except (TypeError, ValueError):
                return default
    return default


def _error_message(body: bytes) -> str:
    try:
        payload = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return ""
    if isinstance(payload, dict):
        return str(payload.get("status_message") or payload.get("message") or "")
    return ""
