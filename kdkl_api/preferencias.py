"""Preferências persistentes de qualidade e áudio da KDKL API.

O perfil vale para todos os provedores: a mesma ordem de qualidades e de
áudios é usada na hora de ranquear as faixas e pode ser alterada pela CLI ou
pela rota `POST /v1/preferencias`.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

from .erros import ErroValidacao
from .util import agora_iso, detectar_qualidade, flutuante, normalizar_audio, tipos_audio

SCHEMA = "kdkl/preferencias/v1"

QUALIDADES_PADRAO = (2160, 1080, 720, 480)
AUDIOS_PADRAO = ("dublado", "nacional", "legendado", "original")
PESOS_PADRAO = {
    "qualidade": 0.40,
    "audio": 0.30,
    "provedor": 0.10,
    "verificacao": 0.10,
    "rapidez": 0.10,
}
CHAVES = {"qualidade", "audio", "exigir_audio", "pesos"}


class Preferencias:
    """Perfil de qualidade/áudio com gravação atômica em `dados/preferencias.json`."""

    def __init__(self, config):
        self.config = config
        self.caminho = Path(config.caminho("preferencias.json"))
        self._trava = threading.RLock()
        self._dados: dict | None = None

    # ------------------------------------------------------------ estado
    def _padrao(self) -> dict:
        qualidades = getattr(self.config, "prioridade_qualidade", None) or QUALIDADES_PADRAO
        audios = getattr(self.config, "prioridade_audio", None) or AUDIOS_PADRAO
        return {
            "schema": SCHEMA,
            "atualizadoEm": agora_iso(),
            "qualidade": list(qualidades),
            "audio": list(audios),
            "exigir_audio": bool(getattr(self.config, "exigir_audio", False)),
            "pesos": dict(PESOS_PADRAO),
        }

    def carregar(self) -> dict:
        with self._trava:
            if self._dados is not None:
                return self._dados
            if self.caminho.exists():
                try:
                    dados = json.loads(self.caminho.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    raise ErroValidacao(
                        f"preferencias ilegiveis em {self.caminho}: {exc}",
                        detalhe="use POST /v1/preferencias/redefinir para voltar ao padrao",
                    ) from exc
                if not isinstance(dados, dict):
                    raise ErroValidacao(f"formato invalido em {self.caminho}")
            else:
                dados = self._padrao()
            dados = self._validar(dados, parcial=False)
            self._dados = dados
            return dados

    def salvar(self) -> None:
        with self._trava:
            dados = self.carregar()
            dados["atualizadoEm"] = agora_iso()
            self.caminho.parent.mkdir(parents=True, exist_ok=True)
            temporario = self.caminho.with_name(self.caminho.name + ".tmp")
            temporario.write_text(
                json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8"
            )
            os.replace(temporario, self.caminho)

    # ---------------------------------------------------------- validação
    @staticmethod
    def _qualidades(valor: Any) -> list[int]:
        if isinstance(valor, (str, int)):
            valor = [valor]
        if not isinstance(valor, (list, tuple)):
            raise ErroValidacao("qualidade deve ser uma lista de resolucoes")
        saida: list[int] = []
        for item in valor:
            numero = detectar_qualidade(item)
            if numero is None:
                raise ErroValidacao(f"qualidade invalida: {item!r}")
            if numero not in saida:
                saida.append(numero)
        if not saida:
            raise ErroValidacao("informe pelo menos uma qualidade")
        return saida

    @staticmethod
    def _audios(valor: Any) -> list[str]:
        if isinstance(valor, str):
            valor = [parte.strip() for parte in valor.split(",") if parte.strip()]
        if not isinstance(valor, (list, tuple)):
            raise ErroValidacao("audio deve ser uma lista")
        saida: list[str] = []
        for item in valor:
            tipo = normalizar_audio(item)
            if not tipo:
                raise ErroValidacao(
                    f"audio invalido: {item!r}",
                    detalhe="use dublado, nacional, legendado ou original",
                )
            if tipo not in saida:
                saida.append(tipo)
        if not saida:
            raise ErroValidacao("informe pelo menos um tipo de audio")
        return saida

    @staticmethod
    def _booleano(valor: Any) -> bool:
        if isinstance(valor, bool):
            return valor
        if isinstance(valor, int) and valor in (0, 1):
            return bool(valor)
        if isinstance(valor, str):
            texto = valor.strip().lower()
            if texto in {"1", "true", "sim", "yes", "on"}:
                return True
            if texto in {"0", "false", "nao", "não", "no", "off"}:
                return False
        raise ErroValidacao("exigir_audio precisa ser booleano")

    @staticmethod
    def _pesos(valor: Any) -> dict[str, float]:
        if valor is None:
            return dict(PESOS_PADRAO)
        if not isinstance(valor, dict):
            raise ErroValidacao("pesos deve ser um objeto")
        pesos = dict(PESOS_PADRAO)
        for chave, bruto in valor.items():
            if chave not in pesos:
                raise ErroValidacao(f"peso desconhecido: {chave}")
            numero = flutuante(bruto)
            if numero is None or numero < 0:
                raise ErroValidacao(f"peso invalido para {chave}: {bruto!r}")
            pesos[chave] = numero
        total = sum(pesos.values())
        if total <= 0:
            raise ErroValidacao("a soma dos pesos deve ser maior que zero")
        return {chave: round(numero / total, 4) for chave, numero in pesos.items()}

    def _validar(self, dados: dict, parcial: bool) -> dict:
        base = dict(self._dados) if (parcial and self._dados) else self._padrao()
        for chave in dados:
            if chave not in CHAVES and chave not in {"schema", "atualizadoEm"}:
                raise ErroValidacao(f"campo desconhecido nas preferencias: {chave}")
        if "qualidade" in dados:
            base["qualidade"] = self._qualidades(dados["qualidade"])
        if "audio" in dados:
            base["audio"] = self._audios(dados["audio"])
        if "exigir_audio" in dados:
            base["exigir_audio"] = self._booleano(dados["exigir_audio"])
        if "pesos" in dados:
            base["pesos"] = self._pesos(dados["pesos"])
        base["schema"] = SCHEMA
        base.setdefault("atualizadoEm", agora_iso())
        return base

    # ------------------------------------------------------------- escrita
    def atualizar(self, dados: dict) -> dict:
        if not isinstance(dados, dict) or not dados:
            raise ErroValidacao("envie um objeto JSON com qualidade, audio ou pesos")
        with self._trava:
            atual = self.carregar()
            novo = self._validar({**dados, "schema": SCHEMA}, parcial=True)
            novo["atualizadoEm"] = agora_iso()
            self._dados = novo
            self.salvar()
            return self.para_dict()

    def redefinir(self) -> dict:
        with self._trava:
            self._dados = self._padrao()
            self.salvar()
            return self.para_dict()

    # ------------------------------------------------------------- leitura
    def para_dict(self) -> dict:
        dados = self.carregar()
        return {
            "schema": dados["schema"],
            "arquivo": str(self.caminho),
            "atualizadoEm": dados.get("atualizadoEm"),
            "qualidade": list(dados["qualidade"]),
            "audio": list(dados["audio"]),
            "exigir_audio": bool(dados["exigir_audio"]),
            "pesos": dict(dados["pesos"]),
        }

    def qualidade_score(self, qualidade: int | None) -> tuple[float, int | None]:
        """Nota da qualidade e posição na ordem preferida (0 = primeira)."""
        preferidas = self.carregar()["qualidade"]
        if not qualidade:
            return 0.30, None
        if qualidade in preferidas:
            indice = preferidas.index(qualidade)
            return max(0.15, 1.0 - indice * 0.20), indice
        # Qualidade fora da lista: usa a preferida numericamente mais próxima.
        indice = min(
            range(len(preferidas)),
            key=lambda pos: abs(int(preferidas[pos]) - int(qualidade)),
        )
        return max(0.10, 0.75 - indice * 0.15), indice + 1

    def audio_score(
        self,
        audios: Any,
        solicitado: str | None = None,
    ) -> tuple[float, str | None, int | None]:
        """Nota do melhor áudio da faixa e posição na ordem preferida."""
        prioridade = list(self.carregar()["audio"])
        pedido = normalizar_audio(solicitado)
        if pedido:
            prioridade = [pedido] + [tipo for tipo in prioridade if tipo != pedido]
        tipos = tipos_audio(audios)
        if not tipos:
            return 0.35, None, None
        melhor_tipo, melhor_indice = None, None
        for tipo in tipos:
            if tipo in prioridade:
                indice = prioridade.index(tipo)
                if melhor_indice is None or indice < melhor_indice:
                    melhor_tipo, melhor_indice = tipo, indice
        if melhor_indice is None:
            return 0.20, tipos[0], None
        return max(0.20, 1.0 - melhor_indice * 0.20), melhor_tipo, melhor_indice

    def audio_aceitavel(self, audios: Any, solicitado: str | None = None) -> bool:
        dados = self.carregar()
        if not dados.get("exigir_audio"):
            return True
        prioridade = list(dados["audio"])
        pedido = normalizar_audio(solicitado)
        if pedido:
            prioridade = [pedido]
        return any(tipo in prioridade for tipo in tipos_audio(audios))
