"""Saúde federada dos provedores e do grafo de vínculos."""

from __future__ import annotations

import time

from ..util import agora_iso, executar_paralelo


class Saude:
    def __init__(self, registro):
        self.registro = registro

    def verificar(self, provedores: list[str] | None = None) -> dict:
        inicio = time.perf_counter()
        nomes = self.registro.selecionar(provedores)
        tarefas = {nome: (lambda nome=nome: self.registro.provedor(nome).saude()) for nome in nomes}
        resultados, erros = executar_paralelo(
            tarefas,
            timeout=self.registro.config.timeout_rede + 15,
            paralelo=self.registro.config.paralelo,
        )
        lista = []
        for nome in nomes:
            if nome in resultados:
                lista.append(resultados[nome])
            else:
                lista.append({
                    "provedor": nome,
                    "ok": False,
                    "erro": erros.get(nome, "sem resposta"),
                })
        return {
            "ok": bool(lista) and all(item.get("ok") for item in lista),
            "escopo": "health do adaptador; não testa URLs de reprodução",
            "geradoEm": agora_iso(),
            "duracao_ms": round((time.perf_counter() - inicio) * 1000, 1),
            "provedores": lista,
            "grafo": self.registro.grafo.estatisticas(),
            "tmdb": {
                "configurado": self.registro.tmdb.configurado,
                "idioma": self.registro.config.idioma_metadados,
            },
        }

    def teste_reproducao(self, limite: int = 3) -> dict:
        """Testa URLs de mídia reais com Range; disponibilidade do adaptador não basta."""
        inicio = time.perf_counter()
        try:
            limite_numero = max(1, min(int(limite), 20))
        except (TypeError, ValueError):
            limite_numero = 3
        entradas = [
            entrada for entrada in self.registro.grafo.listar(limite=1000)
            if isinstance(entrada, dict)
            and isinstance(entrada.get("provedores"), dict)
            and len(entrada["provedores"]) >= 2
            and isinstance(entrada.get("tmdb_id"), int)
            and not isinstance(entrada.get("tmdb_id"), bool)
            and entrada["tmdb_id"] > 0
            and entrada.get("tipo") in ("movie", "tv")
        ][:limite_numero]
        resultados = []
        for entrada in entradas:
            tipo = entrada["tipo"]
            temporada = 1 if tipo == "tv" else None
            episodio = 1 if tipo == "tv" else None
            refs = self.registro.grafo.refs(entrada["tmdb_id"], tipo, temporada)
            for nome, ref in refs.items():
                try:
                    reproducao = self.registro.provedor(nome).reproduzir(
                        ref, temporada=temporada, episodio=episodio,
                    )
                    recebidas = list(reproducao.faixas or [])
                    candidatas = []
                    for faixa in recebidas:
                        item = faixa.para_dict()
                        if self.registro.reproducao._faixa_web_valida(item):  # noqa: SLF001
                            candidatas.append(item)
                        if len(candidatas) >= 3:
                            break
                    if candidatas:
                        self.registro.reproducao._verificar(candidatas)  # noqa: SLF001
                    verificacoes = [
                        dict(item.get("verificacao") or {})
                        for item in candidatas
                    ]
                    reproduzivel = any(item.get("ok") is True for item in verificacoes)
                    item_resultado = {
                        "tmdb_id": entrada["tmdb_id"],
                        "tipo": tipo,
                        "titulo": entrada.get("titulo"),
                        "provedor": nome,
                        "ok": reproduzivel,
                        "faixas": len(candidatas),
                        "faixas_recebidas": len(recebidas),
                        "qualidades": [faixa.qualidade for faixa in recebidas],
                        "probe": "http-range",
                        "verificacoes": verificacoes,
                    }
                    if not reproduzivel:
                        item_resultado["erro"] = (
                            "nenhuma faixa web-ready respondeu ao probe HTTP Range"
                            if candidatas else "nenhuma faixa válida para reprodução web"
                        )
                    resultados.append(item_resultado)
                except Exception as exc:  # noqa: BLE001
                    resultados.append({
                        "tmdb_id": entrada["tmdb_id"],
                        "tipo": tipo,
                        "titulo": entrada.get("titulo"),
                        "provedor": nome,
                        "ok": False,
                        "faixas": 0,
                        "probe": "http-range",
                        "erro": f"{type(exc).__name__}: {exc}",
                    })
        return {
            "total": len(resultados),
            "ok": sum(1 for item in resultados if item.get("ok")),
            "probe": "http-range",
            "geradoEm": agora_iso(),
            "resultados": resultados,
            "duracao_ms": round((time.perf_counter() - inicio) * 1000, 1),
        }
