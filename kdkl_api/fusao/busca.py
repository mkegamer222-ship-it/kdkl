"""Busca federada: consulta os provedores em paralelo e desduplica."""

from __future__ import annotations

import time
from typing import Any

from ..erros import ErroTMDB, ErroValidacao
from ..modelos import chave_tmdb, normalizar_tipo
from ..util import normalizar_titulo, executar_paralelo, similaridade, slug


class _Conjunto:
    """Union-find mínimo para agrupar resultados equivalentes."""

    def __init__(self, tamanho: int):
        self.pai = list(range(tamanho))

    def achar(self, item: int) -> int:
        while self.pai[item] != item:
            self.pai[item] = self.pai[self.pai[item]]
            item = self.pai[item]
        return item

    def unir(self, a: int, b: int) -> None:
        raiz_a, raiz_b = self.achar(a), self.achar(b)
        if raiz_a != raiz_b:
            self.pai[raiz_b] = raiz_a


class BuscaUnificada:
    def __init__(self, registro):
        self.registro = registro

    # ------------------------------------------------------------- público
    def buscar(
        self,
        consulta: str,
        provedores: list[str] | None = None,
        limite: int | None = None,
        incluir_tmdb: bool = True,
    ) -> dict:
        consulta = (consulta or "").strip()
        if len(consulta) < 2:
            raise ErroValidacao("informe ao menos 2 caracteres para buscar")
        inicio = time.perf_counter()
        config = self.registro.config
        try:
            limite = max(1, min(int(limite or config.limite_busca), 100))
        except (TypeError, ValueError):
            limite = max(1, min(int(config.limite_busca), 100))
        nomes = self.registro.selecionar(provedores)

        tarefas = {
            nome: (lambda nome=nome: self.registro.provedor(nome).buscar(consulta, config.limite_por_provedor))
            for nome in nomes
        }
        resultados, erros = executar_paralelo(
            tarefas,
            timeout=config.timeout_rede + 10,
            paralelo=config.paralelo,
        )

        itens = []
        por_provedor = {nome: 0 for nome in nomes}
        vistos: set[tuple[str, str]] = set()
        for nome, lista in resultados.items():
            if not isinstance(lista, (list, tuple)):
                continue
            for item in lista:
                if not hasattr(item, "provedor") or not hasattr(item, "ref"):
                    continue
                marca = (item.provedor, item.ref.id)
                if marca in vistos:
                    continue
                vistos.add(marca)
                itens.append(item)
                por_provedor[nome] = por_provedor.get(nome, 0) + 1

        grupos = self._agrupar(itens, consulta)
        chaves_tmdb = {grupo["_tmdb_key"] for grupo in grupos if grupo.get("_tmdb_key")}
        avisos: list[str] = []
        tmdb_consultado = False
        if incluir_tmdb and self.registro.tmdb.configurado:
            try:
                extras = self.registro.tmdb.buscar(consulta)
                tmdb_consultado = True
                for achado in extras:
                    chave = chave_tmdb(achado["tmdb_id"], achado["tipo"])
                    if chave in chaves_tmdb:
                        continue
                    nota = self._pontuar_texto(consulta, achado.get("titulo"), achado.get("ano"))
                    if nota < 0.55:
                        continue
                    chaves_tmdb.add(chave)
                    grupos.append({
                        "id": chave,
                        "tmdb_id": achado["tmdb_id"],
                        "tipo": achado["tipo"],
                        "titulo": achado.get("titulo") or "",
                        "ano": achado.get("ano"),
                        "poster": achado.get("poster") or "",
                        "sinopse": achado.get("sinopse") or "",
                        "nota": achado.get("nota"),
                        "fontes": ["tmdb"],
                        "refs": [],
                        "score": nota,
                        "vinculo": None,
                        "origem": "tmdb",
                        "_tmdb_key": chave,
                    })
            except ErroTMDB as exc:
                avisos.append(f"TMDB indisponivel: {exc}")
            except Exception as exc:  # noqa: BLE001
                avisos.append(f"TMDB falhou: {type(exc).__name__}: {exc}")

        grupos.sort(key=lambda g: (-g["score"], -len(g["fontes"]), (g["titulo"] or "").lower()))
        grupos = grupos[:limite]
        for grupo in grupos:
            grupo.pop("_tmdb_key", None)
        if erros:
            avisos.append("busca parcial: " + "; ".join(f"{nome}: {msg}" for nome, msg in erros.items()))
        return {
            "consulta": consulta,
            "total": len(grupos),
            "resultados": grupos,
            "por_provedor": por_provedor,
            "erros": erros,
            "avisos": avisos,
            "tmdb_consultado": tmdb_consultado,
            "duracao_ms": round((time.perf_counter() - inicio) * 1000, 1),
        }

    # ------------------------------------------------------------- grupos
    def _agrupar(self, itens: list, consulta: str) -> list[dict]:
        if not itens:
            return []
        grafo = self.registro.grafo
        entradas = []
        for item in itens:
            try:
                entrada = grafo.por_ref(item.provedor, item.ref.id)
            except (TypeError, ValueError):
                entrada = None
            entradas.append(entrada if isinstance(entrada, dict) else None)
        conjunto = _Conjunto(len(itens))
        for a in range(len(itens)):
            for b in range(a + 1, len(itens)):
                if self._equivalentes(itens[a], itens[b], entradas[a], entradas[b]):
                    conjunto.unir(a, b)

        por_raiz: dict[int, list[int]] = {}
        for indice in range(len(itens)):
            por_raiz.setdefault(conjunto.achar(indice), []).append(indice)

        grupos: list[dict] = []
        for indices in por_raiz.values():
            membros = [itens[i] for i in indices]
            entrada = next((entradas[i] for i in indices if entradas[i]), None)
            refs: dict[str, Any] = {}
            for membro in membros:
                refs.setdefault(membro.provedor, membro.ref)
            tipo = (entrada or {}).get("tipo") or next((m.tipo for m in membros if m.tipo), None)
            nota = max(self._pontuar_texto(consulta, m.titulo, m.ano) for m in membros)
            nota = round(min(1.0, nota + 0.01 * max(0, len(membros) - 1)), 4)
            titulo = (entrada or {}).get("titulo") or next((m.titulo for m in membros if m.titulo), "")
            ano = (entrada or {}).get("ano") or next((m.ano for m in membros if m.ano), None)
            poster = next((m.poster for m in membros if m.poster), "")
            sinopse = next((m.sinopse for m in membros if m.sinopse), "")
            avaliacao = next((m.nota for m in membros if m.nota is not None), None)
            tmdb_id = (entrada or {}).get("tmdb_id")
            chave = f"local:{tipo or '?'}:{slug(titulo)}:{ano or '?'}"
            if entrada:
                try:
                    chave = chave_tmdb(tmdb_id, tipo)
                except (TypeError, ValueError):
                    tmdb_id = None
            grupos.append({
                "id": chave,
                "tmdb_id": tmdb_id,
                "tipo": tipo,
                "titulo": titulo,
                "ano": ano,
                "poster": poster,
                "sinopse": sinopse,
                "nota": avaliacao,
                "fontes": sorted(refs),
                "refs": [ref.para_dict() for ref in refs.values()],
                "score": nota,
                "vinculo": (
                    {
                        "status": entrada.get("status"),
                        "confianca": entrada.get("confianca"),
                        "votos": entrada.get("votos"),
                    }
                    if entrada else None
                ),
                "origem": "provedores",
                "_tmdb_key": None,
            })
            if tmdb_id:
                try:
                    grupos[-1]["_tmdb_key"] = chave_tmdb(tmdb_id, tipo)
                except (TypeError, ValueError):
                    grupos[-1]["_tmdb_key"] = None
        return grupos

    @staticmethod
    def _equivalentes(a, b, entrada_a, entrada_b) -> bool:
        if entrada_a and entrada_b:
            return (
                entrada_a.get("tipo") == entrada_b.get("tipo")
                and entrada_a.get("tmdb_id") == entrada_b.get("tmdb_id")
            )
        tipo_a, tipo_b = normalizar_tipo(a.tipo), normalizar_tipo(b.tipo)
        if tipo_a and tipo_b and tipo_a != tipo_b:
            return False
        try:
            ano_a, ano_b = int(a.ano), int(b.ano)
        except (TypeError, ValueError):
            ano_a, ano_b = None, None
        if ano_a is not None and ano_b is not None and abs(ano_a - ano_b) > 1:
            return False
        if not a.titulo or not b.titulo:
            return False
        if normalizar_titulo(a.titulo) == normalizar_titulo(b.titulo):
            return True
        return similaridade(a.titulo, b.titulo) >= 0.93

    @staticmethod
    def _pontuar_texto(consulta: str, titulo: str | None, ano: Any = None) -> float:
        alvo, candidato = normalizar_titulo(consulta), normalizar_titulo(titulo)
        if not candidato:
            return 0.0
        if alvo == candidato:
            nota = 1.0
        else:
            nota = similaridade(consulta, titulo)
            if candidato.startswith(alvo):
                nota = min(1.0, nota + 0.05)
        return round(max(0.0, min(1.0, nota)), 4)