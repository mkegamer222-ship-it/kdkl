"""Comparador de fontes: mostra qualidade e áudio de cada provedor lado a lado."""

from __future__ import annotations

from ..util import tipos_audio


def _qualidade_numerica(valor) -> int | None:
    if isinstance(valor, bool) or valor in (None, ""):
        return None
    try:
        numero = int(valor)
    except (TypeError, ValueError):
        return None
    return numero if numero > 0 else None


class Comparador:
    """Usa a mesma reprodução ranqueada para comparar as fontes disponíveis."""

    def __init__(self, registro):
        self.registro = registro

    def comparar(
        self,
        tmdb_id: int,
        tipo: str,
        temporada: int | None = None,
        episodio: int | None = None,
        provedores: list[str] | None = None,
        audio: str | None = None,
        verificar: bool = False,
    ) -> dict:
        dados = self.registro.reproducao.tocar(
            tmdb_id,
            tipo,
            temporada=temporada,
            episodio=episodio,
            provedores=provedores,
            audio=audio,
            verificar=verificar,
            limite_faixas=50,
        )
        grupos: dict[str, list[dict]] = {}
        for faixa in dados.get("faixas") or []:
            grupos.setdefault(faixa.get("provedor") or "?", []).append(faixa)
        fontes: list[dict] = []
        for nome, faixas in grupos.items():
            qualidades = sorted(
                {
                    qualidade
                    for faixa in faixas
                    if (qualidade := _qualidade_numerica(faixa.get("qualidade"))) is not None
                },
                reverse=True,
            )
            audios: list[str] = []
            for faixa in faixas:
                for tipo_audio in tipos_audio(faixa.get("audios")):
                    if tipo_audio not in audios:
                        audios.append(tipo_audio)
            melhor = max(faixas, key=lambda item: item.get("pontuacao") or 0)
            verificadas = sum(
                1 for faixa in faixas
                if isinstance(faixa.get("verificacao"), dict)
                and faixa["verificacao"].get("ok") is True
            )
            fontes.append({
                "provedor": nome,
                "faixas": len(faixas),
                "qualidades": qualidades,
                "melhor_qualidade": qualidades[0] if qualidades else None,
                "audios": audios,
                "tem_dublado": "dublado" in audios,
                "tem_nacional": "nacional" in audios,
                "melhor_audio": melhor.get("audio_principal"),
                "audio_rotulo": melhor.get("audio_rotulo") or "",
                "verificadas": verificadas,
                "melhor_pontuacao": melhor.get("pontuacao"),
                "recomendada": melhor.get("url") == (dados.get("recomendada") or {}).get("url"),
            })
        fontes.sort(
            key=lambda item: (
                item["melhor_pontuacao"] or 0,
                item["melhor_qualidade"] or 0,
            ),
            reverse=True,
        )
        return {
            "id": dados.get("id"),
            "tmdb_id": dados.get("tmdb_id"),
            "tipo": dados.get("tipo"),
            "titulo": dados.get("titulo"),
            "ano": dados.get("ano"),
            "temporada": dados.get("temporada"),
            "episodio": dados.get("episodio"),
            "total_fontes": len(fontes),
            "fontes": fontes,
            "recomendada": dados.get("recomendada"),
            "preferencias": dados.get("preferencias"),
            "audio_solicitado": dados.get("audio_solicitado"),
            "avisos": dados.get("avisos") or [],
            "verificacao": dados.get("verificacao"),
            "duracao_ms": dados.get("duracao_ms"),
        }
