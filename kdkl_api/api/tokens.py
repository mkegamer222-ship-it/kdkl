"""Short-lived HMAC tokens that gate public playback behind the iframe page."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any

from ..erros import ErroAcessoNegado


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _decode_b64url(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


class TokenEmbed:
    """Create/validate immutable playback permissions with a short expiry."""

    def __init__(self, secret: str | bytes, ttl_seconds: int = 900):
        if isinstance(secret, str):
            secret = secret.encode("utf-8")
        self._secret = hashlib.sha256(secret).digest()
        self.ttl_seconds = int(ttl_seconds)

    def criar(
        self,
        *,
        identidade: str,
        tipo: str,
        temporada: int | None,
        episodio: int | None,
        agora: int | None = None,
    ) -> str:
        payload = {
            "v": 1,
            "sub": identidade,
            "type": tipo,
            "season": temporada,
            "episode": episodio,
            "exp": int(agora if agora is not None else time.time()) + self.ttl_seconds,
        }
        corpo = _b64url(json.dumps(
            payload,
            ensure_ascii=True,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8"))
        assinatura = _b64url(hmac.new(self._secret, corpo.encode("ascii"), hashlib.sha256).digest())
        return f"{corpo}.{assinatura}"

    def verificar(
        self,
        token: str,
        *,
        identidade: str,
        tipo: str,
        temporada: int | None,
        episodio: int | None,
        agora: int | None = None,
    ) -> dict[str, Any]:
        try:
            corpo, assinatura = str(token or "").split(".", 1)
            esperada = _b64url(hmac.new(self._secret, corpo.encode("ascii"), hashlib.sha256).digest())
            if not hmac.compare_digest(assinatura, esperada):
                raise ValueError("bad signature")
            payload = json.loads(_decode_b64url(corpo).decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("bad payload")
            expiracao = payload.get("exp")
            if isinstance(expiracao, bool) or not isinstance(expiracao, int):
                raise ValueError("bad expiry")
            instante = int(agora if agora is not None else time.time())
            if expiracao <= instante:
                raise ValueError("expired")
            if (
                payload.get("v") != 1
                or payload.get("sub") != identidade
                or payload.get("type") != tipo
                or payload.get("season") != temporada
                or payload.get("episode") != episodio
            ):
                raise ValueError("wrong scope")
            return payload
        except (ValueError, TypeError, UnicodeDecodeError, json.JSONDecodeError, base64.binascii.Error) as exc:
            raise ErroAcessoNegado("sessão do player inválida ou expirada; gere um novo embed") from exc
