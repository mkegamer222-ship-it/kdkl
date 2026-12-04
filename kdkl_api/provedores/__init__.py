"""Adaptadores dos seis catálogos configurados na KDKL API."""

from .base import Provedor
from .carnaval import ProvedorCarnaval
from .fastcine import ProvedorFastCine
from .fenix import ProvedorFenix
from .pipoca import ProvedorPipoca
from .veyra import ProvedorVeyra
from .zapp import ProvedorZapp

PROVEDORES = {
    ProvedorCarnaval.nome: ProvedorCarnaval,
    ProvedorPipoca.nome: ProvedorPipoca,
    ProvedorZapp.nome: ProvedorZapp,
    ProvedorFenix.nome: ProvedorFenix,
    ProvedorFastCine.nome: ProvedorFastCine,
    ProvedorVeyra.nome: ProvedorVeyra,
}

__all__ = [
    "Provedor",
    "ProvedorCarnaval",
    "ProvedorPipoca",
    "ProvedorZapp",
    "ProvedorFenix",
    "ProvedorFastCine",
    "ProvedorVeyra",
    "PROVEDORES",
]