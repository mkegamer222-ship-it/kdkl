#!/usr/bin/env python3
"""Cliente mínimo da API do CarnavalFlicks 2.1.3 (com.gxgx / com.extremelyexcited.carnavalflicks).

- Descobre a securityKey em GET /v0.1/system/getSecurityKey/1
- Deriva a chave AES: base64(securityKey) + segredo nativo "T!BgJB" (libbasedqso.so)
- Usa a mesma chave como IV (AES/CBC/PKCS5Padding) para decifrar respostas
- Reproduz os parâmetros/headers comuns do app
- Aceita ``movieId`` por TMDB id (``--tmdb ID`` ou ``movieId=tmdb:ID``), resolvido
  pelo índice local em ``tmdb/data/tmdb_index.json``

Uso:
  python api_client.py get  film-api/v2.0.0/movie/getSearchRank clientType=1 mode=0 contentLang=en-US appMarket=Google
  python api_client.py get  film-api/v2.1.2/movie --tmdb 291507 mode=0
  python api_client.py post film-api/v2.0.7/movie/getVideo2 @body.json --tmdb 291507

Variáveis de ambiente: ``TMDB_INDEX`` (índice alternativo) e as demais lidas por
``tmdb/config.py``. Sem vínculo no índice, o comando termina com instruções de
como criá-lo (nada é resolvido "adivinhando" em tempo de execução).
"""
import base64, json, os, sys, time, uuid, hashlib, urllib.parse, urllib.request, urllib.error
from pathlib import Path

HOST = "https://api.hcxoc.com"
NATIVE_SECRET = b"T!BgJB"          # signKeyFromJNI() -> libbasedqso.so
PKG = "com.extremelyexcited.carnavalflicks"
CHANNEL = "BRGoogle9"              # meta-data UMENG_CHANNEL
APP_MARKET = "Google"              # meta-data MARKET_CHANNEL
VERSION = "2.1.3"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class CarnavalError(RuntimeError):
    """Falha de transporte/formato ao falar com a API do app."""


class CarnavalApiError(CarnavalError):
    """Envelope ``{code,msg,data}`` com código diferente de 200."""

    def __init__(self, code, message, path):
        self.code = code
        self.path = path
        super().__init__(f"API respondeu code={code} em {path}: {message}")


def http(method, path, body=None, headers=None, query=None, host=None, timeout=25):
    url = (host or HOST) + "/" + path.lstrip("/")
    if query:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(query)
    data = None
    if body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("User-Agent", "okhttp/4.12.0")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:200]
        raise CarnavalError(f"HTTP {exc.code} em {path}: {detail!r}") from exc
    except urllib.error.URLError as exc:
        raise CarnavalError(f"falha de rede em {path}: {exc}") from exc


def security_key(host=None, timeout=25):
    raw = http("GET", "v0.1/system/getSecurityKey/1", host=host, timeout=timeout)
    return json.loads(raw)["data"]          # ex.: "ZkpBVG0qa2dmSg=="


def aes_key(sec=None):
    return base64.b64decode(sec or security_key()) + NATIVE_SECRET


def decrypt(raw, sec=None):
    raw = raw.strip()
    if raw[:1] == b"{":
        return json.loads(raw)
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    key = aes_key(sec)
    c = Cipher(algorithms.AES(key), modes.CBC(key)).decryptor()
    pt = c.update(base64.b64decode(raw)) + c.finalize()
    return json.loads(pt[:-pt[-1]])


def common_query(lang="en-US", package=PKG, channel=CHANNEL):
    # igual ao interceptor wj/f.java: clientType, packageName, channel, lang
    return {"clientType": "1", "packageName": package, "channel": channel, "lang": lang}


class CarnavalClient:
    """Cliente reutilizável (mesmo protocolo do app), usado pelas ferramentas TMDB."""

    def __init__(self, host=None, timeout=25, lang="en-US", package=PKG, channel=CHANNEL):
        self.host = host or HOST
        self.timeout = timeout
        self.lang = lang
        self.package = package
        self.channel = channel
        self._security_key = None

    def _sec(self):
        if self._security_key is None:
            self._security_key = security_key(self.host, self.timeout)
        return self._security_key

    def request(self, method, path, query=None, body=None, headers=None):
        merged = common_query(self.lang, self.package, self.channel)
        merged.update(query or {})
        extra = {"clientType": "1", "version": VERSION, "channel": self.channel}
        if method.upper() == "POST":
            extra["Content-Type"] = "application/json"
            extra["timestamp"] = str(int(time.time() * 1000))
            extra["nonce"] = uuid.uuid4().hex
        extra.update(headers or {})
        raw = http(method.upper(), path, body, extra, merged,
                   host=self.host, timeout=self.timeout)
        payload = decrypt(raw, self._sec())
        code = payload.get("code") if isinstance(payload, dict) else None
        if code not in (None, 200, 0):
            raise CarnavalApiError(code, payload.get("msg", ""), path)
        return payload

    def get(self, path, **query):
        return self.request("GET", path, query=query)

    def post(self, path, body, **query):
        return self.request("POST", path, query=query, body=body)

    def movie_detail(self, movie_id, mode=0, content_lang=None):
        return self.get(
            "film-api/v2.1.2/movie",
            movieId=str(movie_id),
            mode=str(mode),
            appMarket=APP_MARKET,
            contentLang=content_lang or self.lang,
        )


