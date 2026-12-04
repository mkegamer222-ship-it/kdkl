"""Grafo de vínculos TMDB <-> IDs nativos dos provedores.

O arquivo ``dados/vinculos.json`` é o ativo central do projeto: cada provedor
contribui com seus vínculos (índice do CarnavalFlicks, mapa do PipocaTube e
mapa do ZappTV), e a fusão consolida por consenso. Quando dois ou mais
catálogos apontam para o mesmo TMDB ID, o vínculo vira "confirmado" e passa a
valer para todos — inclusive para provedores que não tinham o vínculo.
"""

from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path
from typing import Any, Iterable

from ..erros import ErroValidacao
from ..modelos import Referencia, TIPOS, chave_tmdb, normalizar_tipo
from ..util import agora_iso, ano_valido, flutuante, inteiro, normalizar_titulo

SCHEMA = "kdkl/vinculos/v1"
LIMIAR_VOTO = 0.75
LIMIAR_VERIFICADO = 0.90


def _verdadeiro(valor: Any, padrao: bool = False) -> bool:
    if valor is None:
        return padrao
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, int) and valor in (0, 1):
        return bool(valor)
    if isinstance(valor, str):
        texto = valor.strip().lower()
        if texto in {"1", "true", "sim", "yes", "on", "verdadeiro"}:
            return True
        if texto in {"0", "false", "nao", "não", "no", "off", "falso", ""}:
            return False
    return padrao


