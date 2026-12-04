"""Lista de favoritos/minha lista, compartilhada entre todos os provedores."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

from .erros import ErroNaoEncontrado, ErroValidacao
from .modelos import chave_tmdb, normalizar_tipo
from .util import agora_iso, ano_valido, flutuante, inteiro

SCHEMA = "kdkl/favoritos/v1"


class Favoritos:
    """Títulos salvos pelo usuário, com chave canônica TMDB."""

    def __init__(self, config):
        self.caminho = Path(config.caminho("favoritos.json"))
        self._trava = threading.RLock()
        self._dados: dict | None = None

    def carregar(self) -> dict:
        with self._trava:
            if self._dados is not None:
                return self._dados
            if self.caminho.exists():
                try:
                    dados = json.loads(self.caminho.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    raise ErroValidacao(f"favoritos ilegiveis em {self.caminho}: {exc}") from exc
                if not isinstance(dados, dict) or not isinstance(dados.get("itens"), dict):
                    raise ErroValidacao(f"formato invalido em {self.caminho}")
            else:
                dados = {"schema": SCHEMA, "atualizadoEm": agora_iso(), "itens": {}}
            dados.setdefault("schema", SCHEMA)
            dados.setdefault("itens", {})
            self._dados = dados
            return dados

    def salvar(self) -> None:
        with self._trava:
            dados = self.carregar()
            dados["atualizadoEm"] = agora_iso()
            self.caminho.parent.mkdir(parents=True, exist_ok=True)
            temporario = self.caminho.with_name(self.caminho.name + ".tmp")
            temporario.write_text(
                json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8"
            )
            os.replace(temporario, self.caminho)

    # ------------------------------------------------------------- escrita
    def adicionar(
        self,
        *,
        tmdb_id: Any,
        tipo: Any,
        titulo: str = "",
        ano: Any = None,
        poster: str = "",
        nota: Any = None,
        provedores: list[str] | None = None,
        observacao: str = "",
    ) -> dict:
        numero = inteiro(tmdb_id)
        tipo_normalizado = normalizar_tipo(tipo)
        if not numero or numero <= 0:
            raise ErroValidacao("tmdb_id invalido")
        if not tipo_normalizado:
            raise ErroValidacao("tipo deve ser movie ou tv")
        chave = chave_tmdb(numero, tipo_normalizado)
        with self._trava:
            dados = self.carregar()
            agora = agora_iso()
            antigo = dados["itens"].get(chave)
            if not isinstance(antigo, dict):
                antigo = {}
            if provedores is None:
                base_provedores = antigo.get("provedores") or []
            elif isinstance(provedores, str):
                base_provedores = provedores.split(",")
            elif isinstance(provedores, (list, tuple)):
                base_provedores = list(provedores)
            else:
                raise ErroValidacao("provedores precisa ser uma lista de textos")
            lista_provedores: list[str] = []
            for nome in base_provedores:
                if not isinstance(nome, str):
                    raise ErroValidacao("provedores precisa ser uma lista de textos")
                nome = nome.strip()
                if nome and nome not in lista_provedores:
                    lista_provedores.append(nome)
            if len(lista_provedores) > 50:
                raise ErroValidacao("provedores aceita no maximo 50 itens")
            item = {
                "chave": chave,
                "tmdb_id": numero,
                "tipo": tipo_normalizado,
                "titulo": str(titulo or antigo.get("titulo") or "").strip(),
                "ano": ano_valido(ano) or antigo.get("ano"),
                "poster": str(poster or antigo.get("poster") or ""),
                "nota": flutuante(nota, antigo.get("nota")),
                "provedores": lista_provedores,
                "observacao": str(observacao or antigo.get("observacao") or ""),
                "criadoEm": antigo.get("criadoEm") or agora,
                "atualizadoEm": agora,
            }
            dados["itens"][chave] = item
            self.salvar()
            return dict(item)

    def remover(self, chave: str) -> dict:
        chave = str(chave or "").strip()
        with self._trava:
            dados = self.carregar()
            item = dados["itens"].pop(chave, None)
            if item is None:
                raise ErroNaoEncontrado(f"favorito nao encontrado: {chave}")
            self.salvar()
            return item

    # ------------------------------------------------------------- leitura
    def obter(self, chave: str) -> dict | None:
        return self.carregar()["itens"].get(str(chave or "").strip())

    def listar(self, tipo: str | None = None, limite: int = 100) -> list[dict]:
        tipo_normalizado = normalizar_tipo(tipo) if tipo else None
        itens = [item for item in self.carregar()["itens"].values() if isinstance(item, dict)]
        if tipo_normalizado:
            itens = [item for item in itens if item.get("tipo") == tipo_normalizado]
        itens.sort(key=lambda item: item.get("atualizadoEm") or "", reverse=True)
        try:
            limite_numero = max(1, min(int(limite), 1000))
        except (TypeError, ValueError):
            limite_numero = 100
        return [dict(item) for item in itens[:limite_numero]]

    def resumo(self) -> dict:
        itens = [item for item in self.carregar()["itens"].values() if isinstance(item, dict)]
        por_tipo: dict[str, int] = {}
        for item in itens:
            tipo = item.get("tipo") or "movie"
            por_tipo[tipo] = por_tipo.get(tipo, 0) + 1
        return {
            "total": len(itens),
            "por_tipo": por_tipo,
            "arquivo": str(self.caminho),
        }

    def para_dict(self, tipo: str | None = None, limite: int = 100) -> dict:
        return {
            "schema": SCHEMA,
            "resumo": self.resumo(),
            "itens": self.listar(tipo=tipo, limite=limite),
        }
