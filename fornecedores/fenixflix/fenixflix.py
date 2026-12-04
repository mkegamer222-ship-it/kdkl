"""Cliente da API FenixFlix (stdlib only, Python 3.9+)."""
from __future__ import annotations

import base64
import json
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

BASE = "https://fenixflix.fenixhub.online"

QUALITY_MAP = {
    "4k":    {"name": "FenixFlix 4K",    "filename": "2160p"},
    "1080p": {"name": "FenixFlix 1080p", "filename": "1080p"},
    "720p":  {"name": "FenixFlix 720p",  "filename": "720p"},
    "sd":    {"name": "FenixFlix 480p",  "filename": "480p"},
    "cam":   {"name": "FenixFlix CAM",   "filename": "CAM"},
}

CATALOG_MAP = {
    "populares_movie":  ("movie",  "populares_fenix",   "Filmes Populares"),
    "populares_series": ("series", "populares_fenix",   "Séries Populares"),
    "recentes_movie":   ("movie",  "recentes_servidor", "Filmes Recentes"),
    "recentes_series":  ("series", "recentes_servidor", "Séries Recentes"),
    "episodios_novos":  ("series", "episodios_novos",   "Novos Episódios"),
}

PROVIDERS = {
    "badger": "🦡 Badger", "hypex": "🌪️ Hypex", "figgs": "💥 Figgs",
    "crown": "👑 Crown", "zeus": "⚡ Zeus", "farah": "✨ Farah",
    "black": "📡 Black", "hollymovies": "⭐️ Hollymovies",
}

ID_PREFIXES = ("tt", "tmdb", "dramabox", "kitsu", "mal", "anilist", "anidb",
               "zeusanime2:", "zeusanimev2:")

UA = "libmpv"


def build_config(qualities=None, audio=None, catalogs=None, precise=False,
                 show_size=False, fallback=True):
    """Monta o prefixo de configuracao (partes unidas por %7C)."""
    parts = []
    if qualities:
        parts.append("qualities=" + ",".join(qualities))
    if audio:
        parts.append("audio=" + ",".join(audio))
    if catalogs is None:
        catalogs = list(CATALOG_MAP)
    if catalogs == "none":
        parts.append("catalogs=none")
    elif catalogs:
        parts.append("catalogs=" + ",".join(catalogs))
    if precise:
        parts.append("qualidade_certa=1")
    if show_size:
        parts.append("show_size=1")
    parts.append("fallback=" + ("1" if fallback else "0"))
    return "%7C".join(parts)


