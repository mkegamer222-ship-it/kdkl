#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pipocatube_api.py - Cliente de referencia para a API de catalogo e reproducao do PipocaTube.

Engenharia reversa de:
  - APK com.pipoca.tube v3.1.0 (WebDroidX)
  - API de configuracao:  https://vetratv.pro/api/api.php?application_id=com.pipoca.tube
  - Catalogo:             https://pipocatube.site
  - Reproducao:           https://pipocatube.site/player/player.php  ->  http://app.pipocatube.site

Uso (CLI):
  python pipocatube_api.py config
  python pipocatube_api.py search "matrix"
  python pipocatube_api.py movies 2
  python pipocatube_api.py series 1
  python pipocatube_api.py category "Ação" 1
  python pipocatube_api.py details 16452 filme
  python pipocatube_api.py details 17855 serie 3
  python pipocatube_api.py player ep 98847
  python pipocatube_api.py player filme 16452
  python pipocatube_api.py verify filme 16452
  python pipocatube_api.py progress 17855 98847 120 2400
"""
from __future__ import annotations

import json
import re
import sys
import time
from typing import Any, Dict, List, Optional

import requests

BASE = "https://pipocatube.site"
REDIRECTOR = "http://app.pipocatube.site"
CONFIG_API = "https://vetratv.pro/api/api.php"
APP_ID = "com.pipoca.tube"
APP_UA_HEADER = {"X-Requested-With": APP_ID}

UA = ("Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36")


class PipocaTube:
    def __init__(self, timeout: int = 45, proxy: Optional[str] = None):
        self.timeout = timeout
        self.s = requests.Session()
        self.s.headers.update({
            "User-Agent": UA,
            "Accept-Language": "pt-BR,pt;q=0.9",
            "X-Requested-With": APP_ID,
        })
        if proxy:
            self.s.proxies.update({"http": proxy, "https": proxy})

    # ------------------------------------------------------------------ app
    def config(self) -> Dict[str, Any]:
        """GET /api/api.php - configuracao do app (anuncios, menus, settings)."""
        r = self.s.get(CONFIG_API, params={"application_id": APP_ID}, timeout=self.timeout)
        r.raise_for_status()
        return r.json()

    def app_status(self) -> Dict[str, Any]:
        """Resumo do gate de disponibilidade do app."""
        d = self.config()
        app = d.get("app") or {}
        return {
            "api_status": d.get("status"),
            "live": app.get("status") == 1,
            "application_id": app.get("application_id"),
            "redirect_url": app.get("redirect_url"),
            "menus": d.get("menus"),
        }

    # -------------------------------------------------------------- catalogo
    def search(self, q: str) -> List[Dict[str, Any]]:
        """GET /api/search.php?q= - busca JSON (max. 10 resultados, min. 2 chars)."""
        r = self.s.get(f"{BASE}/api/search.php", params={"q": q}, timeout=self.timeout)
        r.raise_for_status()
        return r.json().get("results", [])

    def search_html(self, q: str) -> str:
        """GET /api/buscar.php?q= - fragmento HTML do autocomplete."""
        r = self.s.get(f"{BASE}/api/buscar.php", params={"q": q}, timeout=self.timeout)
        r.raise_for_status()
        return r.text

    def _cards(self, html: str, kind: str) -> List[Dict[str, Any]]:
        out = []
        pat = re.compile(
            r'class="movie-card"\s+onclick="location\.href=\'detalhes\.php\?id=(\d+)&type=' + kind + r'\'"'
            r'.*?aria-label="([^"]*)"'
            r'.*?<img src="([^"]+)"'
            r'(.*?)</div>\s*</div>', re.S)
        for m in pat.finditer(html):
            cid, title, poster, rest = m.group(1), m.group(2), m.group(3), m.group(4)
            age = re.search(r'card-badge-age[^>]*>([^<]+)<', rest)
            out.append({
                "id": int(cid), "title": title, "poster": poster,
                "age_rating": age.group(1).strip() if age else None,
                "type": "Filme" if kind == "filme" else "Serie",
            })
        return out

    def movies(self, page: int = 1) -> List[Dict[str, Any]]:
        """GET /pages/filmes.php?pagina=N - 48 filmes por pagina."""
        r = self.s.get(f"{BASE}/pages/filmes.php", params={"pagina": page}, timeout=self.timeout)
        r.raise_for_status()
        return self._cards(r.text, "filme")

    def series(self, page: int = 1) -> List[Dict[str, Any]]:
        """GET /pages/series.php?pagina=N - 48 series por pagina."""
        r = self.s.get(f"{BASE}/pages/series.php", params={"pagina": page}, timeout=self.timeout)
        r.raise_for_status()
        return self._cards(r.text, "serie")

    def category(self, genero: str, page: int = 1) -> List[Dict[str, Any]]:
        """GET /pages/categoria.php?genero=...&pagina=N - 35 itens, ate 99 paginas."""
        r = self.s.get(f"{BASE}/pages/categoria.php",
                       params={"genero": genero, "pagina": page}, timeout=self.timeout)
        r.raise_for_status()
        return self._cards(r.text, "filme") + self._cards(r.text, "serie")

    # --------------------------------------------------------------- detalhes
    def details(self, content_id: int, kind: str = "filme",
                season: Optional[int] = None) -> Dict[str, Any]:
        """GET /pages/detalhes.php?id=&type=&season= - ficha + episodios."""
        params = {"id": content_id, "type": kind}
        if season:
            params["season"] = season
        r = self.s.get(f"{BASE}/pages/detalhes.php", params=params, timeout=self.timeout)
        r.raise_for_status()
        html = r.text
        exists = "hero-poster" in html
        info: Dict[str, Any] = {"exists": exists, "id": content_id, "type": kind}
        if not exists:
            return info
        m = re.search(r'class="hero-poster">\s*<img src="([^"]+)" alt="([^"]*)"', html)
        if m:
            info["poster"] = m.group(1)
            info["title"] = m.group(2)
        m = re.search(r'class="hero-logo"[^>]*src="([^"]+)"', html)
        if m:
            info["logo"] = m.group(1)
        m = re.search(r'meta-rating"><i[^>]*></i>\s*([\d.]+)', html)
        if m:
            info["rating"] = float(m.group(1))
        m = re.search(r'meta-year">(\d{4})', html)
        if m:
            info["year"] = int(m.group(1))
        m = re.search(r'meta-runtime">([^<]+)<', html)
        if m:
            info["runtime"] = m.group(1).strip()
        if 'meta-badge meta-hd">HD' in html:
            info["hd"] = True
        m = re.search(r'class="hero-desc">(.*?)</p>', html, re.S)
        if m:
            info["synopsis"] = re.sub(r"<[^>]+>", "", m.group(1)).strip()
        m = re.search(r'player\.php\?id=(\d+)(?:&amp;|&)type=' + kind, html)
        if m:
            info["player_url"] = f"/player/player.php?id={m.group(1)}&type={kind}"
        if kind == "serie":
            info["seasons"] = [int(x) for x in re.findall(r'<option value="(\d+)"', html)]
            eps = []
            for em in re.finditer(
                    r'data-ep-num="(\d+)"\s+data-ep-title="([^"]*)"\s+onclick="location\.href=\'\.\./player/player\.php\?ep=(\d+)\'',
                    html):
                eps.append({"episode": int(em.group(1)), "title": em.group(2),
                            "player_url": f"/player/player.php?ep={em.group(3)}"})
            info["episodes"] = eps
        return info

    # ---------------------------------------------------------------- player
    @staticmethod
    def parse_secure_config(html: str) -> Dict[str, Any]:
        """Extrai o objeto JS SECURE_CONFIG da pagina do player e converte para dict."""
        m = re.search(r"const SECURE_CONFIG = \{(.*?)\n\};", html, re.S)
        if not m:
            raise ValueError("SECURE_CONFIG nao encontrado na pagina")
        body = m.group(1)
        body = re.sub(r"(?m)^(\s*)([A-Za-z_][A-Za-z0-9_]*)\s*:", r'\1"\2":', body)
        body = re.sub(r"([{,])(\s*)([A-Za-z_][A-Za-z0-9_]*)\s*:", r'\1\2"\3":', body)
        body = re.sub(r",(\s*[}\]])", r"\1", body)
        return json.loads("{" + body + "}")

    def player(self, episode_id: Optional[int] = None,
               content_id: Optional[int] = None,
               kind: str = "filme") -> Dict[str, Any]:
        """GET /player/player.php?ep=ID (serie) ou ?id=ID&type=filme."""
        if episode_id is not None:
            params = {"ep": episode_id}
        elif content_id is not None:
            params = {"id": content_id, "type": kind}
        else:
            raise ValueError("informe episode_id ou content_id")
        r = self.s.get(f"{BASE}/player/player.php", params=params,
                       timeout=self.timeout, allow_redirects=False)
        if r.status_code == 302:
            return {"status": 302, "redirect": r.headers.get("location"),
                    "exists": False}
        r.raise_for_status()
        cfg = self.parse_secure_config(r.text)
        cfg.update({"status": r.status_code, "exists": True})
        return cfg

    # ------------------------------------------------------------ reproducao
    def resolve(self, stream_url: str) -> Dict[str, Any]:
        """Resolve a URL do player no redirector (302 -> CDN com token)."""
        r = self.s.get(stream_url, timeout=self.timeout, allow_redirects=False, stream=True)
        loc = r.headers.get("location", "")
        out = {
            "status": r.status_code,
            "url_header": r.headers.get("url"),
            "location": loc,
            "sentinel": None,
            "cdn": None,
            "token_len": None,
        }
        if "vod_nao_encontrado" in loc:
            out["sentinel"] = "vod_nao_encontrado"   # arquivo nao existe na origem
        elif "block.mp4" in loc:
            out["sentinel"] = "block"                # ids invalidos / acesso bloqueado
        elif loc.startswith("http"):
            out["cdn"] = loc.split("?")[0]
            mt = re.search(r"token=([^&]+)", loc)
            if mt:
                out["token_len"] = len(requests.utils.unquote(mt.group(1)))
        return out

    def verify_stream(self, stream_url: str, probe_bytes: int = 1024) -> Dict[str, Any]:
        """Verificacao completa: redirector -> token -> CDN (HEAD + Range).

        Estados:
          ok            -> CDN aceitou o token e devolveu video/mp4 (200/206)
          sem_token     -> CDN respondeu 403 Missing Token
          token_invalido-> CDN respondeu 403 Invalid Token
          nao_encontrado-> 404 no CDN / sentinela vod_nao_encontrado
          bloqueado     -> sentinela block.mp4 ou 401 do redirector
        """
        res = self.resolve(stream_url)
        out = {"resolve": res, "cdn_status": None, "content_type": None,
               "accept_ranges": None, "range_status": None,
               "content_range": None, "state": "unknown"}
        loc = res.get("location") or ""
        if res["status"] == 401:
            out["state"] = "bloqueado"
            return out
        if res.get("sentinel") == "block":
            out["state"] = "bloqueado"
            return out
        if res.get("sentinel") == "vod_nao_encontrado":
            out["state"] = "nao_encontrado"
            return out
        if not loc.startswith("http"):
            out["state"] = "erro_redirect"
            return out
        try:
            h = self.s.head(loc, timeout=self.timeout, allow_redirects=False)
            out["cdn_status"] = h.status_code
            out["content_type"] = h.headers.get("Content-Type")
            out["accept_ranges"] = h.headers.get("Accept-Ranges")
            if h.status_code == 403:
                txt = h.text or ""
                out["state"] = "sem_token" if "Missing Token" in txt else "token_invalido"
                return out
            if h.status_code == 404:
                out["state"] = "nao_encontrado"
                return out
            g = self.s.get(loc, timeout=self.timeout,
                           headers={"Range": f"bytes=0-{probe_bytes - 1}"},
                           stream=True)
            out["range_status"] = g.status_code
            out["content_range"] = g.headers.get("Content-Range")
            g.close()
            out["state"] = "ok" if g.status_code in (200, 206) else "falha"
        except Exception as e:  # noqa: BLE001
            out["state"] = f"erro:{type(e).__name__}"
        return out

    def save_progress(self, content_id: int, episode_id: Optional[int],
                      progress_seconds: int, duration_seconds: int,
                      completed: bool = False) -> Dict[str, Any]:
        """POST /player/player.php?action=save_progress (exige sessao logada)."""
        r = self.s.post(f"{BASE}/player/player.php?action=save_progress",
                        json={"content_id": content_id, "episode_id": episode_id,
                              "progress_seconds": progress_seconds,
                              "duration_seconds": duration_seconds,
                              "completed": completed},
                        headers={"X-Requested-With": "com.onlne.pobreflixhd"},
                        timeout=self.timeout)
        try:
            return r.json()
        except ValueError:
            return {"http_status": r.status_code, "body": r.text[:300]}


# --------------------------------------------------------------------- CLI
def _print(obj: Any):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def main(argv: List[str]) -> int:
    if not argv:
        print(__doc__)
        return 1
    api = PipocaTube()
    cmd, *rest = argv
    try:
        if cmd == "config":
            _print(api.config())
        elif cmd == "status":
            _print(api.app_status())
        elif cmd == "search":
            _print(api.search(rest[0]))
        elif cmd == "movies":
            _print(api.movies(int(rest[0]) if rest else 1))
        elif cmd == "series":
            _print(api.series(int(rest[0]) if rest else 1))
        elif cmd == "category":
            _print(api.category(rest[0], int(rest[1]) if len(rest) > 1 else 1))
        elif cmd == "details":
            _print(api.details(int(rest[0]), rest[1] if len(rest) > 1 else "filme",
                               int(rest[2]) if len(rest) > 2 else None))
        elif cmd == "player":
            if rest[0] == "ep":
                _print(api.player(episode_id=int(rest[1])))
            else:
                _print(api.player(content_id=int(rest[1]), kind=rest[0]))
        elif cmd == "verify":
            cid = int(rest[1])
            if rest[0] == "ep":
                cfg = api.player(episode_id=cid)
            else:
                cfg = api.player(content_id=cid, kind=rest[0])
            if not cfg.get("exists"):
                _print(cfg)
                return 2
            _print({"streamUrl": cfg["streamUrl"], "expiry": cfg["expiry"],
                    "verificacao": api.verify_stream(cfg["streamUrl"])})
        elif cmd == "progress":
            cid, eid, prog, dur = int(rest[0]), (int(rest[1]) if rest[1] != "-" else None), int(rest[2]), int(rest[3])
            _print(api.save_progress(cid, eid, prog, dur))
        else:
            print(f"comando desconhecido: {cmd}")
            return 1
    except requests.HTTPError as e:
        print(f"HTTP error: {e}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
