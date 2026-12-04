"""Histórico unificado e retomada entre provedores diferentes."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

from ..erros import ErroValidacao
from ..modelos import Referencia, chave_tmdb, normalizar_tipo
from ..util import agora_iso, flutuante, inteiro

SCHEMA = "kdkl/historico/v1"


class Historico:
    """Progresso por título canônico; a mesma posição vale nos apps."""

    def __init__(self, config):
        self.caminho = Path(config.caminho("historico.json"))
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
                    raise ErroValidacao(f"historico ilegivel em {self.caminho}: {exc}") from exc
                if not isinstance(dados, dict) or not isinstance(dados.get("itens", {}), dict):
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
            temporario.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(temporario, self.caminho)

    # ------------------------------------------------------------- chaves
    @staticmethod
    def chave(
        tmdb_id: int | None,
        tipo: str | None,
        temporada: int | None = None,
        episodio: int | None = None,
        provedor: str | None = None,
        ref_id: str | None = None,
    ) -> str:
        if tmdb_id:
            base = chave_tmdb(int(tmdb_id), normalizar_tipo(tipo) or "movie")
        elif provedor and ref_id:
            base = f"local:{provedor}:{ref_id}"
        else:
            raise ErroValidacao("informe tmdb_id ou um par provedor/ref")
        return f"{base}:{temporada or 0}:{episodio or 0}"

    # ------------------------------------------------------------ escrita
    def registrar(
        self,
        *,
        tmdb_id: Any = None,
        tipo: Any = None,
        temporada: Any = None,
        episodio: Any = None,
        posicao: Any = 0,
        duracao: Any = None,
        provedor: str = "",
        ref: Referencia | dict | None = None,
        titulo: str = "",
        ano: Any = None,
        poster: str = "",
        concluido: bool | None = None,
    ) -> dict:
        tmdb = inteiro(tmdb_id)
        tipo_normalizado = normalizar_tipo(tipo) or ("movie" if tmdb else None)
        referencia = Referencia.de_dict(ref, provedor=provedor) if ref else None
        chave = self.chave(
            tmdb, tipo_normalizado, inteiro(temporada), inteiro(episodio),
            provedor=provedor or (referencia.provedor if referencia else None),
            ref_id=referencia.id if referencia else None,
        )
        posicao_valor = max(0.0, flutuante(posicao, 0.0) or 0.0)
        duracao_valor = flutuante(duracao)
        if duracao_valor is not None and duracao_valor <= 0:
            duracao_valor = None
        percentual = None
        if duracao_valor:
            percentual = round(min(1.0, posicao_valor / duracao_valor), 4)
        if concluido is None:
            concluido = bool(percentual is not None and percentual >= 0.92)
        with self._trava:
            dados = self.carregar()
            anterior = dados["itens"].get(chave)
            if not isinstance(anterior, dict):
                anterior = {}
            registro = {
                "chave": chave,
                "tmdb_id": tmdb,
                "tipo": tipo_normalizado,
                "titulo": titulo or anterior.get("titulo") or "",
                "ano": inteiro(ano) if ano is not None else anterior.get("ano"),
                "poster": poster or anterior.get("poster") or "",
                "temporada": inteiro(temporada),
                "episodio": inteiro(episodio),
                "posicao": round(posicao_valor, 1),
                "duracao": round(duracao_valor, 1) if duracao_valor else None,
                "percentual": percentual,
                "concluido": bool(concluido),
                "provedor": provedor or (referencia.provedor if referencia else ""),
                "ref": referencia.para_dict() if referencia else anterior.get("ref"),
                "criadoEm": anterior.get("criadoEm") or agora_iso(),
                "atualizadoEm": agora_iso(),
                "eventos": (inteiro(anterior.get("eventos")) or 0) + 1,
            }
            dados["itens"][chave] = registro
            self.salvar()
            return registro

    def remover(self, chave: str) -> bool:
        with self._trava:
            dados = self.carregar()
            if chave not in dados["itens"]:
                return False
            del dados["itens"][chave]
            self.salvar()
            return True

    # ------------------------------------------------------------ leitura
    @staticmethod
    def _registro_valido(item: Any) -> bool:
        if not isinstance(item, dict) or not isinstance(item.get("chave"), str) or not item["chave"].strip():
            return False
        try:
            if (inteiro(item.get("tmdb_id")) or 0) > 0:
                return True
        except (TypeError, ValueError):
            return False
        return bool(item.get("provedor") and isinstance(item.get("ref"), dict) and item["ref"].get("id"))

    def obter(
        self,
        tmdb_id: int,
        tipo: str,
        temporada: int | None = None,
        episodio: int | None = None,
    ) -> dict | None:
        try:
            chave = self.chave(tmdb_id, tipo, temporada, episodio)
        except ErroValidacao:
            return None
        with self._trava:
            item = self.carregar()["itens"].get(chave)
        return item if isinstance(item, dict) else None

    def continuar(self, limite: int = 20, tipo: str | None = None) -> list[dict]:
        return self._listar(limite, tipo, apenas_em_andamento=True)

    def recentes(self, limite: int = 50, tipo: str | None = None) -> list[dict]:
        return self._listar(limite, tipo, apenas_em_andamento=False)

    def _listar(self, limite: int, tipo: str | None, apenas_em_andamento: bool) -> list[dict]:
        tipo_normalizado = normalizar_tipo(tipo) if tipo else None
        with self._trava:
            itens = list(self.carregar()["itens"].values())
        saida = []
        for item in itens:
            if not self._registro_valido(item):
                continue
            if tipo_normalizado and item.get("tipo") != tipo_normalizado:
                continue
            if apenas_em_andamento and item.get("concluido"):
                continue
            if apenas_em_andamento and not (item.get("posicao") or 0) > 0:
                continue
            saida.append(item)
        saida.sort(key=lambda item: item.get("atualizadoEm") or "", reverse=True)
        try:
            limite_numero = max(1, min(int(limite), 1000))
        except (TypeError, ValueError):
            limite_numero = 20
        return saida[:limite_numero]

    def resumo(self) -> dict:
        with self._trava:
            itens = list(self.carregar()["itens"].values())
        itens = [item for item in itens if self._registro_valido(item)]
        return {
            "total": len(itens),
            "em_andamento": sum(1 for i in itens if not i.get("concluido") and (i.get("posicao") or 0) > 0),
            "concluidos": sum(1 for i in itens if i.get("concluido")),
            "tempo_total_seg": int(sum(flutuante(i.get("posicao"), 0.0) or 0.0 for i in itens)),
            "por_provedor": {
                nome: sum(1 for i in itens if i.get("provedor") == nome)
                for nome in {i.get("provedor") for i in itens if i.get("provedor")}
            },
            "atualizadoEm": self.carregar().get("atualizadoEm"),
        }

    # --------------------------------------------------------- integração
    def sincronizar(self, provedores: dict[str, Any], limite: int = 20) -> dict:
        """Reenvia o progresso local para os provedores que aceitam escrita."""
        with self._trava:
            itens = [
                item for item in self.carregar()["itens"].values()
                if self._registro_valido(item) and item.get("provedor") in provedores and item.get("ref")
            ]
        resultados = []
        try:
            limite_numero = max(1, min(int(limite), 1000))
        except (TypeError, ValueError):
            limite_numero = 20
        for item in itens[:limite_numero]:
            provedor = provedores[item["provedor"]]
            referencia = Referencia.de_dict(item["ref"])
            try:
                resposta = provedor.registrar_progresso(
                    referencia,
                    item.get("temporada"),
                    item.get("episodio"),
                    item.get("posicao") or 0,
                    item.get("duracao"),
                )
            except Exception as exc:  # noqa: BLE001
                resposta = {"suportado": False, "ok": False, "erro": f"{type(exc).__name__}: {exc}"}
            resultados.append({
                "chave": item["chave"],
                "provedor": item["provedor"],
                "resultado": resposta,
            })
        return {"total": len(resultados), "resultados": resultados}