def refine_kind(kind, season=None, episode=None):
    """``tv`` + temporada/episódio -> ``tv_season``/``tv_episode``."""
    if kind == "tv" and season is not None:
        return "tv_episode" if episode is not None else "tv_season"
    return kind


def resolve_tmdb_link(tmdb_id, kind="tv", season=None, episode=None, index_path=None):
    """Vínculo local para uma entidade TMDB (erro explicativo se não existir)."""
    from tmdb import Config, TmdbIndex

    config = Config.from_env().with_overrides(
        index_path=Path(index_path).expanduser() if index_path else None
    )
    index = TmdbIndex.load(config.index_path, missing_ok=True)
    effective = refine_kind(kind, season, episode)
    link = index.resolved(int(tmdb_id), effective, season, episode)
    if link is None:
        where = config.index_path
        raise SystemExit(
            f"TMDB {effective}:{tmdb_id} sem vínculo em {where}\n"
            f"  crie manualmente : python tmdb/cli.py link <movieId> {tmdb_id} --kind {kind}"
            + (f" --season {season}" if season else "")
            + (f" --episode {episode}" if episode else "") + "\n"
            "  ou por similaridade: python tmdb/cli.py match <detalhe.json>"
        )
    return link


VALUE_OPTIONS = {"tmdb", "tmdb-kind", "tmdb-season", "tmdb-episode", "index",
                 "host", "lang", "timeout"}


def _usage() -> None:
    print(__doc__.strip())


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 2 or argv[0] in ("-h", "--help"):
        _usage()
        return 0 if argv and argv[0] in ("-h", "--help") else 2

    cmd, path, rest = argv[0].lower(), argv[1], argv[2:]
    if cmd not in ("get", "post"):
        raise SystemExit(f"verbo inválido: {cmd!r} (use get|post)")

    options, pairs, body = {}, {}, None
    i = 0
    while i < len(rest):
        token = rest[i]
        if token.startswith("--"):
            name = token[2:]
            if name not in VALUE_OPTIONS:
                raise SystemExit(f"opção desconhecida: {token}")
            if i + 1 >= len(rest):
                raise SystemExit(f"faltou valor para {token}")
            options[name] = rest[i + 1]
            i += 2
            continue
        if token.startswith("@"):
            with open(token[1:], encoding="utf-8") as handle:
                body = json.load(handle)
            i += 1
            continue
        if "=" in token:
            key, value = token.split("=", 1)
            pairs[key] = value
            i += 1
            continue
        raise SystemExit(f"argumento inesperado: {token!r}")

    tmdb_id = options.get("tmdb")
    if tmdb_id is None:
        prefixed = pairs.get("movieId", "")
        if prefixed.startswith("tmdb:"):
            tmdb_id = prefixed.split(":", 1)[1]

    if tmdb_id is not None:
        kind = options.get("tmdb-kind", "tv")
        season = int(options["tmdb-season"]) if options.get("tmdb-season") else None
        episode = int(options["tmdb-episode"]) if options.get("tmdb-episode") else None
        link = resolve_tmdb_link(tmdb_id, kind, season, episode, options.get("index"))
        movie_id = link["movieId"]
        if body is not None:
            body["movieId"] = movie_id
        else:
            pairs["movieId"] = movie_id
        print(
            f"[tmdb] {link['kind']}:{tmdb_id} -> movieId {movie_id} "
            f"(status={link['status']}, confiança={link['confidence']:.2f})",
            file=sys.stderr,
        )

    client = CarnavalClient(
        host=options.get("host"),
        timeout=float(options.get("timeout", 25)),
        lang=options.get("lang", "en-US"),
    )
    payload = client.request(cmd, path, query=pairs, body=body)
    print(json.dumps(payload, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
