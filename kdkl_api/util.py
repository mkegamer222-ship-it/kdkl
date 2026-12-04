"""Utilidades compartilhadas: normalização, similaridade, HTTP e paralelismo."""

from __future__ import annotations

import difflib
import ipaddress
import json
import math
import re
import socket
import time
import unicodedata
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Sequence

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

ARTIGOS = (
    "the", "a", "an", "o", "as", "os", "um", "uma", "uns", "umas",
    "el", "la", "los", "las", "le", "les", "il", "lo", "gli",
)

_PONTUACAO = re.compile(r"[^a-z0-9 ]+")
_ESPACOS = re.compile(r"\s+")
_TAG_HTML = re.compile(r"<[^>]+>")


def booleano(valor: Any, padrao: bool = False) -> bool:
    """Interpreta flags de APIs sem tratar a string "false" como verdadeira."""
    if valor is None or valor == "":
        return padrao
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        return bool(valor)
    if isinstance(valor, str):
        texto = valor.strip().lower()
        if texto in {"1", "true", "sim", "yes", "on", "verdadeiro"}:
            return True
        if texto in {"0", "false", "nao", "não", "no", "off", "falso"}:
            return False
    return padrao


def agora_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def normalizar_texto(texto: str | None) -> str:
    """Minúsculas, sem acentos, sem pontuação e com espaços simples."""
    if not texto:
        return ""
    decomposto = unicodedata.normalize("NFKD", str(texto))
    ascii_texto = decomposto.encode("ascii", "ignore").decode("ascii")
    ascii_texto = ascii_texto.lower().replace("&", " e ")
    ascii_texto = _PONTUACAO.sub(" ", ascii_texto)
    return _ESPACOS.sub(" ", ascii_texto).strip()


def normalizar_titulo(texto: str | None) -> str:
    """Normaliza um título removendo artigos iniciais (the, o, la...)."""
    base = normalizar_texto(texto)
    partes = base.split()
    while len(partes) > 1 and partes[0] in ARTIGOS:
        partes = partes[1:]
    return " ".join(partes)


def slug(texto: str | None) -> str:
    return normalizar_texto(texto).replace(" ", "-")


def limpar_html(texto: str | None) -> str:
    return _ESPACOS.sub(" ", _TAG_HTML.sub("", str(texto or ""))).strip()


