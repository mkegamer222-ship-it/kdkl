"""Adaptador do FenixFlix 1.3.1 (addon Stremio, catálogo + resolvedor)."""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

from .. import compat
from ..erros import ErroNaoEncontrado, ErroProvedor
from ..modelos import Episodio, Faixa, ItemBusca, Referencia, Reproducao, Titulo, normalizar_tipo
from ..util import (
    agora_iso,
    ano_valido,
    detectar_audio,
    detectar_qualidade,
    flutuante,
    inteiro,
    limpar_html,
    normalizar_audio,
    normalizar_audios,
    normalizar_texto,
    similaridade,
)
from .base import Provedor

SCHEMA_CATALOGO = "kdkl/fenixflix-catalogo/v1"


class ProvedorFenix(Provedor):
    """Integra o FenixFlix sem esconder as regras dele (rate limit e cache)."""

    nome = "fenixflix"
    rotulo = "FenixFlix 1.3.1"
    dependencias = ()
    resolver_tmdb_direto = True

    CATALOGOS = {
        "populares_movie": ("movie", "populares_fenix", "Filmes Populares"),
        "populares_series": ("series", "populares_fenix", "Séries Populares"),
        "recentes_movie": ("movie", "recentes_servidor", "Filmes Recentes"),
        "recentes_series": ("series", "recentes_servidor", "Séries Recentes"),
    }

    def __init__(self, config, grafo):
        super().__init__(config, grafo)
        self._mod = None
        self._cliente = None
        self._catalogo: list[dict] | None = None
        self._catalogo_ts = 0.0
        self._trava_catalogo = threading.RLock()

    # ------------------------------------------------------------ cliente
    def _modulo(self):
        if self._mod is None:
            self._mod = compat.importar("fenixflix")
        return self._mod

    def _api(self):
        if self._cliente is None:
            modulo = self._modulo()
            self._cliente = modulo.FenixClient(
                min_delay=max(1.8, float(self.config.fenix_delay)),
                retries=1,
                timeout=self.config.timeout_rede,
            )
        return self._cliente

    def _chamar(self, funcao):
        with self._trava:
            return funcao()

    @staticmethod
    def _corpo(resposta: dict) -> Any:
        return (resposta or {}).get("body") or {}

    def _validar_resposta(self, resposta: dict, acao: str) -> dict:
        try:
            status = int((resposta if isinstance(resposta, dict) else {}).get("status") or 0)
        except (TypeError, ValueError):
            status = 0
        if status == 200:
            corpo = self._corpo(resposta)
            if not isinstance(corpo, dict):
                raise ErroProvedor(self.nome, f"{acao}: resposta veio em formato inesperado")
            return corpo
        if status == 403:
            raise ErroProvedor(
                self.nome,
                f"{acao}: rate limit temporario do FenixFlix (HTTP 403)",
                detalhe="o provedor pede pelo menos 2 segundos entre requisicoes",
            )
        if status == 404:
            raise ErroNaoEncontrado(f"FenixFlix nao encontrou o titulo ({acao})")
        raise ErroProvedor(self.nome, f"{acao}: FenixFlix respondeu HTTP {status}")

    def _sondar_saude(self) -> dict:
        status, _, corpo = self._chamar(lambda: self._api()._get("/health"))
        if status != 200:
            raise ErroProvedor(self.nome, f"health respondeu HTTP {status}")
        try:
            dados = json.loads(corpo.decode("utf-8", "replace"))
        except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
            dados = {}
        if not isinstance(dados, dict):
            dados = {}
        return {"http": status, "ok": bool(dados.get("ok", True))}

    # ------------------------------------------------------------- catálogo
    def _ler_cache_catalogo(self) -> tuple[list[dict], float]:
        arquivo = Path(self.config.caminho("cache", "fenixflix_catalogo.json"))
        if not arquivo.exists():
            return [], 0.0
        try:
            dados = json.loads(arquivo.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return [], 0.0
        itens = dados.get("itens") if isinstance(dados, dict) else None
        if not isinstance(itens, list):
            return [], 0.0
        gravado = flutuante(dados.get("gravadoEm"), 0.0) or 0.0
        if gravado < 0 or gravado > time.time() + 300:
            gravado = 0.0
        return [dict(item) for item in itens if isinstance(item, dict)], gravado

    def _gravar_cache_catalogo(self, itens: list[dict]) -> None:
        arquivo = Path(self.config.caminho("cache", "fenixflix_catalogo.json"))
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        temporario = arquivo.with_name(arquivo.name + ".tmp")
        temporario.write_text(
            json.dumps(
                {"schema": SCHEMA_CATALOGO, "gravadoEm": time.time(), "itens": itens},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        os.replace(temporario, arquivo)

    def _carregar_catalogo(self, forcar: bool = False) -> list[dict]:
        with self._trava_catalogo:
            if self._catalogo is not None and not forcar:
                if time.time() - self._catalogo_ts <= self.config.fenix_cache_ttl:
                    return self._catalogo
            antigo, gravado = self._ler_cache_catalogo()
            if not forcar and antigo and time.time() - gravado <= self.config.fenix_cache_ttl:
                self._catalogo = antigo
                self._catalogo_ts = gravado
                return antigo

            itens: list[dict] = []
            vistos: set[tuple[str, str]] = set()
            erros: list[str] = []
            for chave_catalogo, (tipo_stremio, catalogo_id, rotulo) in self.CATALOGOS.items():
                try:
                    resposta = self._chamar(
                        lambda tipo_stremio=tipo_stremio, catalogo_id=catalogo_id: self._api().catalog(
                            tipo_stremio, catalogo_id, bust=True
                        )
                    )
                    dados = self._validar_resposta(resposta, f"catalogo {chave_catalogo}")
                except Exception as exc:  # noqa: BLE001
                    erros.append(self.texto_erro(exc))
                    continue
                for meta in (dados.get("metas") or []):
                    if not isinstance(meta, dict):
                        continue
                    native_id = str(meta.get("id") or "").strip()
                    tipo = normalizar_tipo(meta.get("type") or tipo_stremio) or "movie"
                    if not native_id or (tipo, native_id) in vistos:
                        continue
                    vistos.add((tipo, native_id))
                    itens.append({
                        "id": native_id,
                        "tipo": tipo,
                        "titulo": limpar_html(meta.get("name") or ""),
                        "poster": meta.get("poster") or "",
                        "catalogo": rotulo,
                        "ano": ano_valido(meta.get("releaseInfo")),
                    })
            if itens:
                self._gravar_cache_catalogo(itens)
                self._catalogo = itens
                self._catalogo_ts = time.time()
                return itens
            if antigo:
                self._catalogo = antigo
                self._catalogo_ts = gravado
                return antigo
            if erros:
                raise ErroProvedor(self.nome, "catalogo: " + " | ".join(erros[:2]))
            return []

    # --------------------------------------------------------------- busca
    def buscar(self, consulta: str, limite: int = 10) -> list[ItemBusca]:
        alvo = normalizar_texto(consulta)
        if not alvo:
            return []
        itens: list[tuple[float, dict]] = []
        for meta in self._carregar_catalogo():
            titulo = normalizar_texto(meta.get("titulo"))
            if not titulo:
                continue
            if alvo in titulo:
                nota = 1.0 if titulo == alvo else 0.92
            else:
                nota = similaridade(consulta, meta.get("titulo"))
                if nota < 0.66:
                    continue
            itens.append((nota, meta))
        itens.sort(key=lambda par: (-par[0], par[1].get("titulo") or ""))
        saida: list[ItemBusca] = []
        for _, meta in itens[: max(0, int(limite))]:
            tipo = normalizar_tipo(meta.get("tipo")) or "movie"
            saida.append(ItemBusca(
                provedor=self.nome,
                ref=Referencia(
                    self.nome,
                    str(meta["id"]),
                    tipo=tipo,
                    extras={"catalogo": meta.get("catalogo") or ""},
                ),
                titulo=meta.get("titulo") or "",
                ano=meta.get("ano"),
                tipo=tipo,
                poster=meta.get("poster") or "",
                extras={"catalogo": meta.get("catalogo") or ""},
            ))
        return saida

    # ------------------------------------------------------------- detalhes
    @staticmethod
    def _ano_de_release(valor: Any) -> int | None:
        achado = re.search(r"(19|20)\d{2}", str(valor or ""))
        return ano_valido(int(achado.group(0))) if achado else None

    @staticmethod
    def _generos(meta: dict) -> list[str]:
        bruto = meta.get("genres") or meta.get("genre") or []
        if isinstance(bruto, str):
            bruto = [parte.strip() for parte in re.split(r"[,/]", bruto) if parte.strip()]
        if not isinstance(bruto, (list, tuple, set)):
            return []
        return [str(item) for item in bruto if str(item).strip()]

    @staticmethod
    def _elenco(meta: dict) -> list[str]:
        bruto = meta.get("cast") or []
        if isinstance(bruto, str):
            bruto = [parte.strip() for parte in bruto.split(",") if parte.strip()]
        if not isinstance(bruto, (list, tuple, set)):
            return []
        return [str(item) for item in bruto if str(item).strip()]

    def detalhar(self, ref: Referencia) -> Titulo:
        tipo_stremio = "series" if ref.tipo == "tv" else "movie"
        try:
            resposta = self._chamar(lambda: self._api().meta(tipo_stremio, ref.id))
            dados = self._validar_resposta(resposta, "meta")
        except ErroNaoEncontrado:
            raise
        except Exception as exc:  # noqa: BLE001
            raise self.erro(exc, acao="meta") from exc
        meta = dados.get("meta") or {}
        if not isinstance(meta, dict) or not meta:
            raise ErroNaoEncontrado(f"FenixFlix nao devolveu metadados para {ref.id}")

        tipo = normalizar_tipo(meta.get("type")) or normalizar_tipo(ref.tipo) or "movie"
        nativo = str(meta.get("id") or ref.id)
        videos = meta.get("videos") or []
        temporadas: list[int] = []
        for video in videos:
            if not isinstance(video, dict):
                continue
            temporada = inteiro(video.get("season"))
            if temporada and temporada > 0 and temporada not in temporadas:
                temporadas.append(temporada)
        temporadas.sort()
        temporada = ref.temporada if tipo == "tv" else None
        if tipo == "tv" and temporada is None:
            temporada = temporadas[0] if temporadas else 1
        episodios: list[Episodio] = []
        if tipo == "tv":
            for video in videos:
                if not isinstance(video, dict):
                    continue
                season = inteiro(video.get("season"))
                numero = inteiro(video.get("episode")) or inteiro(video.get("number"))
                if season != temporada or not numero:
                    continue
                video_id = str(video.get("id") or f"{nativo}:{season}:{numero}")
                episodios.append(Episodio(
                    numero=numero,
                    titulo=limpar_html(video.get("name") or video.get("title") or ""),
                    temporada=season,
                    poster=video.get("thumbnail") or "",
                    ref=Referencia(
                        self.nome,
                        video_id,
                        tipo="tv",
                        temporada=season,
                        episodio=numero,
                        extras={"video_id": video_id},
                    ),
                    extras={"video_id": video_id},
                ))
        titulo = limpar_html(meta.get("name") or meta.get("title") or ref.id)
        if not titulo:
            raise ErroNaoEncontrado(f"FenixFlix nao devolveu titulo para {ref.id}")
        duracao = None
        bruto_duracao = meta.get("runtime") or meta.get("duration")
        if bruto_duracao:
            achado = re.search(r"(\d+)", str(bruto_duracao))
            duracao = int(achado.group(1)) if achado else None
        return Titulo(
            provedor=self.nome,
            ref=Referencia(self.nome, nativo, tipo=tipo, temporada=temporada),
            titulo=titulo,
            titulo_original=limpar_html(meta.get("originalName") or ""),
            ano=self._ano_de_release(meta.get("releaseInfo") or meta.get("year")),
            tipo=tipo,
            poster=meta.get("poster") or "",
            fundo=meta.get("background") or "",
            sinopse=limpar_html(meta.get("description") or ""),
            nota=flutuante(meta.get("imdbRating") or meta.get("rating")),
            generos=self._generos(meta),
            duracao_min=duracao,
            temporadas=temporadas,
            temporada=temporada,
            episodios=episodios,
            elenco=self._elenco(meta),
            extras={
                "id_nativo": nativo,
                "tipo_stremio": tipo_stremio,
                "videos_total": len(videos),
            },
        )

    # --------------------------------------------------------- reprodução
    @staticmethod
    def _id_stream(ref: Referencia) -> str:
        if ref.tipo != "tv":
            return str(ref.id)
        partes = str(ref.id).split(":")
        if len(partes) >= 3 and partes[-1].isdigit() and partes[-2].isdigit():
            return str(ref.id)
        return f"{ref.id}:{ref.temporada or 1}:{ref.episodio or 1}"

    def reproduzir(
        self,
        ref: Referencia,
        temporada: int | None = None,
        episodio: int | None = None,
        qualidade: int | None = None,
        audio: str | None = None,
    ) -> Reproducao:
        tipo = normalizar_tipo(ref.tipo) or "movie"
        alvo = ref.com(temporada=temporada, episodio=episodio)
        id_stream = self._id_stream(alvo)
        tipo_stremio = "series" if tipo == "tv" else "movie"
        try:
            resposta = self._chamar(
                lambda: self._api().streams(tipo_stremio, id_stream)
            )
            dados = self._validar_resposta(resposta, "streams")
        except ErroNaoEncontrado:
            raise
        except Exception as exc:  # noqa: BLE001
            raise self.erro(exc, acao="streams") from exc
        modulo = self._modulo()
        faixas: list[Faixa] = []
        titulo = ""
        for bruto in (dados.get("streams") or []):
            if not isinstance(bruto, dict):
                continue
            url = str(bruto.get("url") or "").strip()
            if not url:
                continue
            titulo_stream = bruto.get("title") or ""
            try:
                parsed = modulo.parse_stream_title(titulo_stream)
            except Exception:  # noqa: BLE001
                parsed = {}
            hints = bruto.get("behaviorHints") or {}
            rotulo = bruto.get("name") or ""
            filename = hints.get("filename") or ""
            qualidade_faixa = detectar_qualidade(filename or rotulo or titulo_stream)
            tipo_audio = normalizar_audio(parsed.get("audio")) or detectar_audio(titulo_stream)
            audios = normalizar_audios(
                [{"tipo": tipo_audio, "rotulo": parsed.get("audio") or ""}]
                if tipo_audio else [],
                rotulo=titulo_stream,
            )
            if not titulo:
                titulo = limpar_html(parsed.get("name") or "")
            extras = {
                "id_stream": id_stream,
                "filename": filename,
                "binge_group": hints.get("bingeGroup") or "",
                "provedor_interno": parsed.get("provider") or "",
                "resolvedor": "/r/hf_",
            }
            faixas.append(Faixa(
                provedor=self.nome,
                url=url,
                midia="mp4",
                qualidade=qualidade_faixa,
                rotulo=limpar_html(titulo_stream.replace("\n", " · ")),
                vip=False,
                audios=audios,
                cabecalhos={"User-Agent": "libmpv"},
                extras=extras,
            ))
        vistos: set[str] = set()
        unicas: list[Faixa] = []
        for faixa in faixas:
            if faixa.url in vistos:
                continue
            vistos.add(faixa.url)
            unicas.append(faixa)
        audios_reproducao = normalizar_audios(
            [audio for faixa in unicas for audio in faixa.audios],
            rotulo=titulo,
        )
        avisos: list[str] = []
        if not unicas:
            avisos.append(
                "FenixFlix devolveu streams vazios: a cobertura de fontes e rotativa; tente novamente mais tarde"
            )
        return Reproducao(
            provedor=self.nome,
            ref=alvo,
            titulo=titulo,
            faixas=unicas,
            audios=audios_reproducao,
            avisos=avisos,
            extras={
                "id_stream": id_stream,
                "qualidade_solicitada": qualidade,
                "audio_solicitado": audio or "",
            },
        )

    # ------------------------------------------------------------ identidade
    def resolver_tmdb(
        self,
        tmdb_id: int,
        tipo: str,
        temporada: int | None = None,
        episodio: int | None = None,
    ) -> Referencia:
        return Referencia(
            self.nome,
            f"tmdb:{int(tmdb_id)}",
            tipo=normalizar_tipo(tipo) or "movie",
            temporada=temporada,
            episodio=episodio,
        )

    def exportar_vinculos(self, incluir_exemplos: bool = True) -> list[dict]:
        arquivo = Path(self.config.fornecedores) / "fenixflix" / "tmdb_map.json"
        if not arquivo.exists():
            return []
        try:
            dados = json.loads(arquivo.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        saida: list[dict] = []
        for entrada in (dados.get("entries") or {}).values() if isinstance(dados, dict) else []:
            if not isinstance(entrada, dict):
                continue
            tmdb_id = inteiro(entrada.get("tmdb_id"))
            ref_id = str(entrada.get("id") or entrada.get("ref") or "")
            if not tmdb_id or not ref_id:
                continue
            tipo = normalizar_tipo(entrada.get("tipo") or entrada.get("type")) or "movie"
            saida.append({
                "tmdb_id": tmdb_id,
                "tipo": tipo,
                "ref": Referencia(self.nome, ref_id, tipo=tipo).para_dict(),
                "titulo": entrada.get("titulo") or "",
                "ano": entrada.get("ano"),
                "poster": entrada.get("poster") or "",
                "confianca": 0.95,
                "fonte": "fenixflix:tmdb_map",
                "verificado": True,
            })
        return saida
