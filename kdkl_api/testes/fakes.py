"""Provedores falsos para testar a fusão sem tocar na rede."""

from __future__ import annotations

from pathlib import Path

from ..config import Configuracao
from ..erros import ErroProvedor
from ..modelos import Episodio, Faixa, ItemBusca, Referencia, Reproducao, Titulo
from ..provedores.base import Provedor
from ..registro import Registro
from ..util import normalizar_texto, similaridade


CATALOGO_MATRIX = {
    "id": "a1",
    "titulo": "Matrix",
    "ano": 1999,
    "tipo": "movie",
    "sinopse": "Um programador descobre que o mundo e uma simulacao.",
    "nota": 8.7,
    "generos": ["Acao", "Ficcao"],
    "faixas": [
        ("http://falso.invalido/alfa/matrix-1080.m3u8", 1080),
        ("http://falso.invalido/alfa/matrix-720.m3u8", 720),
    ],
}

CATALOGO_MATRIX_B = {
    "id": "b1",
    "titulo": "Matrix",
    "ano": 1999,
    "tipo": "movie",
    "sinopse": "Sinopse mais longa do segundo catalogo sobre a Matrix.",
    "nota": 8.8,
    "generos": ["Ficcao", "Aventura"],
    "faixas": [("http://falso.invalido/beta/matrix-2160.mp4", 2160)],
}

CATALOGO_SERIE = {
    "id": "s1",
    "titulo": "Supernatural",
    "ano": 2005,
    "tipo": "tv",
    "sinopse": "Dois irmaos cacam fantasmas.",
    "nota": 8.3,
    "generos": ["Drama", "Fantasia"],
    "temporadas": {1: 22, 2: 22},
    "faixas": [("http://falso.invalido/beta/sp-1080.m3u8", 1080)],
}


CATALOGO_MATRIX_GAMA = {
    "id": "g1",
    "titulo": "Matrix",
    "ano": 1999,
    "tipo": "movie",
    "sinopse": "Terceira fonte do mesmo filme.",
    "nota": 8.6,
    "generos": ["Acao"],
    "faixas": [("http://falso.invalido/gama/matrix-1080.m3u8", 1080)],
}

class ProvedorFake(Provedor):
    nome = "fake"
    rotulo = "Provedor Falso"
    dependencias = ()

    def __init__(self, config, grafo, nome="fake", catalogo=None, falhar=False):
        super().__init__(config, grafo)
        self.nome = nome
        self.rotulo = f"Falso {nome}"
        self.falhar = falhar
        self.catalogo = {item["id"]: item for item in (catalogo or [])}
        self.progressos = []
        self.buscas = 0
        self.reproducoes = 0

    def _item(self, ref: Referencia) -> dict:
        item = self.catalogo.get(str(ref.id))
        if not item:
            raise ErroProvedor(self.nome, f"id {ref.id} nao existe no catalogo falso")
        return item

    def buscar(self, consulta: str, limite: int = 10) -> list[ItemBusca]:
        self.buscas += 1
        alvo = normalizar_texto(consulta)
        saida = []
        for item in self.catalogo.values():
            titulo = normalizar_texto(item["titulo"])
            if alvo and (alvo in titulo or similaridade(alvo, titulo) >= 0.8):
                saida.append(ItemBusca(
                    provedor=self.nome,
                    ref=Referencia(self.nome, item["id"], tipo=item.get("tipo", "movie")),
                    titulo=item["titulo"],
                    ano=item.get("ano"),
                    tipo=item.get("tipo"),
                    poster=item.get("poster", ""),
                    nota=item.get("nota"),
                ))
        return saida[:limite]

    def detalhar(self, ref: Referencia) -> Titulo:
        item = self._item(ref)
        tipo = item.get("tipo", "movie")
        temporada = ref.temporada
        if tipo == "tv" and temporada is None:
            temporada = min(item.get("temporadas") or {1: 0})
        episodios = []
        if tipo == "tv" and temporada is not None:
            total = (item.get("temporadas") or {}).get(temporada, 0)
            episodios = [
                Episodio(
                    numero=numero,
                    titulo=f"Episodio {numero}",
                    temporada=temporada,
                    ref=ref.com(temporada=temporada, episodio=numero),
                )
                for numero in range(1, total + 1)
            ]
        return Titulo(
            provedor=self.nome,
            ref=ref.com(temporada=temporada),
            titulo=item["titulo"],
            ano=item.get("ano"),
            tipo=tipo,
            sinopse=item.get("sinopse", ""),
            nota=item.get("nota"),
            generos=list(item.get("generos") or []),
            temporadas=sorted((item.get("temporadas") or {}).keys()),
            temporada=temporada,
            episodios=episodios,
        )

    def reproduzir(self, ref, temporada=None, episodio=None, qualidade=None, audio=None) -> Reproducao:
        self.reproducoes += 1
        if self.falhar:
            raise ErroProvedor(self.nome, "falha simulada de proposito")
        item = self._item(ref)
        audios = item.get("audios") or {}
        faixas = [
            Faixa(
                self.nome, url, qualidade=valor, rotulo=f"{valor}p",
                audios=[{"tipo": audios[url]}] if audios.get(url) else [],
            )
            for url, valor in item.get("faixas") or []
        ]
        return Reproducao(self.nome, ref.com(temporada=temporada, episodio=episodio), item["titulo"], faixas)

    def verificar(self, faixa):
        return {"ok": True, "status": 206, "tipo": "application/vnd.apple.mpegurl", "latencia_ms": 12}

    def registrar_progresso(self, ref, temporada, episodio, posicao, duracao):
        self.progressos.append({
            "ref": ref.para_dict(),
            "temporada": temporada,
            "episodio": episodio,
            "posicao": posicao,
            "duracao": duracao,
        })
        return {"suportado": True, "ok": True, "posicao": posicao}


def config_teste(tmp: Path) -> Configuracao:
    return Configuracao(
        raiz=tmp,
        dados=tmp / "dados",
        fornecedores=tmp / "fornecedores",
        preferencia=("alfa", "beta", "gama"),
        timeout_rede=3.0,
        timeout_probe=1.0,
        paralelo=True,
        verificar_streams=False,
        sincronizar_ao_iniciar=False,
        tmdb_chave=None,
        tmdb_token=None,
    )


def criar_registro(tmp: Path, provedores: dict) -> Registro:
    return Registro(config_teste(tmp), provedores=provedores)