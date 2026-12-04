"""Carga dos clientes originais que vivem em ``fornecedores/``.

Os pacotes originais continuam intocados; esta camada apenas garante que as
pastas certas estejam no ``sys.path`` na hora de importar. Todo import é
lazy: a API sobe mesmo sem ``requests``/``cryptography``/``protobuf``, e cada
provedor reporta a dependência que falta.
"""

from __future__ import annotations

import importlib
import importlib.util
import sys
import threading
from pathlib import Path
from types import ModuleType

from .config import FORNECEDORES

_trava = threading.RLock()
_pastas_adicionadas: set[str] = set()


def pastas_necessarias() -> list[Path]:
    return [
        FORNECEDORES / "carnavalflicks",
        FORNECEDORES / "carnavalflicks" / "tools",
        FORNECEDORES / "pipocatube",
        FORNECEDORES / "zapptv",
        FORNECEDORES / "fenixflix",
    ]


def preparar_caminhos() -> list[Path]:
    """Adiciona as pastas dos clientes ao final de ``sys.path`` (uma vez)."""
    adicionadas: list[Path] = []
    with _trava:
        for pasta in pastas_necessarias():
            chave = str(pasta)
            if not pasta.is_dir() or chave in _pastas_adicionadas:
                continue
            sys.path.append(chave)
            _pastas_adicionadas.add(chave)
            adicionadas.append(pasta)
    return adicionadas


def modulo_disponivel(nome: str) -> bool:
    preparar_caminhos()
    try:
        return importlib.util.find_spec(nome) is not None
    except (ImportError, ValueError):
        return False


def importar(nome: str) -> ModuleType:
    """Importa um módulo dos fornecedores, preservando o código original."""
    preparar_caminhos()
    with _trava:
        return importlib.import_module(nome)


def recarregar(nome: str) -> ModuleType:
    preparar_caminhos()
    with _trava:
        modulo = sys.modules.get(nome)
        return importlib.reload(modulo) if modulo is not None else importlib.import_module(nome)