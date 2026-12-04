"""Adaptador do FastCine 0.3.0 (addon Stremio com busca própria e playback /p/).

O FastCine não aceita IDs TMDB no `/meta`; por isso o resolvedor usa o
título/ano do grafo (ou do TMDB, quando configurado) para localizar o ID
`fc:` equivalente antes de reproduzir.
"""

from __future__ import annotations

import re
from typing import Any

from ..erros import ErroNaoEncontrado, ErroProvedor
from ..modelos import Episodio, Faixa, ItemBusca, Referencia, Reproducao, Titulo, normalizar_tipo
from ..tmdb import ClienteTMDB
from ..util import (
    ano_valido,
    booleano,
    detectar_audio,
    flutuante,
    inteiro,
    limpar_html,
    normalizar_audio,
    normalizar_texto,
    similaridade,
)
from ._http import obter_json
from .base import Provedor

BASE_PADRAO = "https://addon.fastcine.cc"
CHAVE_PADRAO = "trmk5et7"
UA_NAVEGADOR = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125 Safari/537.36"


class ProvedorFastCine(Provedor):
    """Integra o catálogo e o resolvedor de reprodução do FastCine."""

    nome = "fastcine"
    rotulo = "FastCine 0.3.0"
    dependencias = ()
    resolver_tmdb_direto = True

    def __init__(self, config, grafo):
        super().__init__(config, grafo)
        self._tmdb: ClienteTMDB | None = None

    # ------------------------------------------------------------- acesso
    def _base(self) -> str:
        return str(self.config.fastcine_host or BASE_PADRAO).rstrip("/")

    def _chave(self) -> str:
        return str(self.config.fastcine_chave or CHAVE_PADRAO).strip()

    def _url(self, caminho: str) -> str:
        from urllib.parse import quote

        return f"{self._base()}/c/{quote(self._chave(), safe='')}/{caminho.lstrip('/')}"

    def _requisitar(self, url: str, acao: str) -> dict:
        try:
            resposta = obter_json(
                url,
                cabecalhos={"User-Agent": UA_NAVEGADOR},
                timeout=self.config.timeout_rede,
            )
        except Exception as exc:  # noqa: BLE001
            raise self.erro(exc, acao=acao) from exc
        if resposta.status == 404:
            raise ErroNaoEncontrado(f"FastCine nao encontrou o titulo ({acao})")
        if resposta.status == 410:
            raise ErroProvedor(
                self.nome,
                f"{acao}: link expirado no FastCine (HTTP 410)",
                detalhe="os tokens de playback do FastCine sao temporarios",
            )
        if resposta.status == 429:
            raise ErroProvedor(
                self.nome,
                f"{acao}: FastCine limitou as requisicoes (HTTP 429)",
                detalhe="aguarde alguns instantes antes de tentar novamente",
            )
        if not resposta.ok:
            detalhe = ""
            if isinstance(resposta.dados, dict):
                detalhe = str(resposta.dados.get("error") or resposta.dados.get("erro") or "")
            raise ErroProvedor(
                self.nome,
                f"{acao}: FastCine respondeu HTTP {resposta.status}",
                detalhe=detalhe or None,
            )
        if not isinstance(resposta.dados, dict):
            raise ErroProvedor(self.nome, f"{acao}: resposta veio em formato inesperado")
        return resposta.dados

    def _json(self, caminho: str, acao: str) -> dict:
        return self._requisitar(self._url(caminho), acao)

    def _cliente_tmdb(self) -> ClienteTMDB:
        if self._tmdb is None:
            self._tmdb = ClienteTMDB(self.config)
        return self._tmdb

    # -------------------------------------------------------------- saúde
    def _sondar_saude(self) -> dict:
        resposta = obter_json(
            f"{self._base()}/health",
            cabecalhos={"User-Agent": UA_NAVEGADOR},
            timeout=self.config.timeout_rede,
        )
        if resposta.status != 200 or not isinstance(resposta.dados, dict):
            raise ErroProvedor(self.nome, f"health respondeu HTTP {resposta.status}")
        dados = resposta.dados
        if not dados.get("ok"):
            raise ErroProvedor(self.nome, "health indicou servico indisponivel")
        return {"http": resposta.status, "versao": dados.get("version") or ""}

    # -------------------------------------------------------------- busca
    @staticmethod
    def _tipo_api(tipo: str | None) -> str:
        return "series" if str(tipo or "").lower() in {"tv", "serie", "series", "show"} else "movie"

    @staticmethod
    def _tipo_canonico(tipo: Any) -> str:
        return "tv" if str(tipo or "").lower() in {"series", "tv", "serie", "show"} else "movie"

    @staticmethod
    def _ano(valor: Any) -> int | None:
        achado = re.search(r"(18|19|20)\d{2}", str(valor or ""))
        return ano_valido(achado.group(0)) if achado else None

    def _item(self, meta: Any) -> ItemBusca | None:
        if not isinstance(meta, dict):
            return None
        ref_id = str(meta.get("id") or "").strip()
        if not ref_id.startswith("fc:"):
            return None
        tipo = self._tipo_canonico(meta.get("type"))
        titulo = str(meta.get("name") or meta.get("title") or "").strip()
        if not titulo:
            return None
        return ItemBusca(
            provedor=self.nome,
            ref=Referencia(self.nome, ref_id, tipo=tipo),
            titulo=titulo,
            ano=self._ano(meta.get("releaseInfo") or meta.get("released")),
            tipo=tipo,
            poster=str(meta.get("poster") or ""),
            nota=flutuante(meta.get("imdbRating")),
            sinopse=limpar_html(str(meta.get("description") or "")),
            extras={"id_nativo": ref_id},
        )

    def buscar(self, consulta: str, limite: int = 10) -> list[ItemBusca]:
        from urllib.parse import quote

        texto = str(consulta or "").strip()
        if not texto:
            return []
        limite = max(1, min(int(limite or self.config.limite_por_provedor), 50))
        saida: list[ItemBusca] = []
        vistos: set[str] = set()
        erros: list[Exception] = []
        for tipo_api in ("movie", "series"):
            caminho = (
                f"catalog/{tipo_api}/fc_busca/search={quote(texto, safe='')}.json"
            )
            try:
                dados = self._json(caminho, f"busca {tipo_api}")
            except ErroNaoEncontrado:
                continue
            except Exception as exc:  # noqa: BLE001
                erros.append(exc)
                continue
            metas = dados.get("metas") if isinstance(dados.get("metas"), list) else []
            for meta in metas:
                item = self._item(meta)
                if item is None or item.ref.id in vistos:
                    continue
                vistos.add(item.ref.id)
                saida.append(item)
        if not saida and erros:
            primeiro = erros[0]
            if isinstance(primeiro, (ErroNaoEncontrado, ErroProvedor)):
                raise primeiro
            raise self.erro(primeiro, acao="busca")
        alvo = normalizar_texto(texto)
        saida.sort(key=lambda item: -similaridade(alvo, item.titulo))
        return saida[:limite]

    # ---------------------------------------------------------- metadados
    def _titulo_de_meta(self, meta: dict, ref: Referencia) -> Titulo:
        tipo = self._tipo_canonico(meta.get("type") or ref.tipo)
        videos = meta.get("videos") if isinstance(meta.get("videos"), list) else []
        temporadas = sorted({
            inteiro(video.get("season"))
            for video in videos
            if isinstance(video, dict) and inteiro(video.get("season")) is not None
        })
        episodios: list[Episodio] = []
        escolhida = ref.temporada
        if tipo == "tv" and escolhida is None:
            escolhida = temporadas[0] if temporadas else 1
        for video in videos:
            if not isinstance(video, dict):
                continue
            temporada = inteiro(video.get("season"))
            numero = inteiro(video.get("episode"))
            if temporada is None or numero is None:
                continue
            if escolhida is not None and temporada != escolhida:
                continue
            video_id = str(video.get("id") or f"{ref.id}:{temporada}:{numero}")
            episodios.append(
                Episodio(
                    numero=numero,
                    titulo=str(video.get("title") or video.get("name") or f"Episodio {numero}"),
                    temporada=temporada,
                    poster=str(video.get("thumbnail") or ""),
                    ref=Referencia(self.nome, video_id, tipo=tipo, temporada=temporada, episodio=numero),
                    extras={
                        "sinopse": limpar_html(str(video.get("overview") or "")),
                        "lancamento": video.get("released"),
                    },
                )
            )
        episodios.sort(key=lambda ep: (ep.temporada or 0, ep.numero))
        duracao_achada = re.search(r"(\d+)", str(meta.get("runtime") or ""))
        duracao = inteiro(duracao_achada.group(1)) if duracao_achada else None
        trailer = ""
        trailers = meta.get("trailers") if isinstance(meta.get("trailers"), list) else []
        for item in trailers:
            if isinstance(item, dict) and item.get("source"):
                trailer = f"https://www.youtube.com/watch?v={item['source']}"
                break
        diretores = meta.get("director") if isinstance(meta.get("director"), list) else []
        elenco = [str(nome) for nome in (meta.get("cast") or []) if str(nome).strip()]
        return Titulo(
            provedor=self.nome,
            ref=Referencia(self.nome, ref.id, tipo=tipo, temporada=escolhida if tipo == "tv" else None),
            titulo=str(meta.get("name") or meta.get("title") or ""),
            titulo_original=str(meta.get("originalName") or meta.get("name") or ""),
            ano=self._ano(meta.get("releaseInfo") or meta.get("released")),
            tipo=tipo,
            poster=str(meta.get("poster") or ""),
            fundo=str(meta.get("background") or ""),
            sinopse=limpar_html(str(meta.get("description") or "")),
            nota=flutuante(meta.get("imdbRating")),
            generos=[str(g) for g in (meta.get("genres") or []) if str(g).strip()],
            duracao_min=duracao,
            temporadas=temporadas,
            temporada=escolhida if tipo == "tv" else None,
            episodios=episodios,
            elenco=elenco[:20],
            extras={
                "id_nativo": ref.id,
                "diretor": [str(d) for d in diretores],
                "trailer": trailer,
            },
        )

    def detalhar(self, ref: Referencia) -> Titulo:
        tipo_api = self._tipo_api(ref.tipo)
        from urllib.parse import quote

        dados = self._json(
            f"meta/{tipo_api}/{quote(ref.id, safe=':')}.json",
            "metadados",
        )
        meta = dados.get("meta")
        if not isinstance(meta, dict):
            raise ErroNaoEncontrado(f"FastCine nao encontrou os metadados de {ref.id}")
        return self._titulo_de_meta(meta, ref)

    # --------------------------------------------------------- reprodução
    @staticmethod
    def _qualidade(rotulo: str) -> int | None:
        texto = normalizar_texto(rotulo)
        if "4k" in texto or "uhd" in texto or "2160" in texto:
            return 2160
        if "full hd" in texto or "fhd" in texto or "1080" in texto:
            return 1080
        if "720" in texto:
            return 720
        if "480" in texto:
            return 480
        return None

    @staticmethod
    def _id_episodio(ref: Referencia, temporada: int | None, episodio: int | None) -> str:
        if ref.tipo != "tv":
            return ref.id
        season = temporada or ref.temporada or 1
        episode = episodio or ref.episodio or 1
        partes = ref.id.split(":")
        base = ref.id
        if len(partes) >= 4 and partes[-1].isdigit() and partes[-2].isdigit():
            # O ID de um vídeo do /meta já termina em temporada:episódio.
            base = ":".join(partes[:-2])
        return f"{base}:{season}:{episode}"

    def reproduzir(
        self,
        ref: Referencia,
        temporada: int | None = None,
        episodio: int | None = None,
        qualidade: int | None = None,
        audio: str | None = None,
    ) -> Reproducao:
        tipo_api = self._tipo_api(ref.tipo)
        media_id = self._id_episodio(ref, temporada, episodio)
        from urllib.parse import quote

        dados = self._json(
            f"stream/{tipo_api}/{quote(media_id, safe=':')}.json",
            "reproducao",
        )
        streams = dados.get("streams") if isinstance(dados.get("streams"), list) else []
        faixas: list[Faixa] = []
        for stream in streams:
            if not isinstance(stream, dict):
                continue
            url = str(stream.get("url") or "").strip()
            if not url.startswith(("http://", "https://")):
                continue
            title = str(stream.get("title") or stream.get("name") or "")
            linhas = [linha.strip() for linha in title.splitlines() if linha.strip()]
            primeira = linhas[0] if linhas else ""
            fonte = linhas[1] if len(linhas) > 1 else ""
            audio_faixa = detectar_audio(title, stream.get("name"))
            rotulo = " · ".join(parte for parte in (primeira, fonte) if parte)
            if not rotulo:
                rotulo = str(stream.get("name") or "FastCine")
            audios = (
                [{"tipo": audio_faixa, "rotulo": primeira or str(audio_faixa)}]
                if audio_faixa else []
            )
            hints = stream.get("behaviorHints") if isinstance(stream.get("behaviorHints"), dict) else {}
            faixas.append(
                Faixa(
                    provedor=self.nome,
                    url=url,
                    midia="mp4",
                    qualidade=self._qualidade(primeira or title),
                    rotulo=rotulo,
                    audios=audios,
                    cabecalhos={"User-Agent": UA_NAVEGADOR},
                    extras={
                        "fonte": fonte,
                        "binge_group": hints.get("bingeGroup") or "",
                        "not_web_ready": booleano(hints.get("notWebReady")),
                        "audio_nome": primeira,
                    },
                )
            )
        if qualidade:
            faixas.sort(key=lambda faixa: abs((faixa.qualidade or 0) - int(qualidade)))
        if audio:
            preferido = normalizar_audio(audio)
            if preferido:
                faixas.sort(key=lambda faixa: 0 if preferido in [a.get("tipo") for a in faixa.audios] else 1)
        return Reproducao(
            provedor=self.nome,
            ref=ref.com(temporada=temporada, episodio=episodio),
            titulo=ref.id,
            faixas=faixas,
            audios=[{"tipo": tipo, "rotulo": tipo} for tipo in sorted({a.get("tipo") for f in faixas for a in f.audios if a.get("tipo")})],
            avisos=[] if faixas else ["FastCine nao devolveu fontes para este titulo."],
            extras={"id_nativo": media_id},
        )

    # ------------------------------------------------------------ resolução
    def _dados_tmdb(self, tmdb_id: int, tipo: str) -> dict:
        try:
            return self._cliente_tmdb().detalhes(tmdb_id, tipo)
        except Exception:  # noqa: BLE001
            return {}

    def resolver_tmdb(
        self,
        tmdb_id: int,
        tipo: str,
        temporada: int | None = None,
        episodio: int | None = None,
    ) -> Referencia | None:
        tipo = normalizar_tipo(tipo) or "movie"
        titulo = ""
        ano = None
        entrada = self.grafo.obter(tmdb_id, tipo) if self.grafo is not None else None
        if isinstance(entrada, dict):
            titulo = str(entrada.get("titulo") or entrada.get("titulo_original") or "").strip()
            ano = ano_valido(entrada.get("ano"))
        if not titulo:
            dados = self._dados_tmdb(tmdb_id, tipo)
            titulo = str(dados.get("titulo") or dados.get("titulo_original") or "").strip()
            ano = ano_valido(dados.get("ano"))
        if not titulo:
            return None
        try:
            candidatos = self.buscar(titulo, limite=20)
        except Exception:  # noqa: BLE001
            return None
        alvo = normalizar_texto(titulo)
        melhores: list[tuple[float, ItemBusca]] = []
        for item in candidatos:
            if item.tipo != tipo:
                continue
            nota = similaridade(alvo, item.titulo)
            if ano and item.ano:
                if item.ano == ano:
                    nota += 0.35
                elif abs(item.ano - ano) <= 1:
                    nota += 0.1
                else:
                    nota -= 0.25
            if nota >= 0.78:
                melhores.append((nota, item))
        if not melhores:
            return None
        melhores.sort(key=lambda par: (-par[0], par[1].ano or 0))
        escolhido = melhores[0][1]
        return escolhido.ref.com(temporada=temporada, episodio=episodio)
