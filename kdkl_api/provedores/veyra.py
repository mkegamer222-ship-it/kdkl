"""Adaptador do Veyra 2.1.5 (addon Stremio com IDs TMDB e links assinados).

O Veyra não oferece busca textual nos catálogos de filmes/séries; o adaptador
indexa uma quantidade limitada de páginas dos catálogos populares/recentes e
também aceita IDs `tmdb:` para que a fusão resolva títulos conhecidos por
outros provedores sem depender dessa busca.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any

from ..erros import ErroNaoEncontrado, ErroProvedor
from ..modelos import Episodio, Faixa, ItemBusca, Referencia, Reproducao, Titulo, normalizar_tipo
from ..util import (
    ano_valido,
    booleano,
    detectar_audio,
    detectar_qualidade,
    executar_paralelo,
    flutuante,
    inferir_midia,
    inteiro,
    limpar_html,
    normalizar_audio,
    normalizar_texto,
    similaridade,
)
from ._http import obter_json
from .base import Provedor

BASE_PADRAO = "https://veyra.shardweb.app"
CHAVE_PADRAO = "4kXa2UP7zieUbPIdcAmRmXDDSNJSgoTzRKRQ4OiQ"
CONFIG_PADRAO = "auto"
UA_NAVEGADOR = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125 Safari/537.36"
CATALOGOS = (
    ("movie", "veyra_filmes_populares"),
    ("movie", "veyra_filmes_recentes"),
    ("series", "veyra_series_populares"),
    ("series", "veyra_series_recentes"),
)
SCHEMA_CATALOGO = 2


class ProvedorVeyra(Provedor):
    """Integra catálogo, metadados e streams assinados do Veyra."""

    nome = "veyra"
    rotulo = "Veyra 2.1.5"
    dependencias = ()
    resolver_tmdb_direto = True

    def __init__(self, config, grafo):
        super().__init__(config, grafo)
        self._catalogo_mem: list[dict] | None = None
        self._catalogo_ts = 0.0

    # ------------------------------------------------------------- acesso
    def _base(self) -> str:
        return str(self.config.veyra_base or BASE_PADRAO).rstrip("/")

    def _config(self) -> str:
        return str(self.config.veyra_config or CONFIG_PADRAO).strip() or CONFIG_PADRAO

    def _chave(self) -> str:
        return str(self.config.veyra_chave or CHAVE_PADRAO).strip()

    def _prefixo(self) -> str:
        from urllib.parse import quote

        chave = self._chave()
        if not chave:
            raise ErroProvedor(
                self.nome,
                "chave do Veyra nao configurada",
                detalhe="defina KDKL_VEYRA_KEY com a chave do seu link pessoal",
            )
        return f"{self._config()}~{quote(chave, safe='')}"

    def _url(self, caminho: str) -> str:
        return f"{self._base()}/{self._prefixo()}/{caminho.lstrip('/')}"

    def _requisitar(self, url: str, acao: str) -> dict:
        try:
            resposta = obter_json(
                url,
                cabecalhos={"User-Agent": UA_NAVEGADOR},
                timeout=self.config.timeout_rede,
            )
        except Exception as exc:  # noqa: BLE001
            raise self.erro(exc, acao=acao) from exc
        corpo = resposta.dados if isinstance(resposta.dados, dict) else {}
        codigo = str(corpo.get("codigo") or "")
        if resposta.status == 404:
            raise ErroNaoEncontrado(f"Veyra nao encontrou o titulo ({acao})")
        if resposta.status == 403:
            if codigo in {"invalido", "chave_invalida", "link_invalido"}:
                raise ErroProvedor(
                    self.nome,
                    f"{acao}: link do Veyra expirado ou invalido",
                    detalhe="os links sao assinados e duram 48 horas",
                )
            raise ErroProvedor(
                self.nome,
                f"{acao}: chave do Veyra recusada (HTTP 403)",
                detalhe=str(corpo.get("erro") or corpo.get("err") or "confira KDKL_VEYRA_KEY"),
            )
        if resposta.status == 429:
            raise ErroProvedor(
                self.nome,
                f"{acao}: IP em quarentena no Veyra (HTTP 429)",
                detalhe="varias tentativas sem chave valida; aguarde antes de tentar novamente",
            )
        if not resposta.ok:
            detalhe = str(corpo.get("erro") or corpo.get("err") or corpo.get("detail") or "")
            if resposta.dados is None and resposta.texto:
                detalhe = detalhe or "resposta nao-JSON (upstream indisponivel)"
            raise ErroProvedor(
                self.nome,
                f"{acao}: Veyra respondeu HTTP {resposta.status}",
                detalhe=detalhe or None,
            )
        if not isinstance(resposta.dados, dict):
            raise ErroProvedor(
                self.nome,
                f"{acao}: Veyra devolveu uma resposta nao-JSON",
                detalhe="o upstream pode estar temporariamente indisponivel",
            )
        return resposta.dados

    def _json(self, caminho: str, acao: str) -> dict:
        return self._requisitar(self._url(caminho), acao)

    # -------------------------------------------------------------- saúde
    def _sondar_saude(self) -> dict:
        resposta = obter_json(
            f"{self._base()}/status",
            cabecalhos={"User-Agent": UA_NAVEGADOR},
            timeout=self.config.timeout_rede,
        )
        if resposta.status != 200 or not isinstance(resposta.dados, dict):
            raise ErroProvedor(self.nome, f"status respondeu HTTP {resposta.status}")
        dados = resposta.dados
        if not dados.get("configurado"):
            raise ErroProvedor(self.nome, "status indicou servico nao configurado")
        return {
            "http": resposta.status,
            "carregado": bool(dados.get("carregado")),
            "filmes": inteiro(dados.get("total_filmes")),
            "series": inteiro(dados.get("total_series")),
            "fontes_ok": inteiro(dados.get("fontes_ok")),
            "fontes_total": inteiro(dados.get("fontes_total")),
        }

    # ------------------------------------------------------------ catálogo
    @staticmethod
    def _tipo_api(tipo: Any) -> str:
        return "series" if str(tipo or "").lower() in {"tv", "serie", "series", "show"} else "movie"

    @staticmethod
    def _tipo_canonico(tipo: Any) -> str:
        return "tv" if str(tipo or "").lower() in {"series", "tv", "serie", "show"} else "movie"

    @staticmethod
    def _ano(valor: Any) -> int | None:
        achado = re.search(r"(18|19|20)\d{2}", str(valor or ""))
        return ano_valido(achado.group(0)) if achado else None

    def _cache_path(self) -> Path:
        assinatura = hashlib.sha1(
            f"{self._base()}|{self._config()}|{self._chave()}".encode("utf-8")
        ).hexdigest()[:10]
        return self.config.caminho("cache", f"veyra_catalogo_{assinatura}.json")

    def _ler_cache(self) -> tuple[list[dict], float]:
        arquivo = self._cache_path()
        if not arquivo.exists():
            return [], 0.0
        try:
            dados = json.loads(arquivo.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return [], 0.0
        if not isinstance(dados, dict) or dados.get("schema") != SCHEMA_CATALOGO:
            return [], 0.0
        itens = dados.get("itens") if isinstance(dados.get("itens"), list) else []
        try:
            criado = float(dados.get("criado") or 0)
        except (TypeError, ValueError):
            criado = 0.0
        validos = [
            item for item in itens
            if isinstance(item, dict) and str(item.get("id") or "").startswith("veyra:")
        ]
        return validos, criado

    def _guardar_cache(self, itens: list[dict]) -> None:
        arquivo = self._cache_path()
        try:
            arquivo.parent.mkdir(parents=True, exist_ok=True)
            temporario = arquivo.with_name(arquivo.name + ".tmp")
            temporario.write_text(
                json.dumps(
                    {"schema": SCHEMA_CATALOGO, "criado": time.time(), "itens": itens},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            os.replace(temporario, arquivo)
        except OSError:
            return

    def _pagina(self, tipo_api: str, catalogo: str, pagina: int) -> list[dict]:
        sufixo = f"/skip={pagina * 100}" if pagina > 0 else ""
        dados = self._json(
            f"catalog/{tipo_api}/{catalogo}{sufixo}.json",
            f"catalogo {catalogo}",
        )
        metas = dados.get("metas") if isinstance(dados.get("metas"), list) else []
        return [meta for meta in metas if isinstance(meta, dict)]

    def _coletar(self) -> list[dict]:
        paginas = max(1, min(int(self.config.veyra_paginas or 1), 10))
        itens: dict[str, dict] = {}
        ultimo_erro = ""
        for pagina in range(paginas):
            tarefas = {
                f"{tipo_api}|{catalogo}|{pagina}": (
                    lambda t=tipo_api, c=catalogo, p=pagina: self._pagina(t, c, p)
                )
                for tipo_api, catalogo in CATALOGOS
            }
            resultados, erros = executar_paralelo(
                tarefas,
                timeout=max(5.0, self.config.timeout_rede + 5.0),
            )
            if erros:
                ultimo_erro = "; ".join(erros.values())
            for chave, metas in resultados.items():
                tipo_api, catalogo, _ = chave.split("|", 2)
                tipo = self._tipo_canonico(tipo_api)
                for meta in metas:
                    ref_id = str(meta.get("id") or "").strip()
                    nome = str(meta.get("name") or "").strip()
                    if not ref_id.startswith("veyra:") or not nome:
                        continue
                    itens[ref_id] = {
                        "id": ref_id,
                        "tipo": tipo,
                        "nome": nome,
                        "ano": self._ano(meta.get("releaseInfo")),
                        "poster": str(meta.get("poster") or ""),
                        "nota": None,
                        "sinopse": limpar_html(str(meta.get("description") or "")),
                        "catalogo": catalogo,
                    }
            if not any(resultados.get(f"{t}|{c}|{pagina}") for t, c in CATALOGOS):
                break
        if not itens and ultimo_erro:
            raise ErroProvedor(self.nome, f"catalogo indisponivel: {ultimo_erro}")
        return list(itens.values())

    def _catalogo(self) -> list[dict]:
        with self._trava:
            if self._catalogo_mem is not None:
                return self._catalogo_mem
            itens, criado = self._ler_cache()
            if itens and time.time() - criado <= max(0, int(self.config.veyra_cache_ttl or 0)):
                self._catalogo_mem = itens
                self._catalogo_ts = criado
                return itens
            try:
                novos = self._coletar()
            except Exception:
                if itens:
                    self._catalogo_mem = itens
                    self._catalogo_ts = criado
                    return itens
                raise
            if novos:
                self._guardar_cache(novos)
                self._catalogo_mem = novos
                self._catalogo_ts = time.time()
                return novos
            if itens:
                self._catalogo_mem = itens
                self._catalogo_ts = criado
                return itens
            return []

    def buscar(self, consulta: str, limite: int = 10) -> list[ItemBusca]:
        texto = str(consulta or "").strip()
        if not texto:
            return []
        limite = max(1, min(int(limite or self.config.limite_por_provedor), 50))
        alvo = normalizar_texto(texto)
        itens = self._catalogo()
        encontrados: list[tuple[float, dict]] = []
        for item in itens:
            nome = normalizar_texto(str(item.get("nome") or ""))
            if not nome:
                continue
            nota = similaridade(alvo, nome)
            if alvo in nome:
                nota = max(nota, 1.0 + min(len(alvo) / max(len(nome), 1), 0.5))
            if nota < 0.45:
                continue
            encontrados.append((nota, item))
        encontrados.sort(key=lambda par: (-par[0], -(par[1].get("ano") or 0)))
        saida: list[ItemBusca] = []
        for _, item in encontrados[:limite]:
            tipo = self._tipo_canonico(item.get("tipo"))
            saida.append(
                ItemBusca(
                    provedor=self.nome,
                    ref=Referencia(self.nome, str(item["id"]), tipo=tipo),
                    titulo=str(item.get("nome") or ""),
                    ano=ano_valido(item.get("ano")),
                    tipo=tipo,
                    poster=str(item.get("poster") or ""),
                    nota=flutuante(item.get("nota")),
                    sinopse=str(item.get("sinopse") or ""),
                    extras={"id_nativo": item["id"], "catalogo": item.get("catalogo") or ""},
                )
            )
        return saida

    # ---------------------------------------------------------- metadados
    def _titulo_de_meta(self, meta: dict, ref: Referencia) -> Titulo:
        tipo = self._tipo_canonico(meta.get("type") or ref.tipo)
        videos = meta.get("videos") if isinstance(meta.get("videos"), list) else []
        temporadas = sorted({
            inteiro(video.get("season"))
            for video in videos
            if isinstance(video, dict) and inteiro(video.get("season")) is not None
        })
        escolhida = ref.temporada
        if tipo == "tv" and escolhida is None:
            escolhida = temporadas[0] if temporadas else 1
        episodios: list[Episodio] = []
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
                    extras={"lancamento": video.get("released")},
                )
            )
        episodios.sort(key=lambda ep: (ep.temporada or 0, ep.numero))
        duracao_achada = re.search(r"(\d+)", str(meta.get("runtime") or ""))
        duracao = inteiro(duracao_achada.group(1)) if duracao_achada else None
        diretores = meta.get("director") if isinstance(meta.get("director"), list) else []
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
            elenco=[str(nome) for nome in (meta.get("cast") or []) if str(nome).strip()][:20],
            extras={
                "id_nativo": ref.id,
                "diretor": [str(d) for d in diretores],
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
            raise ErroNaoEncontrado(f"Veyra nao encontrou os metadados de {ref.id}")
        return self._titulo_de_meta(meta, ref)

    # --------------------------------------------------------- reprodução
    @staticmethod
    def _id_stream(ref: Referencia, temporada: int | None, episodio: int | None) -> str:
        if ref.tipo != "tv" or ":c:" in ref.id:
            return ref.id
        season = temporada or ref.temporada or 1
        episode = episodio or ref.episodio or 1
        partes = ref.id.split(":")
        base = ref.id
        if len(partes) >= 6 and partes[-1].isdigit() and partes[-2].isdigit():
            base = ":".join(partes[:-2])
        elif len(partes) >= 4 and ref.id.startswith("tmdb:") and partes[-1].isdigit() and partes[-2].isdigit():
            base = ":".join(partes[:-2])
        return f"{base}:{season}:{episode}"

    @staticmethod
    def _tamanho(texto: str) -> int | None:
        achado = re.search(r"([0-9]+(?:[.,][0-9]+)?)\s*(KB|MB|GB|TB)", texto or "", re.IGNORECASE)
        if not achado:
            return None
        try:
            numero = float(achado.group(1).replace(",", "."))
        except ValueError:
            return None
        multiplicador = {
            "KB": 1024,
            "MB": 1024 ** 2,
            "GB": 1024 ** 3,
            "TB": 1024 ** 4,
        }.get(achado.group(2).upper(), 1)
        return int(numero * multiplicador)

    @staticmethod
    def _expira(url: str) -> float | None:
        achado = re.search(r"\.(?:mp4|m3u8)\.(\d{9,12})\.", url or "")
        if not achado:
            achado = re.search(r"[?&]t=(\d{9,12})\.", url or "")
        if not achado:
            return None
        try:
            return float(achado.group(1))
        except ValueError:
            return None

    def reproduzir(
        self,
        ref: Referencia,
        temporada: int | None = None,
        episodio: int | None = None,
        qualidade: int | None = None,
        audio: str | None = None,
    ) -> Reproducao:
        tipo_api = self._tipo_api(ref.tipo)
        media_id = self._id_stream(ref, temporada, episodio)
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
            nome = str(stream.get("name") or "Veyra")
            descricao = str(stream.get("description") or "")
            hints = stream.get("behaviorHints") if isinstance(stream.get("behaviorHints"), dict) else {}
            grupo = str(hints.get("bingeGroup") or "")
            fonte = ""
            if grupo:
                partes_grupo = grupo.split("-")
                if len(partes_grupo) >= 2:
                    fonte = partes_grupo[1]
            if not fonte:
                for linha in descricao.splitlines():
                    if "🌐" in linha:
                        fonte = linha.split("🌐", 1)[1].strip()
                        break
            audio_faixa = detectar_audio(descricao, nome)
            qual = detectar_qualidade(nome) or detectar_qualidade(descricao)
            tamanho = self._tamanho(descricao)
            cabecalhos = {"User-Agent": UA_NAVEGADOR}
            faixas.append(
                Faixa(
                    provedor=self.nome,
                    url=url,
                    midia=inferir_midia(url),
                    qualidade=qual,
                    rotulo=" · ".join(
                        parte for parte in (nome, fonte, "Dublado" if audio_faixa == "dublado" else ("Legendado" if audio_faixa == "legendado" else ""))
                        if parte
                    ) or nome,
                    tamanho_bytes=tamanho,
                    expira_em=self._expira(url),
                    audios=(
                        [{"tipo": audio_faixa, "rotulo": audio_faixa}]
                        if audio_faixa else []
                    ),
                    cabecalhos=cabecalhos,
                    extras={
                        "fonte": fonte,
                        "binge_group": grupo,
                        "not_web_ready": booleano(hints.get("notWebReady")),
                        "descricao": descricao,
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
            audios=[
                {"tipo": tipo, "rotulo": tipo}
                for tipo in sorted({a.get("tipo") for f in faixas for a in f.audios if a.get("tipo")})
            ],
            avisos=[] if faixas else ["Veyra nao devolveu fontes para este titulo."],
            extras={"id_nativo": media_id},
        )

    # ------------------------------------------------------------ resolução
    def resolver_tmdb(
        self,
        tmdb_id: int,
        tipo: str,
        temporada: int | None = None,
        episodio: int | None = None,
    ) -> Referencia | None:
        if int(tmdb_id) <= 0:
            return None
        canonico = normalizar_tipo(tipo) or "movie"
        return Referencia(
            self.nome,
            f"tmdb:{int(tmdb_id)}",
            tipo=canonico,
            temporada=temporada,
            episodio=episodio,
        )
