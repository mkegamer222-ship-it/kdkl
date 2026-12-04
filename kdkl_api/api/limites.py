"""Small in-process sliding-window limiter for unauthenticated public routes."""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class ResultadoLimite:
    permitido: bool
    restante: int
    retry_after: int = 0


class LimitadorJanela:
    """Apply a bounded sliding-window quota per caller and per process.

    This is intentionally dependency-free. For multiple Render instances the
    limit is per instance; deployments needing a shared quota should enforce it
    at an API gateway or use a shared store such as Redis.
    """

    def __init__(
        self,
        limite: int = 120,
        janela: int = 60,
        *,
        relogio: Callable[[], float] = time.monotonic,
        max_chaves: int = 10_000,
    ):
        self.limite = max(1, int(limite))
        self.janela = max(1, int(janela))
        self.max_chaves = max(100, int(max_chaves))
        self._relogio = relogio
        self._requisicoes: dict[str, deque[float]] = {}
        self._trava = threading.Lock()

    def verificar(self, chave: str) -> ResultadoLimite:
        agora = self._relogio()
        corte = agora - self.janela
        chave = str(chave or "desconhecido")[:200]
        with self._trava:
            fila = self._requisicoes.setdefault(chave, deque())
            while fila and fila[0] <= corte:
                fila.popleft()
            if len(fila) >= self.limite:
                retry = max(1, math.ceil(self.janela - (agora - fila[0])))
                return ResultadoLimite(False, 0, retry)
            fila.append(agora)
            if len(self._requisicoes) > self.max_chaves:
                self._limpar_chaves(corte)
            return ResultadoLimite(True, max(0, self.limite - len(fila)))

    def _limpar_chaves(self, corte: float) -> None:
        expiradas = [
            chave for chave, fila in self._requisicoes.items()
            if not fila or fila[-1] <= corte
        ]
        for chave in expiradas:
            self._requisicoes.pop(chave, None)
        while len(self._requisicoes) > self.max_chaves:
            chave_antiga = min(
                self._requisicoes,
                key=lambda chave: self._requisicoes[chave][-1] if self._requisicoes[chave] else float("-inf"),
            )
            self._requisicoes.pop(chave_antiga, None)
