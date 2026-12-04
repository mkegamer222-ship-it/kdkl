"""Normalização de texto e datas usada no casamento com a TMDB.

Sem dependências externas: só ``unicodedata``, ``re`` e ``difflib``.
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from datetime import datetime, timezone

_NON_WORD = re.compile(r"[^\w\s]+", re.UNICODE)
_SPACES = re.compile(r"\s+")


def strip_accents(text: str) -> str:
    """Remove diacríticos preservando as letras (``Ação`` -> ``Acao``)."""
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def normalize_text(text: str | None) -> str:
    """Minúsculas, sem acento, sem pontuação, espaços colapsados."""
    if not text:
        return ""
    value = strip_accents(str(text)).lower()
    value = _NON_WORD.sub(" ", value)
    return _SPACES.sub(" ", value).strip()


def normalize_title(text: str | None) -> str:
    """Igual a :func:`normalize_text`, mas também remove artigos iniciais.

    A remoção de ``the``/``a``/``o``/``os``/``as``/``um``/``uma`` no começo evita
    perder o casamento entre ``The Body`` e ``Body``; o título original é mantido
    nos relatórios, apenas a comparação usa a forma curta.
    """
    value = normalize_text(text)
    for article in ("the ", "a ", "an ", "o ", "os ", "as ", "um ", "uma "):
        if value.startswith(article) and len(value) > len(article) + 2:
            return value[len(article):]
    return value


def tokenize(text: str | None) -> list[str]:
    return [tok for tok in normalize_text(text).split(" ") if tok]


def title_similarity(left: str | None, right: str | None) -> float:
    """Similaridade 0..1 entre dois títulos.

    Regras: igualdade normalizada -> 1.0; senão ``max(difflib ratio, Jaccard
    de tokens)``. Títulos vazios nunca casam (0.0), o que evita que um campo
    ausente "aprove" um candidato.
    """
    a = normalize_title(left)
    b = normalize_title(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    ratio = difflib.SequenceMatcher(None, a, b).ratio()
    tokens_a, tokens_b = set(a.split()), set(b.split())
    union = tokens_a | tokens_b
    jaccard = len(tokens_a & tokens_b) / len(union) if union else 0.0
    return round(max(ratio, jaccard), 4)


def _as_number(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def year_from_ms(value) -> int | None:
    """Extrai o ano (UTC) de um timestamp em milissegundos (ou segundos)."""
    number = _as_number(value)
    if number is None or number <= 0:
        return None
    if number > 1e11:  # ms
        number /= 1000.0
    if number < 0 or number > 4e9:
        return None
    try:
        return datetime.fromtimestamp(number, timezone.utc).year
    except (OverflowError, OSError, ValueError):
        return None


def parse_year(value) -> int | None:
    """Aceita 2025, "2025", "2025-11-11", timestamp ms e datas ISO."""
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if not text:
        return None
    number = _as_number(text)
    if number is not None:
        if number > 1e10:
            return year_from_ms(number)
        if 1800 <= number <= 2200:
            return int(number)
    match = re.match(r"^(\d{4})[-/.]", text)
    if match:
        year = int(match.group(1))
        return year if 1800 <= year <= 2200 else None
    return None


def overlap_score(app_values, tmdb_values) -> float | None:
    """Interseção normalizada / menor conjunto.

    ``None`` quando algum dos lados está vazio: o chamador redistribui o peso em
    vez de penalizar o candidato por um dado que o app não expõe.
    """
    left = {normalize_text(v) for v in (app_values or []) if normalize_text(v)}
    right = {normalize_text(v) for v in (tmdb_values or []) if normalize_text(v)}
    if not left or not right:
        return None
    return round(len(left & right) / min(len(left), len(right)), 4)


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))
