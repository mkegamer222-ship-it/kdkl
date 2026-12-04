"""Adaptador do CarnavalFlicks 2.1.3 (film-api, AES + security key + sign)."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from .. import compat
from ..erros import ErroNaoEncontrado, ErroProvedor
from ..modelos import Episodio, Faixa, ItemBusca, Legenda, Referencia, Reproducao, Titulo, normalizar_tipo
from ..util import (
    booleano,
    detectar_qualidade,
    flutuante,
    inteiro,
    limpar_html,
    normalizar_audios,
    tamanho_humano,
)
from .base import Provedor


class ProvedorCarnaval(Provedor):
    nome = "carnavalflicks"
    rotulo = "CarnavalFlicks 2.1.3"
    dependencias = ("api_client",)

    ROTA_BUSCA = "film-api/v2.1.2/movie/searchByKeywordAndHighLight"
    ROTA_DETALHE = "film-api/v2.1.2/movie"
    ROTA_REPRODUCAO = "film-api/v2.0.7/movie/getVideo2"
    ROTA_PROGRESSO = "film-api/v1.9.3/watchHistory/report"

    PACOTE = "com.extremelyexcited.carnavalflicks"
    APK_SIGN = "EF065B5FAE726B732BD8FEF18DDEBCEAB865583F"
    IDIOMA_AUDIO = 1003
    RESOLUCOES = {1: 480, 2: 720, 3: 1080}

    def __init__(self, config, grafo):
        super().__init__(config, grafo)
        self._mod = None
        self._cliente = None

    # ------------------------------------------------------------ cliente
    def _modulo(self):
        if self._mod is None:
            self._garantir_dependencias()
            self._mod = compat.importar("api_client")
        return self._mod

    def _api(self):
        if self._cliente is None:
            modulo = self._modulo()
            self._cliente = modulo.CarnavalClient(
                host=self.config.carnaval_host,
                timeout=self.config.timeout_rede,
                lang=self.config.idioma_conteudo,
                package=self.PACOTE,
            )
        return self._cliente

    def _chamar(self, funcao):
        with self._trava:
            return funcao()

    def _sondar_saude(self) -> dict:
        modulo = self._modulo()
        chave = modulo.security_key(self.config.carnaval_host, self.config.timeout_rede)
        return {"security_key": (chave or "")[:10] + "...", "host": self.config.carnaval_host or modulo.HOST}

    # --------------------------------------------------------------- busca
    def buscar(self, consulta: str, limite: int = 10) -> list[ItemBusca]:
        def executar():
            return self._api().get(
                self.ROTA_BUSCA,
                keyword=consulta,
                mode="0",
                rating="0",
                appMarket="Google",
                secure="0",
                contentLang=self.config.idioma_conteudo,
            )

        try:
            payload = self._chamar(executar)
        except Exception as exc:  # noqa: BLE001
            raise self.erro(exc, acao="busca") from exc
        if not isinstance(payload, dict):
            raise ErroProvedor(self.nome, "busca do CarnavalFlicks veio em formato inesperado")
        dados = payload.get("data") or {}
        if not isinstance(dados, dict):
            raise ErroProvedor(self.nome, "busca do CarnavalFlicks veio em formato inesperado")
        linhas = dados.get("movies") if isinstance(dados.get("movies"), list) else []
        itens: list[ItemBusca] = []
        for linha in linhas[: max(0, int(limite))]:
            if not isinstance(linha, dict):
                continue
            mid = str(linha.get("id") or "")
            if not mid:
                continue
            titulo = limpar_html(linha.get("title") or linha.get("highLightTitle"))
            if not titulo:
                continue
            entrada = self.grafo.por_ref(self.nome, mid)
            if not isinstance(entrada, dict):
                entrada = None
            tipo = entrada.get("tipo") if entrada else None
            itens.append(
                ItemBusca(
                    provedor=self.nome,
                    ref=Referencia(self.nome, mid, tipo=tipo or "movie"),
                    titulo=titulo,
                    ano=entrada.get("ano") if entrada else None,
                    tipo=tipo,
                    poster=entrada.get("poster") if entrada else "",
                )
            )
        return itens

    # -------------------------------------------------------------- detalhe
    def _detalhe_bruto(self, movie_id: str) -> dict:
        def executar():
            return self._api().movie_detail(movie_id, mode=0, content_lang=self.config.idioma_conteudo)

        payload = self._chamar(executar)
        if not isinstance(payload, dict):
            raise ErroProvedor(self.nome, "detalhe do CarnavalFlicks veio em formato inesperado")
        dados = payload.get("data") or {}
        if not isinstance(dados, dict) or not dados.get("id"):
            raise ErroNaoEncontrado(f"CarnavalFlicks nao devolveu o titulo {movie_id}")
        return dados

    def detalhar(self, ref: Referencia) -> Titulo:
        try:
            dados = self._detalhe_bruto(ref.id)
        except ErroNaoEncontrado:
            raise
        except Exception as exc:  # noqa: BLE001
            raise self.erro(exc, acao="detalhe") from exc

        tipo = "movie" if inteiro(dados.get("movieType")) == 2 else "tv"
        temporada = ref.temporada if tipo == "tv" else None
        temporadas = [
            inteiro(item.get("number"))
            for item in (dados.get("seasons") if isinstance(dados.get("seasons"), list) else [])
            if isinstance(item, dict) and inteiro(item.get("number"))
        ]
        if not temporadas and tipo == "tv" and inteiro(dados.get("seasonNumber")):
            temporadas = [inteiro(dados.get("seasonNumber"))]

        if tipo == "tv" and temporada and temporada in temporadas:
            mid_temporada = next(
                (str(item.get("movieId")) for item in (dados.get("seasons") if isinstance(dados.get("seasons"), list) else [])
                 if isinstance(item, dict) and inteiro(item.get("number")) == temporada and item.get("movieId")),
                None,
            )
            if mid_temporada and mid_temporada != str(dados.get("id")):
                try:
                    dados = self._detalhe_bruto(mid_temporada)
                except Exception:  # noqa: BLE001 - mantém a temporada disponível
                    pass

        mid_atual = str(dados.get("id") or ref.id)
        episodios: list[Episodio] = []
        for item in (dados.get("episodes") if isinstance(dados.get("episodes"), list) else []):
            if not isinstance(item, dict):
                continue
            numero = inteiro(item.get("number"))
            if numero is None:
                continue
            episodios.append(
                Episodio(
                    numero=numero,
                    titulo=item.get("title") or f"Episodio {numero}",
                    temporada=temporada or inteiro(dados.get("seasonNumber")),
                    duracao_seg=inteiro(item.get("duration")),
                    poster=item.get("coverImage") or "",
                    ref=Referencia(self.nome, str(item.get("id") or ""), tipo="tv",
                                   temporada=temporada, episodio=numero),
                    extras={"videos": item.get("videos") or []},
                )
            )

        # publishTime vem em milissegundos; converte antes de validar o ano.
        publicado = inteiro(dados.get("publishTime"))
        if publicado and publicado > 10**11:
            publicado = time.gmtime(publicado / 1000).tm_year
        titulo = Titulo(
            provedor=self.nome,
            ref=Referencia(self.nome, mid_atual, tipo=tipo, temporada=temporada),
            titulo=dados.get("title") or "",
            titulo_original=dados.get("originalTitle") or "",
            ano=publicado,
            tipo=tipo,
            poster=dados.get("coverVerticalImage") or "",
            fundo=dados.get("coverHorizontalImage") or "",
            sinopse=dados.get("briefIntroduction") or "",
            nota=dados.get("score"),
            generos=[str(g) for g in (dados.get("tags") if isinstance(dados.get("tags"), list) else [])],
            duracao_min=None,
            temporadas=temporadas,
            temporada=temporada or inteiro(dados.get("seasonNumber")),
            episodios=episodios,
            elenco=[str(a.get("name")) for a in (dados.get("actors") if isinstance(dados.get("actors"), list) else []) if isinstance(a, dict) and a.get("name")],
            extras={
                "movie_type": dados.get("movieType"),
                "resolution_label": dados.get("resolutionLabel"),
                "audio_label": dados.get("audioLabel"),
                "languages": dados.get("languages") or [],
                "countries": dados.get("countries") or [],
                "total_number": dados.get("totalNumber"),
                "season_description": dados.get("seasonDescription"),
                "watch_count": dados.get("watchCount"),
            },
        )
        return titulo

    # ---------------------------------------------------------- reprodução
    def _corpo_reproducao(self, movie_id: str, episode_id: str, resolucao: int) -> dict:
        return {
            "clientType": "1",
            "episodeId": episode_id,
            "movieId": movie_id,
            "resolution": str(resolucao),
            "languageId": str(self.IDIOMA_AUDIO),
            "mode": "0",
            "appMarket": "Google",
            "woolUser": "false",
            "isNewUser": "false",
            "useVipCdn": "false",
            "androidVersion": "13",
            "networkType": "WIFI",
            "packageName": self.PACOTE,
            "apkSignKey": self.APK_SIGN,
        }

    def reproduzir(self, ref, temporada=None, episodio=None, qualidade=None, audio=None) -> Reproducao:
        temporada = temporada if temporada is not None else ref.temporada
        episodio = episodio if episodio is not None else ref.episodio
        titulo = self.detalhar(ref.com(temporada=temporada))
        episodio_obj = None
        if titulo.tipo == "tv" and episodio is not None:
            numero_episodio = inteiro(episodio)
            if numero_episodio is None:
                raise ErroNaoEncontrado(f"episodio invalido: {episodio!r}")
            episodio_obj = next((ep for ep in titulo.episodios if ep.numero == numero_episodio), None)
            if episodio_obj is None:
                raise ErroNaoEncontrado(
                    f"temporada {temporada} episodio {episodio} nao encontrado no CarnavalFlicks"
                )
        elif titulo.episodios:
            # Filmes tambem expõem um episodio unico; ele carrega o id usado no getVideo2.
            episodio_obj = titulo.episodios[0]
            if titulo.tipo == "tv":
                episodio = episodio_obj.numero

        pedidas = [3, 2, 1]
        desejada = detectar_qualidade(qualidade) if qualidade else None
        if desejada:
            # Tenta a resolucao mais proxima e, se falhar, as demais em ordem de distancia.
            pedidas = sorted(
                self.RESOLUCOES,
                key=lambda chave: abs(self.RESOLUCOES[chave] - desejada),
            )

        corpo_base = {
            "movie_id": titulo.ref.id,
            "episode_id": episodio_obj.ref.id if episodio_obj else "",
        }
        avisos: list[str] = []
        ultimo_erro: Exception | None = None
        for resolucao in pedidas:
            corpo = self._corpo_reproducao(corpo_base["movie_id"], corpo_base["episode_id"], resolucao)

            def executar(corpo=corpo):
                return self._api().post(self.ROTA_REPRODUCAO, corpo)

            try:
                payload = self._chamar(executar)
            except Exception as exc:  # noqa: BLE001
                ultimo_erro = exc
                avisos.append(f"resolucao {resolucao}: {type(exc).__name__}: {exc}")
                continue
            if not isinstance(payload, dict):
                avisos.append(f"resolucao {resolucao}: resposta em formato inesperado")
                continue
            dados = payload.get("data") or {}
            if not isinstance(dados, dict):
                avisos.append(f"resolucao {resolucao}: resposta em formato inesperado")
                continue
            if dados.get("permissionDenied"):
                avisos.append(f"resolucao {resolucao}: acesso negado pelo provedor")
                continue
            if not dados.get("videoUrl"):
                avisos.append(f"resolucao {resolucao}: sem videoUrl")
                continue

            rotulo = ""
            for video in (dados.get("videos") if isinstance(dados.get("videos"), list) else []):
                if isinstance(video, dict) and inteiro(video.get("resolution")) == resolucao:
                    rotulo = video.get("resolutionDescription") or ""
                    break
            legenda = [
                Legenda(
                    idioma=str(sub.get("abbreviate") or ""),
                    rotulo=sub.get("title") or "",
                    url=sub.get("url") or "",
                    formato="vtt",
                    padrao=booleano(sub.get("isDefault")),
                    provedor=self.nome,
                )
                for sub in (dados.get("subtitles") if isinstance(dados.get("subtitles"), list) else [])
                if isinstance(sub, dict) and sub.get("url")
            ]
            rotulo_audio = titulo.extras.get("audio_label") or ""
            audios_carnaval = normalizar_audios(
                [{"idioma": self.IDIOMA_AUDIO, "rotulo": rotulo_audio}],
                rotulo=rotulo_audio,
            )
            faixa = Faixa(
                provedor=self.nome,
                url=dados["videoUrl"],
                midia="hls",
                qualidade=self.RESOLUCOES.get(resolucao),
                rotulo=rotulo,
                vip=booleano(dados.get("vipCdnEnable")),
                expira_em=(flutuante(dados.get("expireTime")) or 0) / 1000 or None,
                legendas=legenda,
                audios=audios_carnaval,
                extras={
                    "is_preview": booleano(dados.get("isPreview")),
                    "in_blacklist": booleano(dados.get("inBlacklist")),
                    "videos": dados.get("videos") or [],
                    "next_video": dados.get("nextMovieVideo"),
                    "opening": dados.get("episodeOpeningTime"),
                    "ending": dados.get("episodeEndingTime"),
                },
            )
            return Reproducao(
                provedor=self.nome,
                ref=titulo.ref,
                titulo=titulo.titulo,
                faixas=[faixa],
                legendas=legenda,
                audios=audios_carnaval,
                avisos=avisos,
                extras={
                    "episodio": episodio_obj.para_dict() if episodio_obj else None,
                    "resolucao": resolucao,
                    "tamanho": tamanho_humano(
                        next((v.get("size") for v in (dados.get("videos") if isinstance(dados.get("videos"), list) else [])
                              if isinstance(v, dict) and inteiro(v.get("resolution")) == resolucao), None)
                    ),
                },
            )

        detalhe = f"{type(ultimo_erro).__name__}: {ultimo_erro}" if ultimo_erro else "nenhuma resolucao liberada"
        raise ErroProvedor(self.nome, "CarnavalFlicks nao liberou reproducao", detalhe=detalhe)

    # --------------------------------------------------------- progresso
    def registrar_progresso(self, ref, temporada, episodio, posicao, duracao) -> dict:
        episodio_obj = None
        movie_id = ref.id
        eid = ""
        try:
            titulo = self.detalhar(ref.com(temporada=temporada))
            movie_id = titulo.ref.id
            if titulo.tipo == "tv" and episodio is not None:
                episodio_obj = next((ep for ep in titulo.episodios if ep.numero == int(episodio)), None)
            elif titulo.episodios:
                episodio_obj = titulo.episodios[0]
            eid = episodio_obj.ref.id if episodio_obj else ""
        except Exception:  # noqa: BLE001
            pass
        corpo = {
            "seconds": int(max(0, posicao)),
            "eid": eid,
            "mid": movie_id,
            "watchTime": int(time.time() * 1000),
            "networkStatus": 1,
            "channelName": "Google",
            "countryCode": "BR",
            "deviceId": "9774d56d682e549c",
            "packageName": self.PACOTE,
            "watchingType": 1,
            "guid": "",
            "languageId": self.IDIOMA_AUDIO,
            "resolution": 3,
        }

        def executar():
            return self._api().post(self.ROTA_PROGRESSO, corpo)

        try:
            resposta = self._chamar(executar)
        except Exception as exc:  # noqa: BLE001
            return {"suportado": True, "ok": False, "erro": self.texto_erro(exc)}
        return {"suportado": True, "ok": bool(resposta.get("data")), "resposta": resposta.get("data")}

    # ------------------------------------------------------------ vínculos
    def exportar_vinculos(self, incluir_exemplos: bool = True) -> list[dict]:
        caminho = self.config.fornecedores / "carnavalflicks" / "tmdb" / "data" / "tmdb_index.json"
        if not caminho.exists():
            return []
        try:
            dados = json.loads(caminho.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ErroProvedor(self.nome, f"indice TMDB ilegivel: {exc}") from exc
        saida = []
        for link in dados.get("links") or []:
            tmdb_id = inteiro(link.get("tmdbId"))
            movie_id = link.get("movieId")
            if not tmdb_id or not movie_id:
                continue
            tipo = normalizar_tipo(link.get("kind")) or "tv"
            temporada = inteiro(link.get("season")) if tipo == "tv" else None
            saida.append({
                "tmdb_id": tmdb_id,
                "tipo": tipo,
                "ref": Referencia(self.nome, str(movie_id), tipo=tipo, temporada=temporada).para_dict(),
                "titulo": link.get("title") or "",
                "ano": link.get("year"),
                "poster": "",
                "confianca": link.get("confidence", 0.8),
                "fonte": "carnavalflicks:tmdb_index",
                "verificado": str(link.get("status") or "") == "confirmed",
                "temporada": temporada,
            })
        return saida