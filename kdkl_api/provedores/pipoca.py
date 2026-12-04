"""Adaptador do PipocaTube v1.1 (HTML + JSON, player com SECURE_CONFIG)."""

from __future__ import annotations

import json
import re
from typing import Any

from .. import compat
from ..erros import ErroNaoEncontrado, ErroProvedor
from ..modelos import Episodio, Faixa, ItemBusca, Referencia, Reproducao, Titulo, normalizar_tipo
from ..util import booleano, detectar_qualidade, flutuante, inferir_midia, inteiro, normalizar_audios, primeiro
from .base import Provedor

_EP = re.compile(r"ep=(\d+)")


class ProvedorPipoca(Provedor):
    nome = "pipocatube"
    rotulo = "PipocaTube v1.1"
    dependencias = ("requests",)

    def __init__(self, config, grafo):
        super().__init__(config, grafo)
        self._mod = None
        self._cliente = None

    def _modulo(self):
        if self._mod is None:
            self._garantir_dependencias()
            self._mod = compat.importar("pipocatube_api")
        return self._mod

    def _api(self):
        if self._cliente is None:
            self._cliente = self._modulo().PipocaTube(timeout=int(self.config.timeout_rede))
        return self._cliente

    def _chamar(self, funcao):
        with self._trava:
            return funcao()

    def _sondar_saude(self) -> dict:
        estado = self._chamar(lambda: self._api().app_status())
        return {
            "api_status": estado.get("api_status"),
            "live": bool(estado.get("live")),
            "application_id": estado.get("application_id"),
        }

    # --------------------------------------------------------------- apoio
    def _kind(self, ref: Referencia) -> str:
        kind = str(ref.extras.get("kind") or "").lower()
        if kind in ("filme", "serie"):
            return kind
        entrada = self.grafo.por_ref(self.nome, ref.id)
        if isinstance(entrada, dict) and entrada.get("tipo") == "tv":
            return "serie"
        return "serie" if ref.tipo == "tv" else "filme"

    @staticmethod
    def _tipo(kind: str) -> str:
        return "tv" if kind == "serie" else "movie"

    @staticmethod
    def _id_episodio(url: str | None) -> str:
        achado = _EP.search(str(url or ""))
        return achado.group(1) if achado else ""

    @staticmethod
    def _conteudo_id(ref: Referencia) -> int:
        try:
            numero = int(str(ref.id).strip())
        except (TypeError, ValueError) as exc:
            raise ErroNaoEncontrado(f"PipocaTube: id nativo invalido ({ref.id!r})") from exc
        if numero <= 0:
            raise ErroNaoEncontrado(f"PipocaTube: id nativo invalido ({ref.id!r})")
        return numero

    # --------------------------------------------------------------- busca
    def buscar(self, consulta: str, limite: int = 10) -> list[ItemBusca]:
        if len(consulta.strip()) < 2:
            return []
        try:
            linhas = self._chamar(lambda: self._api().search(consulta))
        except Exception as exc:  # noqa: BLE001
            raise self.erro(exc, acao="busca") from exc
        itens: list[ItemBusca] = []
        for linha in (linhas or [])[: max(0, int(limite))]:
            if not isinstance(linha, dict):
                continue
            cid = primeiro(linha, "id", "content_id")
            if not cid:
                continue
            kind = "serie" if normalizar_tipo(linha.get("type")) == "tv" else "filme"
            entrada = self.grafo.por_ref(self.nome, str(cid))
            if not isinstance(entrada, dict):
                entrada = None
            itens.append(
                ItemBusca(
                    provedor=self.nome,
                    ref=Referencia(self.nome, str(cid), tipo=self._tipo(kind), extras={"kind": kind}),
                    titulo=linha.get("title") or "",
                    ano=primeiro(linha, "year", "ano"),
                    tipo=self._tipo(kind),
                    poster=primeiro(linha, "poster_url", "poster") or "",
                    extras={"kind": kind, "origem": "search.php", "grafo": entrada.get("status") if entrada else None},
                )
            )
        return itens

    # -------------------------------------------------------------- detalhe
    def detalhar(self, ref: Referencia) -> Titulo:
        kind = self._kind(ref)
        season = ref.temporada if kind == "serie" else None
        try:
            dados = self._chamar(
                lambda: self._api().details(self._conteudo_id(ref), kind, season=season or None)
            )
        except Exception as exc:  # noqa: BLE001
            raise self.erro(exc, acao="detalhe") from exc
        if not isinstance(dados, dict):
            raise ErroProvedor(self.nome, "detalhe do PipocaTube veio em formato inesperado")
        if not dados.get("exists"):
            raise ErroNaoEncontrado(f"PipocaTube nao encontrou o conteudo {ref.id}")

        tipo = self._tipo(kind)
        temporadas: list[int] = []
        for item in dados.get("seasons") or []:
            numero_temporada = inteiro(item)
            if numero_temporada is not None and numero_temporada not in temporadas:
                temporadas.append(numero_temporada)
        temporada = season or (temporadas[0] if temporadas else None)
        episodios: list[Episodio] = []
        for item in dados.get("episodes") or []:
            if not isinstance(item, dict):
                continue
            numero = inteiro(item.get("episode"))
            if numero is None:
                continue
            ep_id = self._id_episodio(item.get("player_url"))
            episodios.append(
                Episodio(
                    numero=numero,
                    titulo=item.get("title") or f"Episodio {numero}",
                    temporada=temporada,
                    ref=Referencia(
                        self.nome,
                        str(ref.id),
                        tipo="tv",
                        temporada=temporada,
                        episodio=numero,
                        extras={"kind": "serie", "episode_id": ep_id, "player_url": item.get("player_url") or ""},
                    ),
                )
            )

        duracao_min = None
        tempo = dados.get("runtime")
        if tempo:
            achado = re.search(r"(\d+)", str(tempo))
            if achado:
                duracao_min = int(achado.group(1))

        return Titulo(
            provedor=self.nome,
            ref=Referencia(self.nome, str(ref.id), tipo=tipo, temporada=temporada, extras={"kind": kind}),
            titulo=dados.get("title") or "",
            ano=dados.get("year"),
            tipo=tipo,
            poster=dados.get("poster") or "",
            fundo=dados.get("logo") or "",
            sinopse=dados.get("synopsis") or "",
            nota=dados.get("rating"),
            generos=[],
            duracao_min=duracao_min,
            temporadas=temporadas,
            temporada=temporada,
            episodios=episodios,
            extras={
                "kind": kind,
                "hd": bool(dados.get("hd")),
                "runtime": dados.get("runtime"),
                "player_url": dados.get("player_url"),
            },
        )

    # ---------------------------------------------------------- reprodução
    def _player(self, ref: Referencia, temporada: int | None, episodio: int | None) -> dict:
        kind = self._kind(ref)
        if kind == "serie" and episodio is not None:
            titulo = self.detalhar(ref.com(temporada=temporada))
            alvo = next((ep for ep in titulo.episodios if ep.numero == int(episodio)), None)
            if alvo is None:
                raise ErroNaoEncontrado(f"episodio {episodio} nao encontrado no PipocaTube")
            ep_id = alvo.ref.extras.get("episode_id") if alvo.ref else None
            if not ep_id:
                raise ErroNaoEncontrado("PipocaTube nao expos o id do episodio")
            return self._chamar(lambda: self._api().player(episode_id=int(ep_id)))
        return self._chamar(lambda: self._api().player(content_id=self._conteudo_id(ref), kind=kind))

    def reproduzir(self, ref, temporada=None, episodio=None, qualidade=None, audio=None) -> Reproducao:
        temporada = temporada if temporada is not None else ref.temporada
        episodio = episodio if episodio is not None else ref.episodio
        kind = self._kind(ref)
        if kind == "serie" and episodio is None:
            ficha = self.detalhar(ref.com(temporada=temporada))
            temporada = temporada or ficha.temporada
            if ficha.episodios:
                episodio = ficha.episodios[0].numero
        try:
            config = self._player(ref, temporada, episodio)
        except ErroNaoEncontrado:
            raise
        except Exception as exc:  # noqa: BLE001
            raise self.erro(exc, acao="reproducao") from exc
        if not isinstance(config, dict):
            raise ErroProvedor(self.nome, "player do PipocaTube veio em formato inesperado")
        if not config.get("exists"):
            raise ErroNaoEncontrado("PipocaTube nao liberou o player para este conteudo")
        stream = config.get("streamUrl") or ""
        if not stream:
            raise ErroProvedor(self.nome, "player sem streamUrl")

        url_final = stream
        extras_reproducao: dict[str, Any] = {"stream_url": stream}
        try:
            resolvido = self._chamar(lambda: self._api().resolve(stream))
            extras_reproducao["resolve"] = resolvido
            if not isinstance(resolvido, dict):
                raise ErroProvedor(self.nome, "resolve do PipocaTube veio em formato inesperado")
            if str(resolvido.get("location", "")).startswith("http"):
                url_final = resolvido["location"]
            if resolvido.get("sentinel"):
                raise ErroProvedor(
                    self.nome,
                    f"PipocaTube devolveu sentinela {resolvido['sentinel']}",
                )
        except ErroProvedor:
            raise
        except Exception as exc:  # noqa: BLE001
            extras_reproducao["aviso_resolve"] = self.texto_erro(exc)

        tmdb_id = inteiro(config.get("tmdbId"))
        tipo = self._tipo(kind)
        if tmdb_id:
            entrada = self.grafo.obter(tmdb_id, tipo)
            provedores = entrada.get("provedores") if isinstance(entrada, dict) else None
            existente = provedores.get(self.nome) if isinstance(provedores, dict) else None
            if not existente:
                try:
                    self.grafo.registrar(
                        tmdb_id=tmdb_id,
                        tipo=tipo,
                        provedor=self.nome,
                        ref=Referencia(self.nome, str(config.get("contentId") or ref.id), tipo=tipo),
                        titulo="",
                        confianca=0.99,
                        fonte="pipocatube:player",
                        verificado=True,
                    )
                except Exception:  # noqa: BLE001
                    pass

        audio_bruto = (
            config.get("audios")
            or config.get("audioTracks")
            or config.get("audio")
            or []
        )
        audios_pipoca = normalizar_audios(
            audio_bruto,
            rotulo=config.get("audioLabel") or config.get("language") or "",
            extras=config,
        )
        faixa = Faixa(
            provedor=self.nome,
            url=url_final,
            midia=inferir_midia(url_final),
            qualidade=detectar_qualidade(config.get("maxQuality") or config.get("quality")),
            rotulo=str(config.get("maxQuality") or ""),
            expira_em=flutuante(config.get("expiry")),
            audios=audios_pipoca,
            extras={
                "content_id": config.get("contentId"),
                "episode_id": config.get("episodeId"),
                "next_episode_id": config.get("nextEpId"),
                "saved_progress": config.get("savedProgress"),
                "tmdb_id": tmdb_id,
            },
        )
        return Reproducao(
            provedor=self.nome,
            ref=Referencia(self.nome, str(config.get("contentId") or ref.id), tipo=tipo,
                           temporada=temporada, episodio=episodio, extras={"kind": kind}),
            titulo=str(config.get("title") or ""),
            faixas=[faixa],
            audios=audios_pipoca,
            avisos=(["resolve direto falhou; usando URL do player"] if extras_reproducao.get("aviso_resolve") else []),
            extras={**extras_reproducao, "audio_solicitado": audio or ""},
        )

    # --------------------------------------------------------- progresso
    def registrar_progresso(self, ref, temporada, episodio, posicao, duracao) -> dict:
        episode_id = None
        numero_ep = episodio if episodio is not None else ref.episodio
        if numero_ep is not None:
            try:
                titulo = self.detalhar(ref.com(temporada=temporada))
                alvo = next((ep for ep in titulo.episodios if ep.numero == int(numero_ep)), None)
                episode_id = inteiro(alvo.ref.extras.get("episode_id")) if alvo and alvo.ref else None
            except Exception:  # noqa: BLE001
                episode_id = None
        try:
            resposta = self._chamar(
                lambda: self._api().save_progress(
                    self._conteudo_id(ref), episode_id,
                    int(max(0.0, flutuante(posicao, 0.0) or 0.0)),
                    int(max(0.0, flutuante(duracao, 0.0) or 0.0)),
                )
            )
        except Exception as exc:  # noqa: BLE001
            return {"suportado": True, "ok": False, "erro": self.texto_erro(exc)}
        return {"suportado": True, "ok": bool(resposta), "resposta": resposta}

    # ------------------------------------------------------------ vínculos
    def exportar_vinculos(self, incluir_exemplos: bool = True) -> list[dict]:
        if not incluir_exemplos:
            return []
        caminho = self.config.fornecedores / "pipocatube" / "mapping.example.json"
        if not caminho.exists():
            return []
        try:
            dados = json.loads(caminho.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ErroProvedor(self.nome, f"mapa TMDB ilegivel: {exc}") from exc
        if not isinstance(dados, dict) or not isinstance(dados.get("entries", {}), dict):
            raise ErroProvedor(self.nome, "mapa TMDB do PipocaTube veio em formato inesperado")
        saida = []
        for chave, entrada in (dados.get("entries") or {}).items():
            if not isinstance(entrada, dict):
                continue
            tmdb_id = inteiro(entrada.get("tmdb_id")) or inteiro(str(chave).split(":")[-1])
            content_id = entrada.get("content_id")
            if not tmdb_id or not content_id:
                continue
            tipo = normalizar_tipo(entrada.get("media_type")) or normalizar_tipo(str(chave).split(":")[0]) or "movie"
            saida.append({
                "tmdb_id": tmdb_id,
                "tipo": tipo,
                "ref": Referencia(self.nome, str(content_id), tipo=tipo).para_dict(),
                "titulo": entrada.get("title") or "",
                "ano": entrada.get("year"),
                "poster": entrada.get("poster") or "",
                "confianca": 0.98 if booleano(entrada.get("verified")) else 0.85,
                "fonte": "pipocatube:mapping",
                "verificado": booleano(entrada.get("verified")),
                "temporada": None,
            })
        return saida