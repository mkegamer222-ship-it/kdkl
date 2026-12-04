"""Identidade canônica: triangulação, conflitos e sugestões de vínculo."""

from __future__ import annotations

from ..erros import ErroNaoEncontrado, ErroValidacao
from ..modelos import Referencia, normalizar_tipo
from ..util import normalizar_titulo, similaridade


def _anos_divergem(a, b) -> bool:
    try:
        ano_a, ano_b = int(a), int(b)
    except (TypeError, ValueError):
        return False
    return abs(ano_a - ano_b) > 1


class Identidade:
    def __init__(self, registro):
        self.registro = registro

    def estatisticas(self) -> dict:
        return self.registro.grafo.estatisticas()

    def conflitos(self) -> list[dict]:
        return self.registro.grafo.conflitos()

    # ----------------------------------------------------------- validação
    def validar(self, tmdb_id: int, tipo: str) -> dict:
        tipo = normalizar_tipo(tipo)
        if tipo not in ("movie", "tv"):
            raise ErroValidacao("tipo deve ser movie ou tv")
        entrada = self.registro.grafo.obter(tmdb_id, tipo)
        if not isinstance(entrada, dict) or not entrada:
            raise ErroNaoEncontrado(f"TMDB {tipo}:{tmdb_id} sem vinculo no grafo")
        provedores = entrada.get("provedores")
        if not isinstance(provedores, dict):
            provedores = {}
        nomes = sorted(provedores)
        fichas = []
        for nome in nomes:
            dados = provedores[nome]
            if not isinstance(dados, dict):
                continue
            fichas.append({
                "provedor": nome,
                "titulo": dados.get("titulo") or "",
                "ano": dados.get("ano"),
                "verificado": bool(dados.get("verificado")),
                "confianca": dados.get("confianca"),
                "fonte": dados.get("fonte"),
            })
        divergencias = []
        comparacoes = 0
        soma = 0.0
        for a in range(len(fichas)):
            for b in range(a + 1, len(fichas)):
                fa, fb = fichas[a], fichas[b]
                if not (fa["titulo"] and fb["titulo"]):
                    continue
                nota = similaridade(fa["titulo"], fb["titulo"])
                anos_divergem = _anos_divergem(fa["ano"], fb["ano"])
                comparacoes += 1
                soma += nota
                if nota < 0.8 or anos_divergem:
                    divergencias.append({
                        "entre": [fa["provedor"], fb["provedor"]],
                        "titulos": [fa["titulo"], fb["titulo"]],
                        "anos": [fa["ano"], fb["ano"]],
                        "similaridade": nota,
                        "motivo": "ano divergente" if anos_divergem else "titulo divergente",
                    })
        media = round(soma / comparacoes, 3) if comparacoes else 1.0
        dados_tmdb = None
        if self.registro.tmdb.configurado:
            try:
                dados_tmdb = self.registro.tmdb.detalhes(tmdb_id, tipo)
            except Exception as exc:  # noqa: BLE001
                dados_tmdb = {"erro": f"{type(exc).__name__}: {exc}"}
        if dados_tmdb and not dados_tmdb.get("erro"):
            for ficha in fichas:
                if not (ficha["titulo"] and dados_tmdb.get("titulo")):
                    continue
                nota = similaridade(ficha["titulo"], dados_tmdb.get("titulo"))
                anos_divergem = _anos_divergem(ficha["ano"], dados_tmdb.get("ano"))
                if nota < 0.8 or anos_divergem:
                    divergencias.append({
                        "entre": [ficha["provedor"], "tmdb"],
                        "titulos": [ficha["titulo"], dados_tmdb.get("titulo")],
                        "anos": [ficha["ano"], dados_tmdb.get("ano")],
                        "similaridade": nota,
                        "motivo": "ano divergente" if anos_divergem else "titulo divergente",
                    })
        return {
            "id": entrada.get("id"),
            "tmdb_id": tmdb_id,
            "tipo": tipo,
            "titulo": entrada.get("titulo"),
            "ano": entrada.get("ano"),
            "status": entrada.get("status"),
            "confianca": entrada.get("confianca"),
            "votos": entrada.get("votos"),
            "fontes": fichas,
            "comparacoes": comparacoes,
            "similaridade_media": media,
            "consistente": bool(not divergencias and (len(fichas) >= 2 or any(f["verificado"] for f in fichas))),
            "divergencias": divergencias,
            "tmdb": dados_tmdb,
        }

    # ----------------------------------------------------------- sugestões
    def sugerir(
        self,
        tmdb_id: int | None = None,
        tipo: str | None = None,
        provedores: list[str] | None = None,
        limite: int = 10,
        limite_buscas: int = 8,
    ) -> dict:
        if tipo and normalizar_tipo(tipo) not in ("movie", "tv"):
            raise ErroValidacao("tipo deve ser movie ou tv")
        alvo = normalizar_tipo(tipo) if tipo else None
        try:
            limite = max(1, min(int(limite), 100))
            limite_buscas = max(1, min(int(limite_buscas), 100))
        except (TypeError, ValueError):
            limite, limite_buscas = 10, 8
        if tmdb_id is not None:
            entrada = self.registro.grafo.obter(tmdb_id, alvo or "movie")
            if not isinstance(entrada, dict) or not entrada:
                raise ErroNaoEncontrado(f"TMDB {alvo or 'movie'}:{tmdb_id} sem vinculo no grafo")
            entradas = [entrada]
        else:
            entradas = [
                entrada for entrada in self.registro.grafo.listar(tipo=alvo, limite=500)
                if isinstance(entrada, dict)
                and isinstance(entrada.get("provedores"), dict)
                and len(entrada["provedores"]) < 3
            ][:limite_buscas]
        selecionados = self.registro.selecionar(provedores)
        sugestoes: list[dict] = []
        erros: dict[str, str] = {}
        buscas = 0
        for entrada in entradas:
            if len(sugestoes) >= limite:
                break
            presentes = set(entrada.get("provedores") or {})
            ausentes = [nome for nome in selecionados if nome not in presentes]
            if not ausentes:
                continue
            titulo = entrada.get("titulo") or ""
            if not titulo:
                continue
            for nome in ausentes:
                if len(sugestoes) >= limite:
                    break
                try:
                    buscas += 1
                    candidatos = self.registro.provedor(nome).buscar(titulo, 5)
                except Exception as exc:  # noqa: BLE001
                    erros[nome] = f"{type(exc).__name__}: {exc}"
                    continue
                if not isinstance(candidatos, (list, tuple)):
                    continue
                for candidato in candidatos:
                    if not hasattr(candidato, "titulo") or not hasattr(candidato, "ref"):
                        continue
                    nota = similaridade(titulo, candidato.titulo)
                    try:
                        diferenca = abs(int(entrada["ano"]) - int(candidato.ano))
                    except (KeyError, TypeError, ValueError):
                        diferenca = None
                    if diferenca is not None:
                        if diferenca > 2:
                            continue
                        if diferenca <= 1:
                            nota = min(1.0, nota + 0.05)
                    if nota < 0.88:
                        continue
                    sugestoes.append({
                        "tmdb_id": entrada.get("tmdb_id"),
                        "tipo": entrada.get("tipo"),
                        "titulo": titulo,
                        "ano": entrada.get("ano"),
                        "provedor": nome,
                        "ref": candidato.ref.para_dict(),
                        "candidato": candidato.titulo,
                        "ano_candidato": candidato.ano,
                        "score": round(nota, 3),
                        "precisa_temporada": entrada.get("tipo") == "tv",
                        "comando": (
                            f"python -m kdkl_api vincular {entrada.get('tmdb_id')} "
                            f"--tipo {entrada.get('tipo')} --provedor {nome} "
                            f"--ref {candidato.ref.id}"
                        ),
                    })
                    break
        return {
            "total": len(sugestoes),
            "sugestoes": sugestoes,
            "buscas": buscas,
            "erros": erros,
            "nota": "sugestoes nao alteram o grafo; confira e use o comando vincular",
        }

    # ------------------------------------------------------------ vínculo
    def vincular(
        self,
        tmdb_id: int,
        tipo: str,
        provedor: str,
        ref: dict | Referencia | str,
        temporada: int | None = None,
        confianca: float = 0.99,
        verificado: bool = True,
        fonte: str = "manual",
    ) -> dict:
        self.registro.provedor(provedor)
        try:
            referencia = Referencia.de_dict(ref, provedor=provedor)
        except (TypeError, ValueError) as exc:
            raise ErroValidacao("referencia invalida") from exc
        referencia.provedor = provedor
        entrada = self.registro.grafo.registrar(
            tmdb_id=tmdb_id,
            tipo=tipo,
            provedor=provedor,
            ref=referencia,
            confianca=confianca,
            fonte=fonte,
            verificado=verificado,
            temporada=temporada,
        )
        return entrada