class FenixError(Exception):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def _request(url, headers=None, timeout=25, limit=4_000_000):
    """GET sem seguir redirect. Devolve (status, headers, body_bytes)."""
    h = {"User-Agent": UA, "Accept": "*/*"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h, method="GET")
    try:
        with _opener.open(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read(limit)
    except urllib.error.HTTPError as e:
        body = b""
        try:
            body = e.read(limit)
        except Exception:
            pass
        return e.code, dict(e.headers or {}), body


class FenixClient:
    def __init__(self, min_delay=1.8, retries=2, timeout=25):
        self.min_delay = min_delay
        self.retries = retries
        self.timeout = timeout
        self.max_body = 4_000_000
        self._last = 0.0
        self.request_count = 0

    def _throttle(self):
        wait = self.min_delay - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()
        self.request_count += 1

    def _get(self, path_or_url, headers=None):
        url = path_or_url if path_or_url.startswith("http") else BASE + path_or_url
        for attempt in range(self.retries + 1):
            self._throttle()
            try:
                status, hdrs, body = _request(url, headers, self.timeout, self.max_body)
            except (urllib.error.URLError, TimeoutError, OSError):
                # A TLS EOF or short connection reset is transient in practice.
                # Retry only within the configured limit; never turn a failed
                # request into a fabricated stream or retry indefinitely.
                if attempt >= self.retries:
                    raise
                time.sleep(min(0.3 * (2 ** attempt), 1.0))
                continue
            if status == 403 and attempt < self.retries:
                time.sleep(4 * (attempt + 1))
                continue
            return status, hdrs, body
        return status, hdrs, body

    # -- rotas -------------------------------------------------------------
    def manifest(self, config=""):
        path = ("/%s/manifest.json" % config) if config else "/manifest.json"
        status, _, body = self._get(path)
        return {"status": status, "body": _json(body)}

    def catalog(self, type_, catalog_id, extra=None, skip=None, bust=False):
        path = "/catalog/%s/%s" % (type_, catalog_id)
        if extra:
            name, value = extra.split("=", 1)
            path += "/%s=%s" % (name, urllib.parse.quote(value, safe=""))
        path += ".json"
        qs = []
        if skip:
            qs.append("skip=%d" % skip)
        if bust:
            qs.append("_=%d" % random.randint(100000, 999999))
        if qs:
            path += "?" + "&".join(qs)
        status, _, body = self._get(path)
        return {"status": status, "body": _json(body), "path": path}

    def meta(self, type_, media_id):
        status, _, body = self._get("/meta/%s/%s.json" % (type_, urllib.parse.quote(media_id, safe=":")))
        return {"status": status, "body": _json(body)}

    def streams(self, type_, media_id, config=""):
        prefix = ("/%s" % config) if config else ""
        path = "%s/stream/%s/%s.json" % (prefix, type_, urllib.parse.quote(media_id, safe=":"))
        status, _, body = self._get(path)
        return {"status": status, "body": _json(body)}

    def resolve(self, url_or_token):
        token = token_from_url(url_or_token) or url_or_token
        status, hdrs, body = self._get("/r/" + token)
        location = hdrs.get("Location") or hdrs.get("location")
        return {"status": status, "location": location, "body": body[:300].decode("utf-8", "replace")}

    def probe(self, url, max_hops=5):
        """Segue a cadeia manualmente e baixa os primeiros 1024 bytes."""
        chain = []
        current = url
        for _ in range(max_hops):
            status, hdrs, body = self._get(current, {"Range": "bytes=0-1023"})
            host = urllib.parse.urlsplit(current).hostname or ""
            chain.append({"url": current, "host": host, "status": status})
            loc = hdrs.get("Location") or hdrs.get("location")
            if status in (301, 302, 303, 307, 308) and loc:
                current = urllib.parse.urljoin(current, loc)
                continue
            ctype = hdrs.get("Content-Type") or hdrs.get("content-type") or ""
            crange = hdrs.get("Content-Range") or hdrs.get("content-range")
            cdisp = hdrs.get("Content-Disposition") or hdrs.get("content-disposition")
            total = None
            if crange:
                m = re.search(r"/(\d+)\s*$", crange)
                total = int(m.group(1)) if m else None
            container = _sniff(body)
            blocked = "bloqueado" in current or "terms-of-service-abuse" in current
            return {
                "ok": status == 206 and ctype.startswith("video/") and len(body) > 0 and not blocked,
                "status": status, "contentType": ctype, "contentRange": crange,
                "contentDisposition": cdisp, "totalBytes": total, "bytes": len(body),
                "container": container, "finalUrl": current, "host": host,
                "chain": chain, "blocked": blocked,
                "reason": ("bloqueado/placeholder" if blocked else
                           "%d bytes de %s" % (len(body), ctype or "?")),
            }
        return {"ok": False, "status": 0, "reason": "cadeia longa demais", "chain": chain,
                "bytes": 0, "container": None, "finalUrl": current, "blocked": False}


def _json(body):
    try:
        return json.loads(body.decode("utf-8", "replace"))
    except Exception:
        return None


def _sniff(buf):
    if len(buf) >= 8 and buf[4:8] == b"ftyp":
        return "mp4"
    if buf[:1] == b"\x47":
        return "mpeg-ts"
    return None


def token_from_url(url):
    if not url:
        return None
    m = re.search(r"/r/(hf_[A-Za-z0-9_\-]+)", str(url))
    return m.group(1) if m else None


def parse_total(content_range):
    if not content_range:
        return None
    m = re.search(r"/(\d+)\s*$", str(content_range))
    return int(m.group(1)) if m else None


def parse_worker_url(url):
    m = re.search(r"/t/(\d+)\.([a-f0-9]+)/u/([^/]*)/e1\.([^/?#]+)", str(url), re.I)
    if not m:
        return None
    exp = int(m.group(1))
    return {"exp": exp, "expiresAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(exp)),
            "hmac": m.group(2), "user": m.group(3), "token": m.group(4)}


def classify_host(url):
    host = urllib.parse.urlsplit(url).hostname or ""
    if host.endswith(".workers.dev"):
        kind = "worker-assinado"
    elif host.endswith("zjo.lat"):
        kind = "painel"
    elif re.search(r"(tech-cdn\.top|grindplay\.xyz|novomundo\.live)$", host):
        kind = "mascara"
    elif re.search(r"(vdcdpstop\.lat|cloudfront\.net|akamaized\.net)$", host):
        kind = "cdn-direta"
    else:
        kind = "other"
    return {"host": host, "kind": kind}


AUDIO_MARKS = (("🇧🇷 Nacional", "Nacional"), ("🇧🇷 Dublado", "Dublado"),
               ("🇺🇸 Legendado", "Legendado (en)"), ("🇯🇵 Legendado", "Legendado (ja)"),
               ("🇰🇷 Legendado", "Legendado (ko)"))

PROVIDER_MARKS = (("🦡", "badger"), ("🌪", "hypex"), ("💥", "figgs"), ("👑", "crown"),
                  ("⚡", "zeus"), ("✨", "farah"), ("📡", "black"), ("⭐", "hollymovies"))


def parse_stream_title(title):
    lines = [l.strip() for l in str(title or "").replace("\r", "").split("\n") if l.strip()]
    out = {"name": None, "episode": None, "audio": None, "provider": None}
    for line in lines:
        if out["name"] is None and not re.search(r"(T\d+\s*EP\d+|Dublado|Legendado|Nacional)", line):
            out["name"] = re.sub(r"^[^\w]+", "", line).strip()
            continue
        m = re.search(r"T(\d+)\s*EP(\d+)", line, re.I)
        if m:
            out["episode"] = {"season": int(m.group(1)), "episode": int(m.group(2))}
            continue
        for mark, label in AUDIO_MARKS:
            if mark in line:
                out["audio"] = label
                break
        for mark, slug in PROVIDER_MARKS:
            if mark in line:
                out["provider"] = slug
                break
    return out


def decode_zeus_id(media_id):
    raw = media_id.split(":", 1)[1] if ":" in media_id else media_id
    pad = "=" * (-len(raw) % 4)
    data = base64.urlsafe_b64decode(raw + pad)
    return json.loads(zlib.decompress(data, -15).decode("utf-8"))


def classify_failure(status, body):
    text = body if isinstance(body, str) else (body or b"").decode("utf-8", "replace")
    if status == 403 and "temporariamente" in text:
        return "rate-limit temporario (403)"
    if status == 403 and "permanentemente" in text:
        return "IP bloqueado no resolvedor (403)"
    if status == 404 and "expirado ou token" in text:
        return "token invalido/expirado (404)"
    if status == 403 and "Assinatura invalida" in text:
        return "assinatura HMAC do worker invalida"
    return None