def similaridade(a: str | None, b: str | None) -> float:
    """Similaridade de 0 a 1 combinando razão de sequência e Jaccard."""
    na, nb = normalizar_titulo(a), normalizar_titulo(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    razao = difflib.SequenceMatcher(None, na, nb).ratio()
    tokens_a, tokens_b = set(na.split()), set(nb.split())
    jaccard = len(tokens_a & tokens_b) / len(tokens_a | tokens_b) if (tokens_a | tokens_b) else 0.0
    return round(0.6 * razao + 0.4 * jaccard, 4)



AUDIO_TIPOS = ("dublado", "nacional", "legendado", "original")


def normalizar_audio(valor: Any) -> str | None:
    """Classifica um rótulo de áudio em dublado, nacional, legendado ou original."""
    texto = normalizar_texto(str(valor or ""))
    if not texto:
        return None
    if "dubl" in texto:
        return "dublado"
    if "nacional" in texto:
        return "nacional"
    if "legend" in texto or "subtitl" in texto:
        return "legendado"
    if "original" in texto:
        return "original"
    return None


def audio_por_idioma(valor: Any) -> str | None:
    """Converte códigos/idiomas de faixa em uma classificação de áudio."""
    texto = normalizar_texto(str(valor or "")).replace("_", " ").replace("-", " ")
    if not texto:
        return None
    if texto in {"pt", "pt br", "por", "portugues", "portuguese", "brasil", "brazil", "1003"}:
        return "dublado"
    if texto in {"en", "eng", "ingles", "english", "ja", "jpn", "japones", "japanese",
                 "ko", "kor", "coreano", "korean", "es", "spa", "espanhol", "spanish"}:
        return "original"
    return None


def detectar_audio(*textos: Any) -> str | None:
    """Procura uma marca de áudio em um ou mais textos, em ordem de prioridade."""
    for texto in textos:
        if texto is None:
            continue
        if isinstance(texto, dict):
            for chave in ("tipo", "audio", "rotulo", "label", "language", "idioma"):
                achado = normalizar_audio(texto.get(chave)) or audio_por_idioma(texto.get(chave))
                if achado:
                    return achado
            continue
        if isinstance(texto, (list, tuple, set)):
            achado = detectar_audio(*texto)
            if achado:
                return achado
            continue
        achado = normalizar_audio(texto) or audio_por_idioma(texto)
        if achado:
            return achado
    return None


def normalizar_audios(audios: Any, rotulo: Any = "", extras: Any = None) -> list[dict]:
    """Normaliza faixas de áudio preservando os campos originais do provedor."""
    if isinstance(audios, dict) or isinstance(audios, str):
        audios = [audios]
    saida: list[dict] = []
    vistos: set[tuple[str, str]] = set()
    for bruto in audios or []:
        item = dict(bruto) if isinstance(bruto, dict) else {"rotulo": str(bruto)}
        tipo = detectar_audio(item)
        if tipo:
            if item.get("tipo") and item.get("tipo") != tipo:
                item.setdefault("tipo_original", item.get("tipo"))
            item["tipo"] = tipo
        if not item:
            continue
        if item.get("tipo"):
            chave = ("tipo", str(item["tipo"]).strip().lower())
        else:
            chave = (
                "rotulo",
                str(item.get("rotulo") or item.get("label") or item.get("idioma") or "").strip().lower(),
            )
        if chave in vistos:
            continue
        vistos.add(chave)
        saida.append(item)
    if not saida:
        tipo = detectar_audio(rotulo, extras)
        if tipo:
            saida.append({"tipo": tipo, "rotulo": str(rotulo or tipo)})
    return saida


def tipos_audio(audios: Any) -> list[str]:
    """Lista os tipos de áudio conhecidos, sem repetição e na ordem original."""
    if isinstance(audios, dict) or isinstance(audios, str):
        audios = [audios]
    saida: list[str] = []
    for item in audios or []:
        tipo = normalizar_audio(item) if not isinstance(item, dict) else detectar_audio(item)
        if tipo and tipo not in saida:
            saida.append(tipo)
    return saida


def inteiro(valor: Any, padrao: int | None = None) -> int | None:
    if valor is None or isinstance(valor, bool):
        return padrao
    try:
        return int(str(valor).strip())
    except (TypeError, ValueError):
        return padrao


def flutuante(valor: Any, padrao: float | None = None) -> float | None:
    if valor is None or isinstance(valor, bool):
        return padrao
    try:
        numero = float(str(valor).replace(",", ".").strip())
    except (TypeError, ValueError):
        return padrao
    return numero if math.isfinite(numero) else padrao


def ano_valido(valor: Any) -> int | None:
    ano = inteiro(valor)
    if ano is not None and 1880 <= ano <= 2100:
        return ano
    return None


def detectar_qualidade(rotulo: Any) -> int | None:
    """Extrai a resolução em pixels de rótulos como "FHD 1080P" ou "4K"."""
    if rotulo is None:
        return None
    if isinstance(rotulo, (int, float)) and not isinstance(rotulo, bool):
        try:
            valor = int(rotulo)
            finito = math.isfinite(float(rotulo))
        except (OverflowError, ValueError):
            return None
        if finito and 200 <= valor <= 4400:
            return valor
    texto = normalizar_texto(str(rotulo))
    if not texto:
        return None
    for marca, altura in (("4k", 2160), ("uhd", 2160), ("2160", 2160),
                          ("1080", 1080), ("fhd", 1080),
                          ("720", 720), ("480", 480), ("360", 360)):
        if marca in texto:
            return altura
    achado = re.search(r"\b(\d{3,4})\s*p\b", texto)
    if achado:
        return int(achado.group(1))
    return None


def inferir_midia(url: str | None) -> str:
    caminho = (url or "").lower().split("?")[0]
    if ".m3u8" in caminho:
        return "hls"
    if ".mpd" in caminho:
        return "dash"
    return "mp4"


def duracao_humana(segundos: float | None) -> str:
    if segundos is None:
        return "-"
    total = int(max(0, segundos))
    horas, resto = divmod(total, 3600)
    minutos, segs = divmod(resto, 60)
    if horas:
        return f"{horas}h{minutos:02d}min"
    if minutos:
        return f"{minutos}min{segs:02d}s"
    return f"{segs}s"


def tamanho_humano(bytes_: Any) -> str:
    valor = flutuante(bytes_)
    if not valor or valor <= 0:
        return "-"
    for unidade in ("B", "KB", "MB", "GB", "TB"):
        if valor < 1024 or unidade == "TB":
            return f"{valor:.1f} {unidade}" if unidade != "B" else f"{int(valor)} B"
        valor /= 1024
    return "-"


def primeiro(dicionario: dict, *chaves: str, padrao: Any = None) -> Any:
    for chave in chaves:
        if chave in dicionario and dicionario[chave] not in (None, "", [], {}):
            return dicionario[chave]
    return padrao


def resumir_json(dados: Any, limite: int = 300) -> str:
    try:
        texto = json.dumps(dados, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        texto = str(dados)
    return texto if len(texto) <= limite else texto[:limite] + "..."


def validar_url_sonda(url: Any, permitir_privada: bool = False) -> str:
    """Valida uma URL de sonda e evita SSRF para a rede local por padrao."""
    texto = str(url or "").strip()
    if not texto or len(texto) > 8192:
        raise ValueError("url invalida")
    if any(ord(caractere) < 32 for caractere in texto):
        raise ValueError("url contem caracteres de controle")
    partes = urlsplit(texto)
    if partes.scheme not in ("http", "https"):
        raise ValueError("url precisa usar http ou https")
    if not partes.hostname:
        raise ValueError("url sem host")
    if partes.username or partes.password:
        raise ValueError("url nao pode conter credenciais")
    try:
        porta = partes.port or (443 if partes.scheme == "https" else 80)
    except ValueError as exc:
        raise ValueError("porta invalida na url") from exc
    if not 1 <= porta <= 65535:
        raise ValueError("porta invalida na url")
    if permitir_privada:
        return texto
    try:
        enderecos = socket.getaddrinfo(partes.hostname, porta, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError(f"nao foi possivel resolver o host: {partes.hostname}") from exc
    if not enderecos:
        raise ValueError(f"nao foi possivel resolver o host: {partes.hostname}")
    for familia, _, _, _, endereco in enderecos:
        if familia not in (socket.AF_INET, socket.AF_INET6):
            continue
        try:
            ip = ipaddress.ip_address(endereco[0])
        except ValueError as exc:
            raise ValueError("endereco de destino invalido") from exc
        if not ip.is_global:
            raise ValueError(
                "destino privado ou reservado bloqueado; defina KDKL_SONDA_PRIVADA=1 para permitir"
            )
    return texto


def sondar_url(
    url: str,
    cabecalhos: dict[str, str] | None = None,
    timeout: float = 6.0,
    max_bytes: int = 1024,
) -> dict:
    """Faz um GET parcial (Range) para confirmar que a mídia responde.

    Retorna ``ok``, status HTTP, tipo de conteúdo, latência e o motivo.
    """
    if not url or not str(url).lower().startswith(("http://", "https://")):
        return {"ok": False, "status": None, "motivo": "url invalida", "latencia_ms": None}
    try:
        limite_bytes = max(1, min(int(max_bytes), 64 * 1024))
    except (TypeError, ValueError):
        limite_bytes = 1024
    timeout = max(0.1, float(timeout or 6.0))
    inicio = time.perf_counter()
    headers = {
        "User-Agent": UA,
        "Accept": "*/*",
        "Range": f"bytes=0-{limite_bytes - 1}",
    }
    if cabecalhos:
        headers.update({str(k): str(v) for k, v in cabecalhos.items() if v})
    requisicao = urllib.request.Request(url, headers=headers, method="GET")
    status: int | None = None
    tipo = ""
    faixa = ""
    try:
        with urllib.request.urlopen(requisicao, timeout=timeout) as resposta:
            status = getattr(resposta, "status", None) or resposta.getcode()
            tipo = (resposta.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            faixa = resposta.headers.get("Content-Range") or resposta.headers.get("Accept-Ranges") or ""
            resposta.read(limite_bytes)
    except urllib.error.HTTPError as exc:
        status = exc.code
        tipo = (exc.headers.get("Content-Type") if exc.headers else "") or ""
        try:
            exc.read(256)
        except Exception:
            pass
    except Exception as exc:  # noqa: BLE001 - rede pode falhar de várias formas
        return {
            "ok": False,
            "status": None,
            "tipo": "",
            "latencia_ms": round((time.perf_counter() - inicio) * 1000, 1),
            "motivo": f"falha de rede: {type(exc).__name__}: {exc}",
        }

    latencia = round((time.perf_counter() - inicio) * 1000, 1)
    tipo_base = tipo.split(";")[0].strip().lower()
    tipo_aceito = (not tipo_base) or any(
        marca in tipo_base
        for marca in ("video", "mpegurl", "octet-stream", "dash", "mp2t", "mp4", "audio")
    )
    ok = status in (200, 206) and tipo_aceito
    if ok:
        motivo = "ok"
    elif status not in (200, 206):
        motivo = f"http {status}"
    else:
        motivo = "conteudo inesperado (" + (tipo_base or "sem content-type") + ")"
    return {
        "ok": ok,
        "status": status,
        "tipo": tipo_base,
        "faixa": faixa,
        "latencia_ms": latencia,
        "motivo": motivo,
    }


def executar_paralelo(
    tarefas: dict[str, Callable[[], Any]],
    timeout: float | None = None,
    paralelo: bool = True,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Executa tarefas nomeadas, devolvendo (resultados, erros) sem propagar falhas."""
    resultados: dict[str, Any] = {}
    erros: dict[str, str] = {}
    if not tarefas:
        return resultados, erros
    itens = list(tarefas.items())
    if not paralelo or len(itens) == 1:
        for nome, funcao in itens:
            try:
                resultados[nome] = funcao()
            except Exception as exc:  # noqa: BLE001
                erros[nome] = f"{type(exc).__name__}: {exc}"
        return resultados, erros

    executor = ThreadPoolExecutor(max_workers=min(8, len(itens)), thread_name_prefix="kdkl")
    futuros = {executor.submit(funcao): nome for nome, funcao in itens}
    try:
        for futuro in as_completed(futuros, timeout=timeout):
            nome = futuros[futuro]
            try:
                resultados[nome] = futuro.result()
            except Exception as exc:  # noqa: BLE001
                erros[nome] = f"{type(exc).__name__}: {exc}"
    except TimeoutError:
        for futuro, nome in futuros.items():
            if nome not in resultados and nome not in erros:
                erros[nome] = "tempo esgotado"
                futuro.cancel()
    finally:
        executor.shutdown(wait=False, cancel_futures=True)
    return resultados, erros


def mesclar_por_chave(
    listas: Iterable[Sequence[dict]],
    chave: Callable[[dict], str],
) -> list[dict]:
    """Une listas de dicionários mantendo a primeira ocorrência de cada chave."""
    vistos: set[str] = set()
    saida: list[dict] = []
    for lista in listas:
        for item in lista or []:
            try:
                identificador = chave(item)
            except Exception:  # noqa: BLE001
                identificador = repr(item)
            if identificador in vistos:
                continue
            vistos.add(identificador)
            saida.append(item)
    return saida