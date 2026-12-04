"""Adaptador do ZappTV 1.0.29 (API binária protobuf + URLs assinadas)."""

from __future__ import annotations

import json
from typing import Any

from .. import compat
from ..erros import ErroNaoEncontrado, ErroProvedor
from ..modelos import Episodio, Faixa, ItemBusca, Legenda, Referencia, Reproducao, Titulo, normalizar_tipo
from ..util import booleano, detectar_qualidade, inteiro, normalizar_audios
from .base import Provedor


class ProvedorZapp(Provedor):
    nome = "zapptv"
    rotulo = "ZappTV 1.0.29"
    dependencias = ("google.protobuf",)

    def __init__(self, config, grafo):
        super().__init__(config, grafo)
        self._mod = None
        self._cliente = None
        self._estado = config.caminho("zapptv_state.json")

    def _modulo(self):
        if self._mod is None:
            self._garantir_dependencias()
            modulo = compat.importar("zapptv_api")
            self._estado.parent.mkdir(parents=True, exist_ok=True)
            modulo.STATE = str(self._estado)
            self._mod = modulo
        return self._mod

    def _api(self):
        if self._cliente is None:
            modulo = self._modulo()
            cliente = modulo.ZappTV.load()
            if cliente is None:
                cliente = modulo.ZappTV(base=self.config.zapptv_base)
            if self.config.zapptv_base:
                cliente.base = self.config.zapptv_base
            self._cliente = cliente
        return self._cliente

    def _salvar_estado(self) -> None:
        try:
            self._api().save()
        except Exception:  # noqa: BLE001
            pass

    def _garantir_sessao(self) -> None:
        cliente = self._api()
        if not cliente.token:
            cliente.guest_login(quiet=True)
            self._salvar_estado()

    def _chamar(self, funcao):
        with self._trava:
            self._garantir_sessao()
            resultado = funcao()
            if isinstance(resultado, dict) and resultado.get("code") in (401, 403):
                try:
                    self._api().refresh_token()
                    self._salvar_estado()
                except Exception:  # noqa: BLE001
                    pass
                resultado = funcao()
            return resultado

    def _sondar_saude(self) -> dict:
        cliente = self._api()
        if not cliente.token:
            self._garantir_sessao()
        return {
            "token": (cliente.token or "")[:12] + "...",
            "guest_id": (cliente.guest_id or "")[:12] + "...",
            "base": cliente.base,
        }

    # --------------------------------------------------------------- busca
    def buscar(self, consulta: str, limite: int = 10) -> list[ItemBusca]:
        try:
            linhas = self._chamar(
                lambda: self._api().search_items(consulta, count=max(1, int(limite)))
            )
        except Exception as exc:  # noqa: BLE001
            raise self.erro(exc, acao="busca") from exc
        itens: list[ItemBusca] = []
        for linha in linhas or []:
            if not isinstance(linha, dict):
                continue
            resid = str(linha.get("resid") or "")
            if not resid:
                continue
            entrada = self.grafo.por_ref(self.nome, resid)
            if not isinstance(entrada, dict):
                entrada = None
            tipo = entrada.get("tipo") if entrada else None
            itens.append(
                ItemBusca(
                    provedor=self.nome,
                    ref=Referencia(self.nome, resid, tipo=tipo or "movie"),
                    titulo=linha.get("title") or "",
                    ano=entrada.get("ano") if entrada else None,
                    tipo=tipo,
                    poster=linha.get("posterurl") or (entrada.get("poster") if entrada else ""),
                    extras={"vipflag": linha.get("vipflag"), "restype": linha.get("restype")},
                )
            )
        return itens

    # -------------------------------------------------------------- detalhe
    def detalhar(self, ref: Referencia) -> Titulo:
        try:
            info = self._chamar(lambda: self._api().detail_info(ref.id))
        except Exception as exc:  # noqa: BLE001
            raise self.erro(exc, acao="detalhe") from exc
        if not isinstance(info, dict):
            raise ErroProvedor(self.nome, "detalhe do ZappTV veio em formato inesperado")
        if not info.get("found"):
            raise ErroNaoEncontrado(f"ZappTV nao encontrou o resid {ref.id}")
        tipo = "tv" if booleano(info.get("is_series")) else "movie"
        temporada = (ref.temporada or inteiro(info.get("season"))) if tipo == "tv" else None
        temporadas = [temporada] if temporada else []
        episodios: list[Episodio] = []
        if tipo == "tv":
            try:
                linhas = self._chamar(lambda: self._api().episodes_items(ref.id))
            except Exception:  # noqa: BLE001
                linhas = []
            for linha in linhas or []:
                if not isinstance(linha, dict):
                    continue
                numero = inteiro(linha.get("num"))
                resid_ep = str(linha.get("resid") or "")
                if numero is None or not resid_ep:
                    continue
                episodios.append(
                    Episodio(
                        numero=numero,
                        titulo=linha.get("title") or f"Episodio {numero}",
                        temporada=temporada,
                        poster=linha.get("posterurl") or "",
                        ref=Referencia(self.nome, resid_ep, tipo="tv", temporada=temporada, episodio=numero),
                        extras={"vipflag": linha.get("vipflag")},
                    )
                )
            episodios.sort(key=lambda ep: ep.numero)
        return Titulo(
            provedor=self.nome,
            ref=Referencia(self.nome, str(info.get("resid") or ref.id), tipo=tipo, temporada=temporada),
            titulo=info.get("title") or "",
            ano=info.get("year"),
            tipo=tipo,
            poster=info.get("posterurl") or "",
            fundo=info.get("bgposterurl") or "",
            sinopse=info.get("description") or "",
            nota=info.get("score"),
            generos=[str(g) for g in (info.get("genres") if isinstance(info.get("genres"), list) else [])],
            temporadas=temporadas,
            temporada=temporada,
            episodios=episodios,
            elenco=[str(a) for a in (info.get("actors") if isinstance(info.get("actors"), list) else [])],
            extras={
                "region": info.get("region"),
                "duration": info.get("duration"),
                "totalepisodes": info.get("totalepisodes"),
                "vipflag": info.get("vipflag"),
                "category": info.get("category"),
                "extratag": info.get("extratag"),
            },
        )

    # ---------------------------------------------------------- reprodução
    def reproduzir(self, ref, temporada=None, episodio=None, qualidade=None, audio=None) -> Reproducao:
        temporada = temporada if temporada is not None else ref.temporada
        episodio = episodio if episodio is not None else ref.episodio
        titulo = self.detalhar(ref.com(temporada=temporada))
        ep_resid = ""
        episodio_obj = None
        if titulo.tipo == "tv" and episodio is None and titulo.episodios:
            episodio = titulo.episodios[0].numero
        if titulo.tipo == "tv" and episodio is not None:
            numero_episodio = inteiro(episodio)
            if numero_episodio is None:
                raise ErroNaoEncontrado(f"episodio invalido: {episodio!r}")
            episodio_obj = next((ep for ep in titulo.episodios if ep.numero == numero_episodio), None)
            if episodio_obj is None:
                raise ErroNaoEncontrado(f"episodio {episodio} nao encontrado no ZappTV")
            ep_resid = episodio_obj.ref.id
        try:
            info = self._chamar(lambda: self._api().playback_info(titulo.ref.id, ep=ep_resid))
        except Exception as exc:  # noqa: BLE001
            raise self.erro(exc, acao="reproducao") from exc
        if not isinstance(info, dict):
            raise ErroProvedor(self.nome, "playback do ZappTV veio em formato inesperado")
        streams = info.get("streams")
        if not isinstance(streams, list) or not streams:
            raise ErroProvedor(
                self.nome,
                "ZappTV nao devolveu streams",
                detalhe=str(info.get("message") or ""),
            )

        legendas = [
            Legenda(
                idioma=str(sub.get("language") or ""),
                rotulo=sub.get("label") or "",
                url=sub.get("url") or "",
                formato=sub.get("format") or "",
                provedor=self.nome,
            )
            for sub in (info.get("subtitles") if isinstance(info.get("subtitles"), list) else [])
            if isinstance(sub, dict) and sub.get("url")
        ]
        audios_zapp = normalizar_audios(info.get("audios") or [], rotulo=info.get("audioLabel") or "")
        faixas: list[Faixa] = []
        for stream in streams:
            if not isinstance(stream, dict):
                continue
            url = stream.get("url") or ""
            if not url:
                continue
            rotulo = stream.get("label") or ""
            faixas.append(
                Faixa(
                    provedor=self.nome,
                    url=url,
                    qualidade=detectar_qualidade(rotulo or stream.get("quality")),
                    rotulo=rotulo,
                    vip=booleano(stream.get("vipflag")),
                    legendas=legendas,
                    audios=audios_zapp,
                    extras={"tipo_stream": stream.get("type"), "islogin": stream.get("islogin")},
                )
            )
        faixas.sort(key=lambda f: f.qualidade or 0, reverse=True)
        if qualidade:
            desejada = detectar_qualidade(qualidade)
            if desejada:
                faixas.sort(key=lambda f: abs((f.qualidade or 0) - desejada))
        return Reproducao(
            provedor=self.nome,
            ref=titulo.ref,
            titulo=titulo.titulo,
            faixas=faixas,
            legendas=legendas,
            audios=audios_zapp,
            extras={
                "episodio": episodio_obj.para_dict() if episodio_obj else None,
                "duracao_seg": info.get("duration"),
                "preview_seg": info.get("previewduration"),
                "vip": booleano(info.get("videovipflag")),
                "usuario_vip": booleano(info.get("uservipflag")),
                "audio_solicitado": audio or "",
            },
        )

    # ------------------------------------------------------------ vínculos
    def exportar_vinculos(self, incluir_exemplos: bool = True) -> list[dict]:
        caminho = self.config.fornecedores / "zapptv" / "tmdb_map.json"
        if not caminho.exists():
            return []
        try:
            dados = json.loads(caminho.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ErroProvedor(self.nome, f"mapa TMDB ilegivel: {exc}") from exc
        if not isinstance(dados, dict) or not isinstance(dados.get("entries", {}), dict):
            raise ErroProvedor(self.nome, "mapa TMDB do ZappTV veio em formato inesperado")
        saida = []
        for resid, entrada in (dados.get("entries") or {}).items():
            if not isinstance(entrada, dict):
                continue
            tmdb_id = inteiro(entrada.get("tmdb_id"))
            if not tmdb_id or not resid:
                continue
            tipo = normalizar_tipo(entrada.get("kind") or entrada.get("media_type")) or "movie"
            temporada = inteiro(entrada.get("season")) if tipo == "tv" else None
            saida.append({
                "tmdb_id": tmdb_id,
                "tipo": tipo,
                "ref": Referencia(self.nome, str(resid), tipo=tipo, temporada=temporada).para_dict(),
                "titulo": entrada.get("title") or "",
                "ano": entrada.get("year"),
                "poster": entrada.get("poster") or "",
                "confianca": 0.97 if booleano(entrada.get("verified")) else 0.8,
                "fonte": "zapptv:tmdb_map",
                "verificado": booleano(entrada.get("verified")),
                "temporada": temporada,
            })
        return saida