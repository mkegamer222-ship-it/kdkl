"""Matriz de disponibilidade e mapa de lacunas entre os catálogos."""

from __future__ import annotations

from collections import Counter

from ..erros import ErroValidacao
from ..modelos import normalizar_tipo


class MatrizDisponibilidade:
    def __init__(self, registro):
        self.registro = registro

    def _itens_padrao(self, limite: int = 200) -> list[dict]:
        saida = []
        for entrada in self.registro.grafo.listar(limite=limite):
            if not isinstance(entrada, dict):
                continue
            tmdb_id = entrada.get("tmdb_id")
            tipo = normalizar_tipo(entrada.get("tipo"))
            if isinstance(tmdb_id, int) and not isinstance(tmdb_id, bool) and tmdb_id > 0 and tipo in ("movie", "tv"):
                saida.append({"tmdb_id": tmdb_id, "tipo": tipo})
        return saida

    def matriz(self, itens: list[dict] | None = None, temporada: int | None = None) -> dict:
        provedores = list(self.registro.provedores)
        if itens is None:
            itens = self._itens_padrao()
        linhas: list[dict] = []
        for item in itens:
            tmdb_id = item.get("tmdb_id")
            tipo = normalizar_tipo(item.get("tipo"))
            if not isinstance(tmdb_id, int) or isinstance(tmdb_id, bool) or tmdb_id <= 0 or tipo not in ("movie", "tv"):
                raise ErroValidacao("cada item precisa de tmdb_id inteiro e tipo movie/tv")
            entrada = self.registro.grafo.obter(tmdb_id, tipo)
            if not isinstance(entrada, dict):
                entrada = {}
            refs = self.registro.grafo.refs(tmdb_id, tipo, temporada)
            colunas = {}
            for nome in provedores:
                colunas[nome] = {
                    "disponivel": nome in refs,
                    "ref": refs[nome].para_dict() if nome in refs else None,
                }
            linhas.append({
                "id": f"tmdb:{tipo}:{tmdb_id}",
                "tmdb_id": tmdb_id,
                "tipo": tipo,
                "titulo": (entrada or {}).get("titulo") or "",
                "ano": (entrada or {}).get("ano"),
                "status_vinculo": (entrada or {}).get("status", "sem-vinculo"),
                "provedores": colunas,
                "presentes": sorted(refs),
                "quantidade": len(refs),
            })
        resumo = self._resumo(linhas, provedores)
        return {
            "provedores": [
                {"nome": nome, "rotulo": self.registro.provedor(nome).rotulo}
                for nome in provedores
            ],
            "temporada": temporada,
            "total": len(linhas),
            "linhas": linhas,
            "resumo": resumo,
        }

    @staticmethod
    def _resumo(linhas: list[dict], provedores: list[str]) -> dict:
        totais = Counter()
        distribuicao = Counter()
        for linha in linhas:
            distribuicao[len(linha["presentes"])] += 1
            for nome in provedores:
                if nome in linha["presentes"]:
                    totais[nome] += 1
        total = len(linhas)
        return {
            "total": total,
            "por_provedor": {nome: totais.get(nome, 0) for nome in provedores},
            "lacunas_por_provedor": {nome: total - totais.get(nome, 0) for nome in provedores},
            "distribuicao": {str(chave): distribuicao.get(chave, 0) for chave in range(len(provedores) + 1)},
            "em_todos": distribuicao.get(len(provedores), 0),
            "em_um_so": distribuicao.get(1, 0),
            "em_nenhum": distribuicao.get(0, 0),
        }

    def lacunas(self, tipo: str | None = None, limite: int = 50, temporada: int | None = None) -> dict:
        tipo_normalizado = normalizar_tipo(tipo) if tipo else None
        try:
            limite = max(1, min(int(limite), 1000))
        except (TypeError, ValueError):
            limite = 50
        provedores = list(self.registro.provedores)
        entradas = self.registro.grafo.listar(tipo=tipo_normalizado, limite=1000)
        itens = []
        faltas = Counter()
        for entrada in entradas:
            if not isinstance(entrada, dict):
                continue
            tmdb_id = entrada.get("tmdb_id")
            tipo_entrada = entrada.get("tipo")
            if not isinstance(tmdb_id, int) or isinstance(tmdb_id, bool) or tmdb_id <= 0 or tipo_entrada not in ("movie", "tv"):
                continue
            refs = self.registro.grafo.refs(tmdb_id, tipo_entrada, temporada)
            ausentes = [nome for nome in provedores if nome not in refs]
            if not ausentes:
                continue
            for nome in ausentes:
                faltas[nome] += 1
            itens.append({
                "id": f"tmdb:{tipo_entrada}:{tmdb_id}",
                "tmdb_id": tmdb_id,
                "tipo": tipo_entrada,
                "titulo": entrada.get("titulo") or "",
                "ano": entrada.get("ano"),
                "presentes": sorted(refs),
                "ausentes": ausentes,
                "cobertura": len(refs),
            })
        itens.sort(key=lambda item: (item["cobertura"], item["titulo"].lower()))
        return {
            "total_titulos": len(entradas),
            "total_com_lacuna": len(itens),
            "faltas_por_provedor": {nome: faltas.get(nome, 0) for nome in provedores},
            "itens": itens[:limite],
        }

    def cobertura(self) -> dict:
        provedores = list(self.registro.provedores)
        entradas = self.registro.grafo.listar(limite=5000)
        por_provedor = Counter()
        por_tipo = Counter()
        por_status = Counter()
        distribuicao = Counter()
        for entrada in entradas:
            if not isinstance(entrada, dict):
                continue
            tmdb_id = entrada.get("tmdb_id")
            tipo_entrada = entrada.get("tipo")
            if not isinstance(tmdb_id, int) or isinstance(tmdb_id, bool) or tmdb_id <= 0 or tipo_entrada not in ("movie", "tv"):
                continue
            refs = self.registro.grafo.refs(tmdb_id, tipo_entrada)
            distribuicao[len(refs)] += 1
            por_tipo[tipo_entrada] += 1
            por_status[entrada.get("status", "?")] += 1
            for nome in refs:
                por_provedor[nome] += 1
        return {
            "total_titulos": len(entradas),
            "por_provedor": {nome: por_provedor.get(nome, 0) for nome in provedores},
            "por_tipo": dict(por_tipo),
            "por_status": dict(por_status),
            "distribuicao_cobertura": {str(k): v for k, v in sorted(distribuicao.items())},
            "atualizadoEm": self.registro.grafo.carregar().get("atualizadoEm"),
        }