class Grafo:
    """Índice persistente de vínculos canônicos, seguro para uso concorrente."""

    def __init__(self, caminho: Path):
        self.caminho = Path(caminho)
        self._trava = threading.RLock()
        self._dados: dict | None = None
        self._indice_refs: dict[tuple[str, str], str] = {}

    # ------------------------------------------------------------- estado
    def carregar(self, recarregar: bool = False) -> dict:
        with self._trava:
            if self._dados is not None and not recarregar:
                return self._dados
            dados: dict[str, Any]
            if self.caminho.exists():
                try:
                    dados = json.loads(self.caminho.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    raise ErroValidacao(
                        f"nao foi possivel ler o grafo de vinculos em {self.caminho}: {exc}",
                        detalhe="corrija ou remova o arquivo dados/vinculos.json",
                    ) from exc
                if not isinstance(dados, dict) or not isinstance(dados.get("entradas", {}), dict):
                    raise ErroValidacao(f"formato invalido em {self.caminho}")
            else:
                dados = {"schema": SCHEMA, "atualizadoEm": agora_iso(), "entradas": {}}
            dados.setdefault("schema", SCHEMA)
            dados.setdefault("entradas", {})
            self._dados = dados
            self._reindexar()
            return dados

    def _reindexar(self) -> None:
        indice: dict[tuple[str, str], str] = {}
        for chave, entrada in (self._dados or {}).get("entradas", {}).items():
            if not isinstance(entrada, dict):
                continue
            provedores = entrada.get("provedores")
            if not isinstance(provedores, dict):
                continue
            for nome, dados in provedores.items():
                if not isinstance(dados, dict):
                    continue
                ref = dados.get("ref") or {}
                if isinstance(ref, dict) and ref.get("id"):
                    indice[(str(nome), str(ref["id"]))] = chave
                temporadas = dados.get("temporadas") or {}
                if not isinstance(temporadas, dict):
                    continue
                for temporada in temporadas.values():
                    if not isinstance(temporada, dict):
                        continue
                    ref_temporada = temporada.get("ref") or {}
                    if isinstance(ref_temporada, dict) and ref_temporada.get("id"):
                        indice[(str(nome), str(ref_temporada["id"]))] = chave
        self._indice_refs = indice

    def salvar(self) -> None:
        with self._trava:
            dados = self.carregar()
            dados["atualizadoEm"] = agora_iso()
            self.caminho.parent.mkdir(parents=True, exist_ok=True)
            temporario = self.caminho.with_name(self.caminho.name + ".tmp")
            temporario.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(temporario, self.caminho)

    # ---------------------------------------------------------- escrita
    def registrar(
        self,
        *,
        tmdb_id: Any,
        tipo: Any,
        provedor: str,
        ref: Referencia | dict,
        titulo: str | None = None,
        ano: Any = None,
        poster: str | None = None,
        confianca: Any = 0.8,
        fonte: str = "",
        verificado: bool = False,
        temporada: int | None = None,
        extras: dict | None = None,
        salvar: bool = True,
    ) -> dict:
        """Registra/atualiza o vínculo de um provedor com um TMDB ID."""
        tmdb = inteiro(tmdb_id)
        if not tmdb or tmdb <= 0:
            raise ErroValidacao("tmdb_id deve ser um inteiro positivo")
        tipo_normalizado = normalizar_tipo(tipo)
        if tipo_normalizado not in TIPOS:
            raise ErroValidacao("tipo deve ser movie ou tv")
        try:
            referencia = Referencia.de_dict(ref, provedor=provedor)
        except (TypeError, ValueError) as exc:
            raise ErroValidacao("referencia invalida") from exc
        if not referencia.id:
            raise ErroValidacao("referencia sem id nativo")
        if not provedor:
            raise ErroValidacao("provedor obrigatorio")
        if confianca is None:
            confianca_valor = 0.8
        else:
            confianca_valor = flutuante(confianca)
            if confianca_valor is None:
                raise ErroValidacao("confianca precisa ser um numero entre 0 e 1")
            confianca_valor = max(0.0, min(1.0, confianca_valor))
        if temporada is not None:
            temporada_numero = inteiro(temporada)
            if temporada_numero is None or temporada_numero < 0:
                raise ErroValidacao("temporada precisa ser um inteiro nao negativo")
            temporada = temporada_numero
        registro = {
            "ref": referencia.para_dict(),
            "titulo": (titulo or "").strip(),
            "ano": ano_valido(ano),
            "poster": poster or "",
            "confianca": confianca_valor,
            "fonte": fonte or "manual",
            "verificado": _verdadeiro(verificado),
            "atualizadoEm": agora_iso(),
        }
        if extras:
            registro["extras"] = dict(extras)

        with self._trava:
            dados = self.carregar()
            chave = chave_tmdb(tmdb, tipo_normalizado)
            padrao = {
                "tmdb_id": tmdb,
                "tipo": tipo_normalizado,
                "titulo": "",
                "ano": None,
                "poster": "",
                "status": "pendente",
                "confianca": 0.0,
                "votos": 0,
                "provedores": {},
                "criadoEm": agora_iso(),
            }
            entrada = dados["entradas"].get(chave)
            if not isinstance(entrada, dict):
                entrada = padrao
                dados["entradas"][chave] = entrada
            if not isinstance(entrada.get("provedores"), dict):
                entrada["provedores"] = {}
            atual = entrada["provedores"].get(provedor)
            if not isinstance(atual, dict):
                atual = {"temporadas": {}, "atualizadoEm": agora_iso()}
                entrada["provedores"][provedor] = atual
            if temporada is not None:
                temporadas = atual.get("temporadas")
                if not isinstance(temporadas, dict):
                    temporadas = {}
                    atual["temporadas"] = temporadas
                anterior = temporadas.get(str(temporada))
                if anterior and not self._deve_substituir(anterior, registro):
                    registro = self._fundir(anterior, registro)
                temporadas[str(temporada)] = registro
                for campo in ("titulo", "ano", "poster"):
                    if registro.get(campo):
                        atual[campo] = registro[campo]
                atual["confianca"] = max(
                    flutuante(atual.get("confianca"), 0.0) or 0.0,
                    registro["confianca"],
                )
                atual["verificado"] = bool(atual.get("verificado") or registro["verificado"])
                atual["atualizadoEm"] = agora_iso()
            else:
                if atual and not self._deve_substituir(atual, registro):
                    registro = self._fundir(atual, registro)
                entrada["provedores"][provedor] = registro
            self._consolidar(entrada)
            self._reindexar()
            if salvar:
                self.salvar()
            return entrada

    @staticmethod
    def _deve_substituir(anterior: dict, novo: dict) -> bool:
        if not isinstance(anterior, dict):
            return True
        antigo_peso = (bool(anterior.get("verificado")), flutuante(anterior.get("confianca"), 0.0) or 0.0)
        novo_peso = (bool(novo.get("verificado")), flutuante(novo.get("confianca"), 0.0) or 0.0)
        return novo_peso >= antigo_peso

    @staticmethod
    def _fundir(anterior: dict, novo: dict) -> dict:
        saida = copy.deepcopy(anterior)
        for campo in ("titulo", "ano", "poster"):
            if not saida.get(campo) and novo.get(campo):
                saida[campo] = novo[campo]
        saida["confianca"] = max(flutuante(saida.get("confianca"), 0.0) or 0.0,
                                 flutuante(novo.get("confianca"), 0.0) or 0.0)
        saida["verificado"] = bool(saida.get("verificado") or novo.get("verificado"))
        novo_ref = novo.get("ref") if isinstance(novo.get("ref"), dict) else {}
        if novo_ref.get("extras"):
            saida_ref = saida.get("ref") if isinstance(saida.get("ref"), dict) else {}
            extras = dict(saida_ref.get("extras") or {})
            extras.update(novo_ref["extras"])
            saida["ref"] = saida_ref
            saida_ref["extras"] = extras
        saida["atualizadoEm"] = agora_iso()
        return saida

    def _consolidar(self, entrada: dict) -> None:
        provedores = entrada.get("provedores")
        if not isinstance(provedores, dict):
            provedores = {}
            entrada["provedores"] = provedores
        participantes: list[dict] = []
        verificados = 0
        for dados in provedores.values():
            if not isinstance(dados, dict):
                continue
            confianca = flutuante(dados.get("confianca"), 0.0) or 0.0
            if dados.get("verificado") and confianca >= LIMIAR_VERIFICADO:
                participantes.append(dados)
                verificados += 1
            elif confianca >= LIMIAR_VOTO:
                participantes.append(dados)
        entrada["votos"] = len(participantes)
        if participantes:
            maior = max(flutuante(d.get("confianca"), 0.0) or 0.0 for d in participantes)
            entrada["status"] = "confirmado" if (len(participantes) >= 2 or verificados >= 1) else "provavel"
            entrada["confianca"] = round(min(0.999, maior + 0.02 * (len(participantes) - 1)), 3)
        else:
            entrada["status"] = "pendente"
            entrada["confianca"] = round(max(
                [flutuante(d.get("confianca"), 0.0) or 0.0 for d in provedores.values()] or [0.0]
            ), 3)
        candidatos = sorted(
            (d for d in provedores.values() if isinstance(d, dict)),
            key=lambda d: (bool(d.get("verificado")), flutuante(d.get("confianca"), 0.0) or 0.0),
            reverse=True,
        )
        for dados in candidatos:
            if dados.get("titulo"):
                entrada["titulo"] = dados["titulo"]
                break
        for dados in candidatos:
            if dados.get("ano"):
                entrada["ano"] = dados["ano"]
                break
        for dados in candidatos:
            if dados.get("poster"):
                entrada["poster"] = dados["poster"]
                break

    # ---------------------------------------------------------- leitura
    @staticmethod
    def _entrada_utilizavel(entrada: Any) -> bool:
        return (
            isinstance(entrada, dict)
            and isinstance(entrada.get("tmdb_id"), int)
            and not isinstance(entrada.get("tmdb_id"), bool)
            and entrada["tmdb_id"] > 0
            and entrada.get("tipo") in TIPOS
        )

    def obter(self, tmdb_id: Any, tipo: Any) -> dict | None:
        tmdb = inteiro(tmdb_id)
        tipo_normalizado = normalizar_tipo(tipo)
        if not tmdb or not tipo_normalizado:
            return None
        with self._trava:
            return self.carregar()["entradas"].get(chave_tmdb(tmdb, tipo_normalizado))

    def obter_por_chave(self, chave: str) -> dict | None:
        with self._trava:
            return self.carregar()["entradas"].get(chave)

    def por_ref(self, provedor: str, id_nativo: Any) -> dict | None:
        if not provedor or id_nativo in (None, ""):
            return None
        with self._trava:
            dados = self.carregar()
            chave = self._indice_refs.get((provedor, str(id_nativo)))
            return dados["entradas"].get(chave) if chave else None

    def refs(self, tmdb_id: Any, tipo: Any, temporada: int | None = None) -> dict[str, Referencia]:
        entrada = self.obter(tmdb_id, tipo)
        if not entrada:
            return {}
        saida: dict[str, Referencia] = {}
        provedores = entrada.get("provedores")
        if not isinstance(provedores, dict):
            return {}
        for nome, dados in provedores.items():
            if not isinstance(dados, dict):
                continue
            try:
                ref = self._ref_do_provedor(dados, temporada)
            except (TypeError, ValueError):
                continue
            if ref is not None:
                if temporada is not None:
                    ref = ref.com(temporada=temporada)
                saida[nome] = ref
        return saida

    @staticmethod
    def _ref_do_provedor(dados: dict, temporada: int | None) -> Referencia | None:
        if not isinstance(dados, dict):
            return None
        temporadas = dados.get("temporadas")
        if not isinstance(temporadas, dict):
            temporadas = {}
        if temporada is not None:
            alvo = temporadas.get(str(temporada))
            if alvo and alvo.get("ref"):
                return Referencia.de_dict(alvo["ref"])
            if dados.get("ref"):
                return Referencia.de_dict(dados["ref"])
            return None
        if dados.get("ref"):
            return Referencia.de_dict(dados["ref"])
        if temporadas:
            chave = sorted(temporadas, key=lambda x: inteiro(x, 0) or 0)[0]
            primeira = temporadas[chave]
            if primeira.get("ref"):
                return Referencia.de_dict(primeira["ref"]).com(temporada=inteiro(chave))
        return None

    def listar(self, consulta: str | None = None, tipo: str | None = None, limite: int = 100) -> list[dict]:
        alvo = normalizar_titulo(consulta)
        tipo_normalizado = normalizar_tipo(tipo) if tipo else None
        with self._trava:
            entradas = list(self.carregar()["entradas"].values())
        itens = []
        for entrada in entradas:
            if not self._entrada_utilizavel(entrada):
                continue
            if tipo_normalizado and entrada.get("tipo") != tipo_normalizado:
                continue
            if alvo and alvo not in normalizar_titulo(entrada.get("titulo")):
                continue
            itens.append(entrada)
        itens.sort(key=lambda e: ((e.get("titulo") or "").lower(), ano_valido(e.get("ano")) or 0))
        try:
            limite_numero = max(0, min(int(limite), 5000))
        except (TypeError, ValueError):
            limite_numero = 100
        return itens[:limite_numero]

    def estatisticas(self) -> dict:
        with self._trava:
            entradas = [
                entrada for entrada in self.carregar()["entradas"].values()
                if self._entrada_utilizavel(entrada)
            ]
        por_provedor: dict[str, int] = {}
        por_tipo: dict[str, int] = {}
        por_status: dict[str, int] = {}
        for entrada in entradas:
            if not self._entrada_utilizavel(entrada):
                continue
            por_tipo[entrada.get("tipo", "?")] = por_tipo.get(entrada.get("tipo", "?"), 0) + 1
            por_status[entrada.get("status", "?")] = por_status.get(entrada.get("status", "?"), 0) + 1
            provedores = entrada.get("provedores")
            if isinstance(provedores, dict):
                for nome in provedores:
                    por_provedor[nome] = por_provedor.get(nome, 0) + 1
        return {
            "total": len(entradas),
            "por_provedor": por_provedor,
            "por_tipo": por_tipo,
            "por_status": por_status,
            "conflitos": len(self.conflitos()),
            "atualizadoEm": self.carregar().get("atualizadoEm"),
        }

    def conflitos(self) -> list[dict]:
        """Títulos iguais (tipo/ano) apontando para TMDB IDs diferentes."""
        with self._trava:
            entradas = list(self.carregar()["entradas"].values())
        grupos: dict[tuple[str, str, int | None], list[dict]] = {}
        for entrada in entradas:
            if not self._entrada_utilizavel(entrada):
                continue
            titulo = normalizar_titulo(entrada.get("titulo"))
            if not titulo:
                continue
            chave = (entrada.get("tipo", "?"), titulo, entrada.get("ano"))
            grupos.setdefault(chave, []).append(entrada)
        saida = []
        for (tipo, titulo, ano), itens in grupos.items():
            ids = {inteiro(item.get("tmdb_id")) for item in itens if isinstance(item, dict)}
            ids.discard(None)
            if len(ids) > 1:
                saida.append({
                    "tipo": tipo,
                    "titulo": itens[0].get("titulo"),
                    "ano": ano,
                    "tmdb_ids": sorted(ids),
                    "entradas": [chave_tmdb(item.get("tmdb_id"), item.get("tipo", "movie")) for item in itens],
                })
        return saida

    # -------------------------------------------------------- integração
    def sincronizar(self, provedores: dict[str, Any], incluir_exemplos: bool = True) -> dict:
        """Importa os vínculos nativos de cada provedor e consolida o grafo."""
        relatorio: dict[str, Any] = {"provedores": {}, "erros": {}, "registrados": 0}
        for nome, provedor in provedores.items():
            try:
                vinculos = provedor.exportar_vinculos(incluir_exemplos=incluir_exemplos) or []
            except Exception as exc:  # noqa: BLE001
                relatorio["erros"][nome] = f"{type(exc).__name__}: {exc}"
                relatorio["provedores"][nome] = 0
                continue
            total = 0
            for vinculo in vinculos:
                try:
                    self.registrar(
                        tmdb_id=vinculo.get("tmdb_id"),
                        tipo=vinculo.get("tipo"),
                        provedor=nome,
                        ref=vinculo.get("ref") or {},
                        titulo=vinculo.get("titulo"),
                        ano=vinculo.get("ano"),
                        poster=vinculo.get("poster"),
                        confianca=vinculo.get("confianca", 0.8),
                        fonte=vinculo.get("fonte", ""),
                        verificado=_verdadeiro(vinculo.get("verificado")),
                        temporada=vinculo.get("temporada"),
                        salvar=False,
                    )
                    total += 1
                except Exception as exc:  # noqa: BLE001
                    relatorio["erros"].setdefault(nome, f"{type(exc).__name__}: {exc}")
            relatorio["provedores"][nome] = total
            relatorio["registrados"] += total
        self.salvar()
        relatorio["estatisticas"] = self.estatisticas()
        relatorio["conflitos"] = self.conflitos()
        return relatorio

    def importar(self, dados: dict | Iterable[dict]) -> int:
        """Importa entradas exportadas por outro grafo (merge por provedor)."""
        entradas = dados.get("entradas", {}) if isinstance(dados, dict) else {}
        if isinstance(entradas, dict):
            itens = list(entradas.values())
        else:
            itens = list(entradas)
        total = 0
        for entrada in itens:
            if not isinstance(entrada, dict):
                continue
            provedores = entrada.get("provedores")
            if not isinstance(provedores, dict):
                continue
            for nome, dados_provedor in provedores.items():
                if not isinstance(dados_provedor, dict):
                    continue
                temporadas = dados_provedor.get("temporadas") or {}
                if not isinstance(temporadas, dict):
                    temporadas = {}
                for sufixo, registro in [("ref", dados_provedor)] + [
                    (f"temporada:{t}", r) for t, r in temporadas.items()
                ]:
                    if not isinstance(registro, dict):
                        continue
                    ref = registro.get("ref") if sufixo != "ref" else dados_provedor.get("ref")
                    if not ref:
                        continue
                    original = registro if sufixo != "ref" else dados_provedor
                    self.registrar(
                        tmdb_id=entrada.get("tmdb_id"),
                        tipo=entrada.get("tipo"),
                        provedor=nome,
                        ref=ref,
                        titulo=original.get("titulo"),
                        ano=original.get("ano"),
                        poster=original.get("poster"),
                        confianca=original.get("confianca", 0.8),
                        fonte=original.get("fonte", "importado"),
                        verificado=_verdadeiro(original.get("verificado")),
                        temporada=inteiro(sufixo.split(":")[1]) if sufixo.startswith("temporada:") else None,
                        salvar=False,
                    )
                    total += 1
        self.salvar()
        return total