"""Registro central: configuração, provedores, grafo e camada de fusão."""

from __future__ import annotations

from typing import Any

from .config import Configuracao, PROVEDORES_CONHECIDOS
from .erros import ErroValidacao
from .favoritos import Favoritos
from .fusao import (
    BuscaUnificada,
    Comparador,
    FusaoReproducao,
    FusaoTitulos,
    Historico,
    Identidade,
    MatrizDisponibilidade,
    Saude,
)
from .preferencias import Preferencias
from .provedores import PROVEDORES
from .tmdb import ClienteTMDB, Grafo


class Registro:
    """Ponto único de acesso a tudo; o servidor e a CLI usam esta classe."""

    def __init__(self, config: Configuracao | None = None, provedores: dict | None = None):
        self.config = config or Configuracao()
        self.config.garantir_pastas()
        self.grafo = Grafo(self.config.caminho("vinculos.json"))
        self.grafo.carregar()
        self.tmdb = ClienteTMDB(self.config)
        self.historico = Historico(self.config)
        self.preferencias = Preferencias(self.config)
        self.favoritos = Favoritos(self.config)
        if provedores is None:
            ativos = [nome for nome in self.config.provedores if nome in PROVEDORES]
            if not ativos:
                ativos = list(PROVEDORES)
            self._provedores = {
                nome: PROVEDORES[nome](self.config, self.grafo)
                for nome in ativos
            }
        else:
            self._provedores = dict(provedores)
        self.busca = BuscaUnificada(self)
        self.titulos = FusaoTitulos(self)
        self.reproducao = FusaoReproducao(self, self.historico)
        self.comparador = Comparador(self)
        self.disponibilidade = MatrizDisponibilidade(self)
        self.identidade = Identidade(self)
        self.saude = Saude(self)
        if self.config.sincronizar_ao_iniciar:
            self.sincronizar()

    # ----------------------------------------------------------- provedores
    @property
    def provedores(self) -> dict[str, Any]:
        return self._provedores

    def provedor(self, nome: str):
        chave = str(nome or "").strip().lower()
        if chave not in self._provedores:
            raise ErroValidacao(
                f"provedor desconhecido: {nome}",
                detalhe="validos: " + ", ".join(self._provedores),
            )
        return self._provedores[chave]

    def selecionar(self, nomes: list[str] | str | None = None) -> list[str]:
        if not nomes:
            return list(self._provedores)
        if isinstance(nomes, str):
            nomes = [parte for parte in nomes.replace(",", " ").split() if parte]
        saida: list[str] = []
        for nome in nomes:
            chave = str(nome).strip().lower()
            if chave not in self._provedores:
                raise ErroValidacao(
                    f"provedor desconhecido: {nome}",
                    detalhe="validos: " + ", ".join(self._provedores),
                )
            if chave not in saida:
                saida.append(chave)
        return saida or list(self._provedores)

    def ordem_provedores(self, nomes: list[str]) -> list[str]:
        preferencia = [nome for nome in self.config.preferencia if nome in nomes]
        restantes = [nome for nome in nomes if nome not in preferencia]
        ordem_conhecida = [nome for nome in PROVEDORES_CONHECIDOS if nome in restantes]
        extras = sorted(nome for nome in restantes if nome not in ordem_conhecida)
        return preferencia + ordem_conhecida + extras

    def disponiveis(self) -> list[dict]:
        return [
            {
                "nome": nome,
                "rotulo": provedor.rotulo,
                "disponivel": provedor.disponivel,
                "dependencias": list(provedor.dependencias),
            }
            for nome, provedor in self._provedores.items()
        ]

    # ----------------------------------------------------------- integração
    def sincronizar(self, incluir_exemplos: bool = True) -> dict:
        return self.grafo.sincronizar(self._provedores, incluir_exemplos=incluir_exemplos)

    def estatisticas(self) -> dict:
        return {
            "grafo": self.grafo.estatisticas(),
            "historico": self.historico.resumo(),
            "preferencias": self.preferencias.para_dict(),
            "favoritos": self.favoritos.resumo(),
            "provedores": {
                nome: {"rotulo": provedor.rotulo, "disponivel": provedor.disponivel}
                for nome, provedor in self._provedores.items()
            },
            "tmdb": {"configurado": self.tmdb.configurado},
        }