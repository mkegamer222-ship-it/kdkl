"""Recursos que só existem porque os catálogos estão juntos."""

from .busca import BuscaUnificada
from .comparador import Comparador
from .disponibilidade import MatrizDisponibilidade
from .historico import Historico
from .identidade import Identidade
from .reproducao import FusaoReproducao
from .saude import Saude
from .titulo import FusaoTitulos

__all__ = [
    "BuscaUnificada",
    "Comparador",
    "FusaoTitulos",
    "FusaoReproducao",
    "MatrizDisponibilidade",
    "Historico",
    "Saude",
    "Identidade",
]