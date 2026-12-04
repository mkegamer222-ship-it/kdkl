"""Fusão de metadados: um título canônico com as fichas dos provedores."""

from __future__ import annotations

import time
from typing import Any

from ..erros import ErroNaoEncontrado, ErroTMDB, ErroValidacao
from ..modelos import Referencia, Titulo, chave_tmdb, normalizar_tipo
from ..util import executar_paralelo, normalizar_titulo, similaridade


class FusaoTitulos:
    def __init__(self, registro):
        self.registro = registro

    # ------------------------------------------------------------- público
    def detalhar(
        self,
        tmdb_id: int,
        tipo: str,
        temporada: int | None = None,
        provedores: list[str] | None = None,
        incluir_episodios: bool = True,
        incluir_tmdb: bool = True,
    ) -> dict:
        inicio = time.perf_counter()
        tipo = normalizar_tipo(tipo)
        if tipo not in ("movie", "tv"):
            raise ErroValidacao("tipo deve ser movie ou tv")
        if not isinstance(tmdb_id, int) or isinstance(tmdb_id, bool) or tmdb_id <= 0:
            raise ErroValidacao("tmdb_id invalido")
        if tipo == "movie":
            temporada = None
        grafo = self.registro.grafo
        entrada = grafo.obter(tmdb_id, tipo)
        if not isinstance(entrada, dict):
            entrada = None
        refs = grafo.refs(tmdb_id, tipo, temporada)
        selecionados = self.registro.selecionar(provedores)
        alvos = {nome: refs[nome] for nome in selecionados if nome in refs}
        diretos: list[str] = []
        for nome in selecionados:
            if nome in alvos:
                continue
            provedor = self.registro.provedor(nome)
            if not getattr(provedor, "resolver_tmdb_direto", False):
                continue
            try:
                alvos[nome] = provedor.resolver_tmdb(
                    tmdb_id, tipo, temporada=temporada
                )
                diretos.append(nome)
            except Exception:  # noqa: BLE001 - provedor sem resolucao direta
                continue
        faltando = [nome for nome in selecionados if nome not in alvos]

        if not entrada and not alvos and not (incluir_tmdb and self.registro.tmdb.configurado):
            raise ErroNaoEncontrado(
                f"TMDB {tipo}:{tmdb_id} ainda nao tem vinculo com nenhum provedor",
                detalhe="rode: python -m kdkl_api sincronizar",
            )

        tarefas: dict[str, Any] = {}
        for nome, ref in alvos.items():
            tarefas[nome] = (lambda nome=nome, ref=ref: self.registro.provedor(nome).detalhar(ref))
        if incluir_tmdb and self.registro.tmdb.configurado:
            tarefas["__tmdb__"] = lambda: self.registro.tmdb.detalhes(tmdb_id, tipo)
        resultados, erros = executar_paralelo(
            tarefas,
            timeout=self.registro.config.timeout_rede + 10,
            paralelo=self.registro.config.paralelo,
        )
        dados_tmdb = resultados.pop("__tmdb__", None)
        erro_tmdb = erros.pop("__tmdb__", None)

        titulos = {nome: valor for nome, valor in resultados.items()}
        fichas: dict[str, dict] = {}
        for nome, titulo in titulos.items():
            if not isinstance(titulo, Titulo):
                fichas[nome] = {"status": "erro", "erro": "resposta invalida do provedor"}
                continue
            fichas[nome] = {
                "status": "ok",
                "titulo": titulo.titulo,
                "titulo_original": titulo.titulo_original,
                "ano": titulo.ano,
                "nota": titulo.nota,
                "poster": titulo.poster,
                "temporadas": titulo.temporadas,
                "temporada": titulo.temporada,
                "episodios": len(titulo.episodios),
                "ref": titulo.ref.para_dict(),
                "extras": titulo.extras,
            }
        titulos = {
            nome: titulo for nome, titulo in titulos.items()
            if isinstance(titulo, Titulo)
        }
        for nome, mensagem in erros.items():
            fichas[nome] = {"status": "erro", "erro": mensagem}

        avisos: list[str] = []
        if diretos:
            avisos.append("consulta direta por TMDB em: " + ", ".join(sorted(diretos)))
        if erro_tmdb:
            avisos.append(f"TMDB falhou: {erro_tmdb}")
        temporada_tmdb = None
        if dados_tmdb and tipo == "tv" and temporada and incluir_episodios:
            try:
                temporada_tmdb = self.registro.tmdb.temporada(tmdb_id, temporada)
            except ErroTMDB as exc:
                avisos.append(f"temporada TMDB indisponivel: {exc}")
            except Exception as exc:  # noqa: BLE001
                avisos.append(f"temporada TMDB falhou: {type(exc).__name__}: {exc}")

        base = self._base(tmdb_id, tipo, entrada, dados_tmdb, titulos)
        base["temporada"] = temporada
        episodios = (
            self._episodios(titulos, temporada_tmdb, temporada)
            if incluir_episodios and tipo == "tv" else []
        )
        if temporada is not None:
            episodios = [ep for ep in episodios if ep.get("temporada") in (None, temporada)]
        titulos_divergentes = self._divergencias(titulos)
        if titulos_divergentes:
            avisos.append("titulos divergentes entre provedores: " + "; ".join(titulos_divergentes))

        refs_saida = {nome: ref.para_dict() for nome, ref in refs.items()}
        refs_saida.update({nome: alvos[nome].para_dict() for nome in diretos})
        base.update({
            "episodios": episodios,
            "provedores": fichas,
            "refs": refs_saida,
            "disponivel_em": sorted(alvos),
            "faltando": faltando,
            "diretos": sorted(diretos),
            "erros": erros,
            "avisos": avisos,
            "tmdb": self._resumo_tmdb(dados_tmdb),
            "duracao_ms": round((time.perf_counter() - inicio) * 1000, 1),
        })
        return base

    def detalhar_por_ref(
        self,
        provedor: str,
        id_nativo: str,
        temporada: int | None = None,
        episodio: int | None = None,
    ) -> dict:
        entrada = self.registro.grafo.por_ref(provedor, id_nativo)
        if (
            isinstance(entrada, dict)
            and isinstance(entrada.get("tmdb_id"), int)
            and not isinstance(entrada.get("tmdb_id"), bool)
            and entrada["tmdb_id"] > 0
            and entrada.get("tipo") in ("movie", "tv")
        ):
            dados = self.detalhar(
                entrada["tmdb_id"], entrada["tipo"], temporada=temporada,
            )
            dados["consultado_por"] = {"provedor": provedor, "id": str(id_nativo)}
            return dados
        adapter = self.registro.provedor(provedor)
        tipo = "tv" if temporada is not None else "movie"
        titulo = adapter.detalhar(
            Referencia(provedor, str(id_nativo), tipo=tipo, temporada=temporada, episodio=episodio)
        )
        return {
            "id": f"local:{provedor}:{id_nativo}",
            "tmdb_id": None,
            "tipo": titulo.tipo,
            "titulo": titulo.titulo,
            "ano": titulo.ano,
            "poster": titulo.poster,
            "sinopse": titulo.sinopse,
            "nota": titulo.nota,
            "generos": titulo.generos,
            "temporadas": titulo.temporadas,
            "episodios": [ep.para_dict() for ep in titulo.episodios] if titulo.tipo == "tv" else [],
            "provedores": {provedor: {"status": "ok", "ref": titulo.ref.para_dict()}},
            "refs": {provedor: titulo.ref.para_dict()},
            "vinculo": None,
            "avisos": ["sem vinculo TMDB: dados de um unico provedor"],
            "consultado_por": {"provedor": provedor, "id": str(id_nativo)},
        }

    # ------------------------------------------------------------- montagem
    @staticmethod
    def _base(tmdb_id: int, tipo: str, entrada: dict | None, dados_tmdb: dict | None, titulos: dict) -> dict:
        def primeiro(campo: str, padrao=None):
            if dados_tmdb and dados_tmdb.get(campo) not in (None, "", [], {}):
                return dados_tmdb[campo]
            if entrada and entrada.get(campo) not in (None, "", [], {}):
                return entrada[campo]
            for titulo in titulos.values():
                valor = getattr(titulo, campo, None)
                if valor not in (None, "", [], {}):
                    return valor
            return padrao

        generos: list[str] = []
        for origem in ([dados_tmdb] if dados_tmdb else []) + list(titulos.values()):
            for genero in (origem.get("generos") if isinstance(origem, dict) else getattr(origem, "generos", None)) or []:
                if genero not in generos:
                    generos.append(genero)

        elenco: list[str] = []
        for origem in ([dados_tmdb] if dados_tmdb else []) + list(titulos.values()):
            for pessoa in (origem.get("elenco") if isinstance(origem, dict) else getattr(origem, "elenco", None)) or []:
                if pessoa not in elenco:
                    elenco.append(pessoa)

        temporadas: set[int] = set()
        if entrada:
            temporadas.update(t for t in (entrada.get("temporadas") or []) if isinstance(t, int))
        for titulo in titulos.values():
            temporadas.update(t for t in titulo.temporadas if isinstance(t, int))
        if dados_tmdb:
            temporadas.update(t for t in dados_tmdb.get("temporadas") or [] if isinstance(t, int))

        titulo_final = primeiro("titulo", "")
        sinopses = [t.sinopse for t in titulos.values() if t.sinopse]
        if dados_tmdb and dados_tmdb.get("sinopse"):
            sinopse = dados_tmdb["sinopse"]
        elif entrada and entrada.get("sinopse"):
            sinopse = entrada["sinopse"]
        else:
            sinopse = max(sinopses, key=len) if sinopses else ""
        notas = [t.nota for t in titulos.values() if t.nota is not None]
        nota = (dados_tmdb or {}).get("nota")
        if nota is None:
            nota = max(notas) if notas else (entrada or {}).get("nota")
        duracao = (dados_tmdb or {}).get("duracao_min")
        if duracao is None:
            duracao = next((t.duracao_min for t in titulos.values() if t.duracao_min), None)

        chave = chave_tmdb(tmdb_id, tipo)
        return {
            "id": chave,
            "tmdb_id": tmdb_id,
            "tipo": tipo,
            "titulo": titulo_final,
            "titulo_original": (dados_tmdb or {}).get("titulo_original") or primeiro("titulo_original", ""),
            "ano": (dados_tmdb or {}).get("ano") or primeiro("ano"),
            "poster": (dados_tmdb or {}).get("poster") or primeiro("poster", ""),
            "fundo": (dados_tmdb or {}).get("fundo") or next((t.fundo for t in titulos.values() if t.fundo), ""),
            "sinopse": sinopse,
            "nota": nota,
            "generos": generos,
            "duracao_min": duracao,
            "temporadas": sorted(temporadas),
            "temporada": None,
            "elenco": elenco[:15],
            "vinculo": (
                {
                    "status": entrada.get("status"),
                    "confianca": entrada.get("confianca"),
                    "votos": entrada.get("votos"),
                    "provedores": sorted((entrada.get("provedores") or {})),
                }
                if entrada else None
            ),
        }

    def _episodios(self, titulos: dict, temporada_tmdb: dict | None, temporada: int | None) -> list[dict]:
        mapa: dict[tuple[int, int], dict] = {}
        for nome, titulo in titulos.items():
            for ep in titulo.episodios:
                chave = (ep.temporada or temporada or 0, ep.numero)
                atual = mapa.setdefault(chave, {
                    "numero": ep.numero,
                    "temporada": chave[0] or None,
                    "titulo": "",
                    "duracao_seg": None,
                    "poster": "",
                    "sinopse": "",
                    "fontes": [],
                    "refs": {},
                })
                if nome not in atual["fontes"]:
                    atual["fontes"].append(nome)
                if ep.ref:
                    atual["refs"][nome] = ep.ref.para_dict()
                atual["titulo"] = self._melhor_titulo(atual["titulo"], ep.titulo, ep.numero)
                if ep.duracao_seg and (not atual["duracao_seg"] or ep.duracao_seg > atual["duracao_seg"]):
                    atual["duracao_seg"] = ep.duracao_seg
                if not atual["poster"] and ep.poster:
                    atual["poster"] = ep.poster

        if temporada_tmdb:
            for ep in temporada_tmdb.get("episodios") or []:
                numero = ep.get("numero")
                if not isinstance(numero, int):
                    continue
                chave = (ep.get("temporada") or temporada or 0, numero)
                atual = mapa.setdefault(chave, {
                    "numero": numero,
                    "temporada": chave[0] or None,
                    "titulo": "",
                    "duracao_seg": None,
                    "poster": "",
                    "sinopse": "",
                    "fontes": [],
                    "refs": {},
                })
                if "tmdb" not in atual["fontes"]:
                    atual["fontes"].append("tmdb")
                atual["titulo"] = self._melhor_titulo(atual["titulo"], ep.get("titulo"), numero)
                if not atual["sinopse"]:
                    atual["sinopse"] = ep.get("sinopse") or ""
                if not atual["poster"]:
                    atual["poster"] = ep.get("imagem") or ""
                if ep.get("duracao_min") and not atual["duracao_seg"]:
                    atual["duracao_seg"] = int(ep["duracao_min"]) * 60

        itens = sorted(mapa.values(), key=lambda ep: (ep["temporada"] or 0, ep["numero"]))
        return itens

    @staticmethod
    def _generico(titulo: str | None, numero: int) -> bool:
        base = normalizar_titulo(titulo)
        if not base:
            return True
        return base in {
            f"episodio {numero}", f"episode {numero}", str(numero),
            f"ep {numero}", f"episodio {numero} ",
        }

    @classmethod
    def _melhor_titulo(cls, atual: str, candidato: str | None, numero: int) -> str:
        candidato = (candidato or "").strip()
        if not candidato:
            return atual
        if not atual:
            return candidato
        if cls._generico(atual, numero) and not cls._generico(candidato, numero):
            return candidato
        if cls._generico(candidato, numero):
            return atual
        return candidato if len(candidato) > len(atual) else atual

    @staticmethod
    def _divergencias(titulos: dict) -> list[str]:
        nomes = list(titulos)
        saida = []
        for a in range(len(nomes)):
            for b in range(a + 1, len(nomes)):
                ta, tb = titulos[nomes[a]], titulos[nomes[b]]
                if ta.titulo and tb.titulo and similaridade(ta.titulo, tb.titulo) < 0.8:
                    saida.append(f"{nomes[a]}=\"{ta.titulo}\" x {nomes[b]}=\"{tb.titulo}\"")
        return saida

    @staticmethod
    def _resumo_tmdb(dados: dict | None) -> dict | None:
        if not dados:
            return None
        return {chave: valor for chave, valor in dados.items() if chave != "original"}