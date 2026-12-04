"""Adaptadores dos catálogos originais e do FenixFlix."""

from .base import Provedor
from .carnaval import ProvedorCarnaval
from .fenix import ProvedorFenix
from .pipoca import ProvedorPipoca
from .zapp import ProvedorZapp

PROVEDORES = {
    ProvedorCarnaval.nome: ProvedorCarnaval,
    ProvedorPipoca.nome: ProvedorPipoca,
    ProvedorZapp.nome: ProvedorZapp,
    ProvedorFenix.nome: ProvedorFenix,
}

__all__ = [
    "Provedor",
    "ProvedorCarnaval",
    "ProvedorPipoca",
    "ProvedorZapp",
    "ProvedorFenix",
    "PROVEDORES",
]