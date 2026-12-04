"""KDKL API: catálogos CarnavalFlicks, PipocaTube, ZappTV, FenixFlix, FastCine e Veyra.

A camada de fusão transforma APIs com protocolos e IDs diferentes em uma
única API com identidade canônica por TMDB ID, busca federada, reprodução
com failover, mapa de disponibilidade, histórico único e grafo de vínculos
construído por consenso entre os catálogos.
"""

from .config import Configuracao
from .erros import (
    ErroAcessoNegado,
    ErroConfiguracao,
    ErroLimiteRequisicoes,
    ErroNaoEncontrado,
    ErroProvedor,
    ErroTMDB,
    ErroUnificado,
    ErroValidacao,
    ProvedorIndisponivel,
)
from .favoritos import Favoritos
from .preferencias import Preferencias
from .registro import Registro

__all__ = [
    "Configuracao",
    "Favoritos",
    "Preferencias",
    "Registro",
    "ErroUnificado",
    "ErroAcessoNegado",
    "ErroLimiteRequisicoes",
    "ErroConfiguracao",
    "ErroNaoEncontrado",
    "ErroProvedor",
    "ErroTMDB",
    "ErroValidacao",
    "ProvedorIndisponivel",
]

__version__ = "3.1.0"
