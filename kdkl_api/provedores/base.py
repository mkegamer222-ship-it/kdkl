"""Contrato comum aos provedores."""

from __future__ import annotations

import threading
import time
from abc import ABC, abstractmethod
from typing import Any

from .. import compat
from ..config import Configuracao
from ..erros import ErroProvedor, ProvedorIndisponivel
from ..modelos import Faixa, ItemBusca, Referencia, Reproducao, Titulo, normalizar_tipo
from ..tmdb.grafo import Grafo
from ..util import sondar_url


class Provedor(ABC):
    """Interface única sobre APIs com protocolos completamente diferentes."""

    nome: str = ""
    rotulo: str = ""
    dependencias: tuple[str, ...] = ()

    def __init__(self, config: Configuracao, grafo: Grafo):
        self.config = config
        self.grafo = grafo
        self._trava = threading.RLock()

    # --------------------------------------------------------- estrutura
    def _garantir_dependencias(self) -> None:
        faltando = [nome for nome in self.dependencias if not compat.modulo_disponivel(nome)]
        if faltando:
            raise ProvedorIndisponivel(
                self.nome,
                "dependencias ausentes: " + " e ".join(faltando),
                detalhe="instale com: pip install -r requirements.txt",
            )

    @property
    def disponivel(self) -> bool:
        try:
            self._garantir_dependencias()
            return True
        except ProvedorIndisponivel:
            return False

    def __repr__(self) -> str:  # pragma: no cover - conveniência
        return f"<{type(self).__name__} nome={self.nome!r}>"

    # -------------------------------------------------------------- saúde
    def saude(self) -> dict:
        """Checa o provedor sem lançar exceção; sempre devolve um dicionário."""
        inicio = time.perf_counter()
        try:
            self._garantir_dependencias()
            detalhe = self._sondar_saude()
            return {
                "provedor": self.nome,
                "rotulo": self.rotulo,
                "ok": True,
                "latencia_ms": round((time.perf_counter() - inicio) * 1000, 1),
                "detalhe": detalhe,
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "provedor": self.nome,
                "rotulo": self.rotulo,
                "ok": False,
                "latencia_ms": round((time.perf_counter() - inicio) * 1000, 1),
                "erro": self.texto_erro(exc),
            }

    def _sondar_saude(self) -> Any:
        """Checagem leve; por padrão só valida dependências."""
        return {"disponivel": True}

    # ---------------------------------------------------------- contrato
    @abstractmethod
    def buscar(self, consulta: str, limite: int = 10) -> list[ItemBusca]:
        """Busca no catálogo nativo e devolve itens normalizados."""

    @abstractmethod
    def detalhar(self, ref: Referencia) -> Titulo:
        """Metadados completos do título (inclui episódios da temporada)."""

    @abstractmethod
    def reproduzir(
        self,
        ref: Referencia,
        temporada: int | None = None,
        episodio: int | None = None,
        qualidade: int | None = None,
        audio: str | None = None,
    ) -> Reproducao:
        """Obtém URLs reproduzíveis para o título/episódio.

        `audio` é uma preferência (dublado/legendado/nacional/original), não um
        filtro obrigatório: cada provedor pode expor ou ignorar essa informação.
        """

    # ---------------------------------------------------------- opcionais
    def verificar(self, faixa: Faixa) -> dict:
        resultado = sondar_url(
            faixa.url,
            cabecalhos=faixa.cabecalhos,
            timeout=self.config.timeout_probe,
            max_bytes=self.config.bytes_probe,
        )
        resultado["verificado_por"] = "sonda-http"
        return resultado

    def exportar_vinculos(self, incluir_exemplos: bool = True) -> list[dict]:
        """Vínculos nativos que o provedor já conhece (TMDB <-> ID)."""
        return []

    def registrar_progresso(
        self,
        ref: Referencia,
        temporada: int | None,
        episodio: int | None,
        posicao: float,
        duracao: float | None,
    ) -> dict:
        return {"suportado": False, "motivo": f"{self.nome} nao expoe envio de progresso"}

    # ------------------------------------------------------------- apoio
    def resolver_tmdb(
        self,
        tmdb_id: int,
        tipo: str,
        temporada: int | None = None,
        episodio: int | None = None,
    ) -> Referencia | None:
        """Resolve um TMDB ID para o ID nativo usando o grafo consolidado."""
        entrada = self.grafo.obter(tmdb_id, normalizar_tipo(tipo) or "movie")
        if not isinstance(entrada, dict) or not entrada:
            return None
        provedores = entrada.get("provedores")
        if not isinstance(provedores, dict):
            return None
        dados = provedores.get(self.nome)
        if not dados:
            return None
        ref = self.grafo._ref_do_provedor(dados, temporada)  # noqa: SLF001 - mesma camada
        if ref is None:
            return None
        return ref.com(temporada=temporada, episodio=episodio)

    def texto_erro(self, exc: BaseException) -> str:
        if isinstance(exc, ErroProvedor):
            return exc.mensagem
        return f"{type(exc).__name__}: {exc}"

    def erro(self, exc: BaseException, *, acao: str = "") -> ErroProvedor:
        if isinstance(exc, ErroProvedor):
            return exc
        prefixo = f"{acao}: " if acao else ""
        return ErroProvedor(self.nome, f"{prefixo}{type(exc).__name__}: {exc}")