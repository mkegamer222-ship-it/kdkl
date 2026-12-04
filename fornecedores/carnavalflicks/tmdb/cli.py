#!/usr/bin/env python3
"""CLI do suporte a TMDB IDs (índice local + casamento + ponte com o app).

Comandos:

    search   busca títulos na TMDB (precisa de TMDB_API_KEY/TMDB_ACCESS_TOKEN)
    lookup   tmdbId -> movieId, somente a partir do índice local
    link     grava um vínculo manual movieId <-> tmdbId
    unlink   remove vínculos de um movieId
    match    casa um detalhe do app (arquivo ou -movie-id) com a TMDB
    resolve  tmdbId -> movieId (índice; com --search cai na API do app)
    stats    resumo do índice
    verify   valida a integridade do índice
    export   exporta CSV/TSV/JSON do índice

Exemplos::

    python tmdb/cli.py stats
    python tmdb/cli.py lookup 291507 --kind tv
    python tmdb/cli.py link 10262227602414184 291507 --kind tv --title "The Body" --year 2026
    python tmdb/cli.py match samples/04-movie-detail.json --dry-run
    python tmdb/cli.py resolve 1622 --search
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from tmdb import (
    Config,
    TmdbAuthError,
    TmdbClient,
    TmdbError,
    TmdbIndex,
    TmdbMatcher,
    app_meta_from_detail,
    kind_for,
    rank_candidates,
    refine_kind,
    tmdb_candidate,
)
from tmdb.store import IndexValidationError, LinkConflict, LinkValidationError

RECORD_COLUMNS = [
    "movieId", "tmdbId", "kind", "season", "episode", "imdbId", "title",
    "originalTitle", "year", "confidence", "status", "source", "notes", "updatedAt",
]


class CliError(RuntimeError):
    """Erro de uso/entrada que vira mensagem e código 1 (sem traceback)."""


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--index", type=Path, default=argparse.SUPPRESS,
                        help="índice alternativo (padrão: tmdb/data/tmdb_index.json)")
    common.add_argument("--language", default=argparse.SUPPRESS,
                        help="idioma TMDB (padrão en-US)")
    common.add_argument("--offline", action="store_true", default=argparse.SUPPRESS,
                        help="proíbe qualquer acesso à rede")
    common.add_argument("--json", dest="as_json", action="store_true",
                        default=argparse.SUPPRESS, help="saída em JSON")

    parser = argparse.ArgumentParser(
        prog="tmdb/cli.py",
        description="Suporte a TMDB IDs no pacote CarnavalFlicks 2.1.3",
        parents=[common],
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("search", parents=[common], help="busca títulos na TMDB")
    p.add_argument("title")
    p.add_argument("--kind", choices=("movie", "tv"), default="tv")
    p.add_argument("--year", type=int)
    p.add_argument("--limit", type=int, default=10)
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("lookup", parents=[common], help="tmdbId -> movieId (índice)")
    p.add_argument("tmdb_id", type=int)
    p.add_argument("--kind", choices=("movie", "tv", "tv_season", "tv_episode"), default="tv")
    p.add_argument("--season", type=int)
    p.add_argument("--episode", type=int)
    p.set_defaults(func=cmd_lookup)

    p = sub.add_parser("link", parents=[common], help="grava vínculo manual")
    p.add_argument("movie_id")
    p.add_argument("tmdb_id", type=int)
    p.add_argument("--kind", choices=("movie", "tv"), default=None)
    p.add_argument("--season", type=int)
    p.add_argument("--episode", type=int)
    p.add_argument("--imdb")
    p.add_argument("--title")
    p.add_argument("--original-title")
    p.add_argument("--year", type=int)
    p.add_argument("--status", choices=("confirmed", "probable", "pending", "rejected"),
                   default="confirmed")
    p.add_argument("--confidence", type=float)
    p.add_argument("--source", default="manual")
    p.add_argument("--notes")
    p.add_argument("--detail", type=Path, help="detalhe do app para preencher título/ano")
    p.add_argument("--force", action="store_true", help="reatribui entidade já vinculada")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_link)

    p = sub.add_parser("unlink", parents=[common], help="remove vínculos de um movieId")
    p.add_argument("movie_id")
    p.add_argument("--kind", choices=("movie", "tv", "tv_season", "tv_episode"))
    p.add_argument("--tmdb-id", type=int)
    p.add_argument("--season", type=int)
    p.add_argument("--episode", type=int)
    p.add_argument("--all", action="store_true", dest="remove_all")
    p.set_defaults(func=cmd_unlink)

    p = sub.add_parser("match", parents=[common], help="casa detalhe do app com a TMDB")
    p.add_argument("detail", nargs="?", type=Path)
    p.add_argument("--movie-id", help="busca o detalhe direto na API do app")
    p.add_argument("--tmdb-id", type=int, help="força um candidato em vez de buscar")
    p.add_argument("--threshold", type=float, default=None)
    p.add_argument("--dry-run", action="store_true", help="não grava no índice")
    p.add_argument("--save-pending", action="store_true", help="grava também status pending")
    p.add_argument("--yes", action="store_true", help="não pergunta antes de gravar")
    p.add_argument("--source", default="tmdb:match")
    p.set_defaults(func=cmd_match)

    p = sub.add_parser("resolve", parents=[common], help="tmdbId -> movieId (com busca opcional)")
    p.add_argument("tmdb_id", type=int)
    p.add_argument("--kind", choices=("movie", "tv"), default="tv")
    p.add_argument("--season", type=int)
    p.add_argument("--episode", type=int)
    p.add_argument("--search", action="store_true", help="cai na API do app se não houver no índice")
    p.add_argument("--threshold", type=float, default=None)
    p.add_argument("--verify-top", type=int, default=3)
    p.add_argument("--yes", action="store_true", help="grava o vínculo encontrado")
    p.set_defaults(func=cmd_resolve)

    p = sub.add_parser("stats", parents=[common], help="resumo do índice")
    p.set_defaults(func=cmd_stats)

    p = sub.add_parser("verify", parents=[common], help="valida o índice")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("export", parents=[common], help="exporta o índice")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--format", choices=("csv", "tsv", "json"), default="csv")
    p.set_defaults(func=cmd_export)

    return parser


# --------------------------------------------------------------- utilidades
def config_from(args) -> Config:
    overrides = {}
    index = getattr(args, "index", None)
    if index is not None:
        overrides["index_path"] = Path(index).expanduser()
    language = getattr(args, "language", None)
    if language:
        overrides["language"] = language
    if getattr(args, "offline", False):
        overrides["offline"] = True
    return Config.from_env().with_overrides(**overrides)


def index_from(config: Config, *, required: bool = False) -> TmdbIndex:
    if required and not Path(config.index_path).exists():
        raise CliError(f"índice não encontrado: {config.index_path}")
    return TmdbIndex.load(config.index_path, missing_ok=not required)


def client_from(config: Config) -> TmdbClient:
    if config.offline:
        raise CliError("--offline/ TMDB_OFFLINE impede consultas à TMDB")
    if not config.has_credentials:
        raise CliError(
            "defina TMDB_API_KEY (chave v3) ou TMDB_ACCESS_TOKEN (token v4) "
            "para consultar a TMDB"
        )
    return TmdbClient(config)


def _emit(args, payload, text_lines) -> None:
    if getattr(args, "as_json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=1))
    else:
        for line in text_lines:
            print(line)


def _link_line(link: dict) -> str:
    entity = f"{link['kind']}:{link['tmdbId']}"
    if link.get("season"):
        entity += f":s{link['season']}"
    if link.get("episode"):
        entity += f"e{link['episode']}"
    label = link.get("title") or "?"
    year = link.get("year") or "?"
    return (
        f"{link['movieId']}  <->  {entity}  {label} ({year})  "
        f"[{link['status']}, {link['confidence']:.2f}, {link['source']}]"
    )


def _read_detail(path: Path) -> dict:
    if not path.exists():
        raise CliError(f"arquivo não encontrado: {path}")
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise CliError(f"{path}: esperado objeto JSON")
    return payload


# ----------------------------------------------------------------- comandos
def cmd_search(args) -> int:
    config = config_from(args)
    client = client_from(config)
    kind = args.kind
    raws = (client.search_movies(args.title, args.year) if kind == "movie"
            else client.search_tv(args.title, args.year))
    candidates = [tmdb_candidate(raw, kind) for raw in raws]
    app = {
        "movieId": None, "title": args.title, "originalTitle": None,
        "kind": kind, "year": args.year, "countries": [], "tags": [],
    }
    ranked = rank_candidates(app, candidates)[: max(1, args.limit)]
    payload = {
        "query": args.title,
        "kind": kind,
        "results": [
            {
                "tmdbId": item["candidate"]["tmdbId"],
                "title": item["candidate"]["title"],
                "originalTitle": item["candidate"]["originalTitle"],
                "year": item["candidate"]["year"],
                "score": item["score"],
                "popularity": item["candidate"]["popularity"],
            }
            for item in ranked
        ],
    }
    lines = [f"{len(ranked)} resultado(s) para {args.title!r} ({kind})"]
    for item in ranked:
        candidate = item["candidate"]
        lines.append(
            f"  {candidate['kind']}:{candidate['tmdbId']:<8} "
            f"{candidate.get('year') or '????'}  {item['score']:.2f}  "
            f"{candidate.get('title')}"
        )
    _emit(args, payload, lines)
    return 0


def cmd_lookup(args) -> int:
    config = config_from(args)
    index = index_from(config, required=True)
    effective = refine_kind(args.kind, args.season, args.episode)
    link = index.resolved(args.tmdb_id, effective, args.season, args.episode)
    if link is None:
        payload = {"found": False, "entity": f"{effective}:{args.tmdb_id}", "link": None}
        _emit(args, payload, [f"sem vínculo para {effective}:{args.tmdb_id} em {config.index_path}"])
        return 1
    payload = {"found": True, "link": link}
    _emit(args, payload, [_link_line(link)])
    return 0


def cmd_link(args) -> int:
    config = config_from(args)
    index = index_from(config)

    kind = args.kind
    if kind is None:
        if args.season is not None:
            kind = "tv"
        else:
            raise CliError("informe --kind movie|tv")
    effective = refine_kind(kind, args.season, args.episode)

    meta = {}
    if args.detail:
        meta = app_meta_from_detail(_read_detail(args.detail))

    status = args.status
    confidence = args.confidence
    if confidence is None:
        confidence = {"confirmed": 1.0, "probable": 0.6, "pending": 0.0, "rejected": 0.0}[status]

    entry = {
        "movieId": args.movie_id,
        "tmdbId": args.tmdb_id,
        "kind": effective,
        "season": args.season,
        "episode": args.episode,
        "imdbId": args.imdb,
        "title": args.title or meta.get("title"),
        "originalTitle": args.original_title or meta.get("originalTitle"),
        "year": args.year or meta.get("year"),
        "confidence": confidence,
        "status": status,
        "source": args.source,
        "notes": args.notes,
    }

    if args.dry_run:
        preview = dict(entry)
        _emit(args, {"dryRun": True, "link": preview},
              [_link_line(preview), "simulação: nada foi gravado (--dry-run)"])
        return 0

    saved = index.add(entry, replace=True, force=args.force)
    index.save()
    _emit(args, {"saved": True, "link": saved, "index": str(config.index_path)},
          [_link_line(saved), f"gravado em {config.index_path}"])
    return 0


def cmd_unlink(args) -> int:
    config = config_from(args)
    index = index_from(config, required=True)
    effective = None
    if args.kind:
        effective = refine_kind(args.kind, args.season, args.episode)
    removed = index.remove(
        args.movie_id, kind=effective, tmdb_id=args.tmdb_id,
        season=args.season, episode=args.episode, remove_all=args.remove_all,
    )
    if not removed:
        _emit(args, {"removed": 0, "index": str(config.index_path)},
              [f"nada a remover para movieId {args.movie_id}"])
        return 1
    index.save()
    _emit(args, {"removed": removed, "index": str(config.index_path)},
          [f"{removed} vínculo(s) removido(s) de movieId {args.movie_id}"])
    return 0


def _detail_payload(args) -> dict:
    if args.detail and args.movie_id:
        raise CliError("use o arquivo de detalhe OU --movie-id, não os dois")
    if args.detail:
        return _read_detail(args.detail)
    if args.movie_id:
        from tools.api_client import CarnavalClient

        return CarnavalClient().movie_detail(args.movie_id)
    raise CliError("informe o arquivo de detalhe ou --movie-id")


def cmd_match(args) -> int:
    config = config_from(args)
    index = index_from(config)
    payload = _detail_payload(args)
    meta = app_meta_from_detail(payload)
    if not meta.get("movieId"):
        raise CliError("detalhe sem id de filme (campo id)")
    if not meta.get("title"):
        raise CliError("detalhe sem título")

    client = client_from(config)
    matcher = TmdbMatcher(client, index, config=config, threshold=args.threshold)
    if args.tmdb_id:
        details = client.details(args.tmdb_id, meta["kind"])
        candidates = [tmdb_candidate(details, meta["kind"])]
    else:
        candidates = matcher.candidates(meta)

    result = matcher.match(meta, candidates=candidates, threshold=args.threshold)
    summary = result.as_dict()
    lines = [
        f"{meta['movieId']}  {meta.get('title')} ({meta.get('year') or '?'}) [{meta['kind']}]",
        f"  melhor: {summary.get('tmdbId')}  {summary.get('tmdbTitle')} "
        f"({summary.get('year')})  score {summary['score']:.2f}  ->  {summary['status']}"
        + ("  (ambíguo)" if summary["ambiguous"] else ""),
    ]
    lines += [f"  motivo: {reason}" for reason in summary["reasons"]]
    for alt in summary["alternatives"]:
        lines.append(f"  alternativa: {alt['tmdbId']} {alt['title']} ({alt['year']}) {alt['score']:.2f}")

    saved = None
    if not args.dry_run and result.best is not None:
        if not args.yes:
            answer = input("gravar no índice? [s/N] ").strip().lower()
            if answer not in ("s", "sim", "y", "yes"):
                lines.append("não gravado (resposta negativa)")
                _emit(args, {"match": summary, "saved": None}, lines)
                return 0
        saved = matcher.apply(result, index=index, source=args.source,
                              allow_pending=args.save_pending)
        if saved:
            lines.append(f"gravado em {config.index_path}")
        else:
            lines.append("não gravado: status pending (use --save-pending)")
    _emit(args, {"match": summary, "saved": saved}, lines)
    return 0


def cmd_resolve(args) -> int:
    config = config_from(args)
    index = index_from(config)
    effective = refine_kind(args.kind, args.season, args.episode)

    link = index.resolved(args.tmdb_id, effective, args.season, args.episode)
    if link is not None:
        _emit(args, {"found": True, "source": "index", "link": link},
              [_link_line(link)])
        return 0

    if args.season is not None or args.episode is not None:
        raise CliError("resolução por busca só existe no nível do título (sem --season/--episode)")
    if not args.search:
        _emit(args, {"found": False, "source": "index", "link": None},
              [f"sem vínculo para {effective}:{args.tmdb_id}; use --search para consultar a API do app"])
        return 1

    from tools.api_client import CarnavalClient
    from tmdb.appsearch import resolve_tmdb

    client = client_from(config)
    outcome = resolve_tmdb(
        args.tmdb_id, args.kind,
        tmdb_client=client,
        app_client=CarnavalClient(lang=config.language),
        index=index,
        threshold=args.threshold,
        verify_top=args.verify_top,
        language=config.language,
    )

    candidate = outcome.get("candidate") or {}
    lines = [
        f'TMDB {args.kind}:{args.tmdb_id} -> "{candidate.get("title")}" '
        f'({candidate.get("year")})'
    ]
    for match in outcome["matches"]:
        lines.append(
            f"  {match['movieId']}  {match['title']} ({match.get('year') or '?'})  "
            f"score {match['score']:.2f}  ->  {match['status']}"
        )

    saved = None
    if outcome.get("found") and outcome.get("result") is not None and args.yes:
        matcher = TmdbMatcher(client, index, config=config, threshold=args.threshold)
        saved = matcher.apply(outcome["result"], index=index, source="tmdb:reverse")
        if saved:
            lines.append(f"gravado em {config.index_path}")
        else:
            lines.append("não gravado: confiança abaixo do limiar")

    _emit(args, {"found": outcome.get("found", False), "source": "tmdb",
                 "candidate": outcome.get("candidate"), "matches": outcome["matches"],
                 "saved": saved}, lines)
    return 0 if outcome.get("found") else 1


def cmd_stats(args) -> int:
    config = config_from(args)
    index = index_from(config, required=True)
    stats = index.stats()
    stats["path"] = str(config.index_path)
    lines = [
        f"índice: {config.index_path}",
        f"vínculos: {stats['links']}  filmes/séries: {stats['movies']}  entidades TMDB: {stats['entities']}",
        "status: " + ", ".join(f"{k}={v}" for k, v in stats["byStatus"].items() if v),
        "tipos: " + ", ".join(f"{k}={v}" for k, v in stats["byKind"].items() if v),
        f"com IMDb: {stats['withImdb']}  atualizado: {stats['updatedAt']}",
    ]
    _emit(args, stats, [line for line in lines if not line.endswith(": ")])
    return 0


def cmd_verify(args) -> int:
    config = config_from(args)
    path = Path(config.index_path)
    if not path.exists():
        raise CliError(f"índice não encontrado: {path}")
    try:
        index = TmdbIndex.load(path, strict=False)
    except (IndexValidationError, json.JSONDecodeError) as exc:
        print(f"índice inválido: {exc}", file=sys.stderr)
        return 1
    problems = index.validate()
    payload = {"ok": not problems, "problems": problems, "stats": index.stats()}
    if problems:
        _emit(args, payload, [f"{len(problems)} problema(s):"] + [f"  - {p}" for p in problems])
        return 1
    _emit(args, payload, [f"índice íntegro: {len(index.links)} vínculo(s) em {path}"])
    return 0


def cmd_export(args) -> int:
    config = config_from(args)
    index = index_from(config, required=True)
    out = Path(args.out).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    if args.format == "json":
        out.write_text(json.dumps(index.to_dict(), ensure_ascii=False, indent=1) + "\n",
                       encoding="utf-8")
        count = len(index.links)
    else:
        delimiter = "," if args.format == "csv" else "\t"
        rows = index.export_rows()
        with out.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=RECORD_COLUMNS, delimiter=delimiter)
            writer.writeheader()
            writer.writerows(rows)
        count = len(rows)
    _emit(args, {"out": str(out), "format": args.format, "rows": count},
          [f"{count} linha(s) escritas em {out} ({args.format})"])
    return 0


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (CliError, TmdbError, TmdbAuthError, IndexValidationError,
            LinkValidationError, LinkConflict, FileNotFoundError,
            json.JSONDecodeError) as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
