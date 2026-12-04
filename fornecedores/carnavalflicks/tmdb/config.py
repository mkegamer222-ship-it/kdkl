"""Configuração do suporte a TMDB IDs.

Tudo vem de variáveis de ambiente com padrões seguros: importar este módulo não
faz rede, não exige credencial e não escreve nada em disco.

Variáveis reconhecidas:

    TMDB_API_KEY        chave v3 (query ``api_key``)
    TMDB_ACCESS_TOKEN   token v4 (header ``Authorization: Bearer``)
    TMDB_LANGUAGE       idioma das respostas (padrão ``en-US``)
    TMDB_INDEX          caminho do índice ``tmdb/data/tmdb_index.json``
    TMDB_CACHE_DIR      diretório de cache das respostas (padrão ``tmdb/.cache``)
    TMDB_CACHE_TTL      validade do cache de busca, em segundos (7 dias)
    TMDB_DETAILS_TTL    validade do cache de detalhes, em segundos (30 dias)
    TMDB_TIMEOUT        timeout HTTP em segundos (20)
    TMDB_RATE_LIMIT     requisições por segundo (3)
    TMDB_RETRIES        tentativas em 429/5xx (3)
    TMDB_OFFLINE        1/true desliga qualquer acesso à rede
"""
from __future__ import annotations

import os
from dataclasses import dataclass, replace
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parent

DEFAULT_INDEX_PATH = PACKAGE_DIR / "data" / "tmdb_index.json"
DEFAULT_CACHE_DIR = PACKAGE_DIR / ".cache"

_TRUE = {"1", "true", "yes", "y", "on", "sim"}


def _env(name: str) -> str | None:
    """Lê uma variável de ambiente já normalizada (string vazia -> None)."""
    value = os.environ.get(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


def _env_path(name: str, default: Path) -> Path:
    raw = _env(name)
    return Path(raw).expanduser() if raw else default


def _env_float(name: str, default: float) -> float:
    raw = _env(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = _env(name)
    if raw is None:
        return default
    try:
        return int(float(raw))
    except ValueError:
        return default


def _env_bool(name: str, default: bool = False) -> bool:
    raw = _env(name)
    if raw is None:
        return default
    return raw.lower() in _TRUE


@dataclass(frozen=True)
class Config:
    """Configuração efetiva (credenciais, caminhos, limites)."""

    api_key: str | None = None
    access_token: str | None = None
    language: str = "en-US"
    index_path: Path = DEFAULT_INDEX_PATH
    cache_dir: Path = DEFAULT_CACHE_DIR
    cache_ttl: int = 7 * 24 * 3600
    details_ttl: int = 30 * 24 * 3600
    timeout: float = 20.0
    rate_limit: float = 3.0
    retries: int = 3
    offline: bool = False

    @property
    def has_credentials(self) -> bool:
        return bool(self.api_key or self.access_token)

    def with_overrides(self, **overrides) -> "Config":
        """Cópia com apenas os valores não-``None`` trocados."""
        clean = {k: v for k, v in overrides.items() if v is not None}
        return replace(self, **clean) if clean else self

    @classmethod
    def from_env(cls) -> "Config":
        """Config a partir do ambiente (sem validar credenciais)."""
        return cls(
            api_key=_env("TMDB_API_KEY"),
            access_token=_env("TMDB_ACCESS_TOKEN"),
            language=_env("TMDB_LANGUAGE") or "en-US",
            index_path=_env_path("TMDB_INDEX", DEFAULT_INDEX_PATH),
            cache_dir=_env_path("TMDB_CACHE_DIR", DEFAULT_CACHE_DIR),
            cache_ttl=_env_int("TMDB_CACHE_TTL", 7 * 24 * 3600),
            details_ttl=_env_int("TMDB_DETAILS_TTL", 30 * 24 * 3600),
            timeout=_env_float("TMDB_TIMEOUT", 20.0),
            rate_limit=_env_float("TMDB_RATE_LIMIT", 3.0),
            retries=max(0, _env_int("TMDB_RETRIES", 3)),
            offline=_env_bool("TMDB_OFFLINE", False),
        )


def default_config() -> Config:
    """Atalho para ``Config.from_env()`` (cache não é memorizado de propósito)."""
    return Config.from_env()
