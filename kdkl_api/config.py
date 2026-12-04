"""Configuração central da KDKL API.

Os valores vêm de variáveis de ambiente com prefixo ``KDKL_``. O prefixo
antigo ``API_UNIFICADA_`` continua aceito como alias de compatibilidade;
quando os dois existem, ``KDKL_`` vence. Nada é obrigatório: sem configuração
o projeto usa as pastas locais e os hosts públicos documentados pelos
pacotes originais.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from pathlib import Path

from .erros import ErroConfiguracao
from .util import normalizar_audio

RAIZ_PROJETO = Path(__file__).resolve().parent.parent
FORNECEDORES = RAIZ_PROJETO / "fornecedores"

PROVEDORES_CONHECIDOS = (
    "carnavalflicks",
    "pipocatube",
    "zapptv",
    "fenixflix",
    "fastcine",
    "veyra",
)


def _valor(nome: str) -> str | None:
    """Lê a variável nova e, se ela não existir, tenta o nome legado."""
    valor = os.environ.get(nome)
    if valor is not None and valor.strip():
        return valor
    if nome.startswith("KDKL_"):
        return os.environ.get("API_UNIFICADA_" + nome[5:])
    return valor


def _texto(nome: str, padrao: str | None = None) -> str | None:
    valor = _valor(nome)
    if valor is None or not valor.strip():
        return padrao
    return valor.strip()


def _booleano(nome: str, padrao: bool) -> bool:
    valor = _valor(nome)
    if valor is None:
        return padrao
    return valor.strip().lower() in {"1", "true", "sim", "yes", "on"}


def _inteiro(nome: str, padrao: int) -> int:
    valor = _valor(nome)
    try:
        return int(valor) if valor is not None else padrao
    except (TypeError, ValueError):
        return padrao


def _flutuante(nome: str, padrao: float) -> float:
    valor = _valor(nome)
    try:
        numero = float(valor) if valor is not None else padrao
    except (TypeError, ValueError):
        return padrao
    return numero if math.isfinite(numero) else padrao


def _lista(nome: str, padrao: tuple[str, ...]) -> tuple[str, ...]:
    valor = _valor(nome)
    if not valor:
        return padrao
    itens = tuple(item.strip() for item in valor.split(",") if item.strip())
    return itens or padrao


def _lista_inteiros(nome: str, padrao: tuple[int, ...]) -> tuple[int, ...]:
    valor = _valor(nome)
    if not valor:
        return padrao
    itens: list[int] = []
    for parte in valor.split(","):
        try:
            numero = int(parte.strip())
        except (TypeError, ValueError):
            continue
        if numero > 0 and numero not in itens:
            itens.append(numero)
    return tuple(itens) or padrao


@dataclass
class Configuracao:
    """Parâmetros de execução compartilhados por todos os módulos."""

    raiz: Path = RAIZ_PROJETO
    dados: Path = field(default_factory=lambda: RAIZ_PROJETO / "dados")
    fornecedores: Path = FORNECEDORES

    provedores: tuple[str, ...] = PROVEDORES_CONHECIDOS
    preferencia: tuple[str, ...] = PROVEDORES_CONHECIDOS

    prioridade_qualidade: tuple[int, ...] = (2160, 1080, 720, 480)
    prioridade_audio: tuple[str, ...] = ("dublado", "nacional", "legendado", "original")
    exigir_audio: bool = False

    timeout_rede: float = 20.0
    timeout_probe: float = 6.0
    bytes_probe: int = 1024
    limite_busca: int = 20
    limite_por_provedor: int = 10

    idioma_conteudo: str = "en-US"
    idioma_metadados: str = "pt-BR"

    tmdb_chave: str | None = None
    tmdb_token: str | None = None

    api_chave: str | None = None
    host: str = "127.0.0.1"
    porta: int = 8787
    sonda_privada: bool = False

    # Fronteira pública: a API externa nunca recebe KDKL_CHAVE.
    public_base_url: str | None = None
    embed_secret: str | None = None
    embed_token_ttl: int = 900
    embed_allowed_origins: tuple[str, ...] = ()
    public_rate_limit: int = 120
    public_rate_window: int = 60
    trust_proxy: bool = False

    paralelo: bool = True
    verificar_streams: bool = True
    sincronizar_ao_iniciar: bool = False
    incluir_exemplos: bool = True

    carnaval_host: str | None = None
    zapptv_base: str | None = None
    fenix_delay: float = 2.0
    fenix_cache_ttl: int = 21600

    fastcine_host: str | None = None
    fastcine_chave: str | None = None
    veyra_base: str | None = None
    veyra_chave: str | None = None
    veyra_config: str | None = None
    veyra_paginas: int = 1
    veyra_cache_ttl: int = 21600

    def caminho(self, *partes: str) -> Path:
        """Caminho dentro da pasta de dados (criada sob demanda)."""
        return self.dados.joinpath(*partes)

    def garantir_pastas(self) -> None:
        self.dados.mkdir(parents=True, exist_ok=True)
        (self.dados / "cache").mkdir(parents=True, exist_ok=True)

    @classmethod
    def de_ambiente(cls) -> "Configuracao":
        raiz = Path(_texto("KDKL_RAIZ", str(RAIZ_PROJETO)) or RAIZ_PROJETO)
        dados = Path(_texto("KDKL_DADOS", str(raiz / "dados")) or (raiz / "dados"))
        preferencia = _lista("KDKL_PREFERENCIA", PROVEDORES_CONHECIDOS)
        ativos = _lista("KDKL_PROVEDORES", PROVEDORES_CONHECIDOS)
        invalidos = sorted(set(preferencia + ativos) - set(PROVEDORES_CONHECIDOS))
        if invalidos:
            raise ErroConfiguracao(
                "provedor desconhecido na configuracao: " + ", ".join(invalidos),
                detalhe="validos: " + ", ".join(PROVEDORES_CONHECIDOS),
            )
        audio_configurado = tuple(
            tipo for tipo in (normalizar_audio(item) for item in _lista("KDKL_AUDIO", ("dublado", "nacional", "legendado", "original")))
            if tipo
        ) or ("dublado", "nacional", "legendado", "original")
        config = cls(
            raiz=raiz,
            dados=dados,
            fornecedores=Path(_texto("KDKL_FORNECEDORES", str(raiz / "fornecedores")) or (raiz / "fornecedores")),
            provedores=ativos,
            preferencia=preferencia,
            prioridade_qualidade=_lista_inteiros("KDKL_QUALIDADE", (2160, 1080, 720, 480)),
            prioridade_audio=audio_configurado,
            exigir_audio=_booleano("KDKL_EXIGIR_AUDIO", False),
            timeout_rede=_flutuante("KDKL_TIMEOUT", 20.0),
            timeout_probe=_flutuante("KDKL_TIMEOUT_PROBE", 6.0),
            bytes_probe=_inteiro("KDKL_BYTES_PROBE", 1024),
            limite_busca=_inteiro("KDKL_LIMITE_BUSCA", 20),
            limite_por_provedor=_inteiro("KDKL_LIMITE_PROVEDOR", 10),
            idioma_conteudo=_texto("KDKL_IDIOMA_CONTEUDO", "en-US") or "en-US",
            idioma_metadados=_texto("KDKL_IDIOMA_METADADOS", "pt-BR") or "pt-BR",
            tmdb_chave=_texto("TMDB_API_KEY") or _texto("KDKL_TMDB_CHAVE"),
            tmdb_token=_texto("TMDB_BEARER") or _texto("KDKL_TMDB_TOKEN"),
            api_chave=_texto("KDKL_CHAVE"),
            host=_texto("KDKL_HOST", "127.0.0.1") or "127.0.0.1",
            porta=_inteiro("KDKL_PORTA", 8787),
            sonda_privada=_booleano("KDKL_SONDA_PRIVADA", False),
            public_base_url=(
                _texto("KDKL_PUBLIC_BASE_URL") or _texto("RENDER_EXTERNAL_URL")
            ),
            embed_secret=_texto("KDKL_EMBED_SECRET"),
            embed_token_ttl=_inteiro("KDKL_EMBED_TOKEN_TTL", 900),
            embed_allowed_origins=_lista("KDKL_EMBED_ALLOWED_ORIGINS", ()),
            public_rate_limit=_inteiro("KDKL_PUBLIC_RATE_LIMIT", 120),
            public_rate_window=_inteiro("KDKL_PUBLIC_RATE_WINDOW", 60),
            trust_proxy=_booleano("KDKL_TRUST_PROXY", False),
            paralelo=_booleano("KDKL_PARALELO", True),
            verificar_streams=_booleano("KDKL_VERIFICAR", True),
            sincronizar_ao_iniciar=_booleano("KDKL_SINCRONIZAR", False),
            incluir_exemplos=_booleano("KDKL_INCLUIR_EXEMPLOS", True),
            carnaval_host=_texto("KDKL_CARNAVAL_HOST"),
            zapptv_base=_texto("KDKL_ZAPP_BASE"),
            fenix_delay=_flutuante("KDKL_FENIX_DELAY", 2.0),
            fenix_cache_ttl=_inteiro("KDKL_FENIX_CACHE_TTL", 21600),
            fastcine_host=_texto("KDKL_FASTCINE_HOST"),
            fastcine_chave=_texto("KDKL_FASTCINE_KEY"),
            veyra_base=_texto("KDKL_VEYRA_BASE"),
            veyra_chave=_texto("KDKL_VEYRA_KEY"),
            veyra_config=_texto("KDKL_VEYRA_CONFIG"),
            veyra_paginas=_inteiro("KDKL_VEYRA_PAGINAS", 1),
            veyra_cache_ttl=_inteiro("KDKL_VEYRA_CACHE_TTL", 21600),
        )
        config.validar()
        config.garantir_pastas()
        return config

    def validar(self) -> None:
        """Valida a configuracao final, inclusive depois de ajustes da CLI."""
        invalidos = sorted(set(self.provedores) | set(self.preferencia))
        invalidos = [nome for nome in invalidos if nome not in PROVEDORES_CONHECIDOS]
        if invalidos:
            raise ErroConfiguracao(
                "provedor desconhecido na configuracao: " + ", ".join(invalidos),
                detalhe="validos: " + ", ".join(PROVEDORES_CONHECIDOS),
            )
        if not self.provedores:
            raise ErroConfiguracao("nenhum provedor ativo")
        self._validar_intervalos()

    def _validar_intervalos(self) -> None:
        """Falha cedo quando uma variavel de ambiente aceita um valor inseguro."""
        regras = (
            ("porta", self.porta, 1, 65535),
            ("timeout_rede", self.timeout_rede, 0.1, 600),
            ("timeout_probe", self.timeout_probe, 0.1, 600),
            ("bytes_probe", self.bytes_probe, 1, 65536),
            ("limite_busca", self.limite_busca, 1, 100),
            ("limite_por_provedor", self.limite_por_provedor, 1, 50),
            ("fenix_delay", self.fenix_delay, 0, 60),
            ("fenix_cache_ttl", self.fenix_cache_ttl, 0, 30 * 24 * 3600),
            ("veyra_paginas", self.veyra_paginas, 1, 10),
            ("veyra_cache_ttl", self.veyra_cache_ttl, 0, 30 * 24 * 3600),
            ("embed_token_ttl", self.embed_token_ttl, 60, 24 * 3600),
            ("public_rate_limit", self.public_rate_limit, 1, 100_000),
            ("public_rate_window", self.public_rate_window, 1, 3600),
        )
        for nome, valor, minimo, maximo in regras:
            if not isinstance(valor, (int, float)) or isinstance(valor, bool) or not minimo <= valor <= maximo:
                raise ErroConfiguracao(
                    f"{nome} fora do intervalo permitido ({minimo}..{maximo}): {valor!r}",
                )
        if not str(self.host or "").strip():
            raise ErroConfiguracao("host nao pode ser vazio")
        if not self.prioridade_qualidade:
            raise ErroConfiguracao("a prioridade de qualidade nao pode ficar vazia")