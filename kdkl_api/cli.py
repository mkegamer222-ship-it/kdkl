"""Linha de comando da KDKL API."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .config import Configuracao
from .registro import Registro
from .servidor import ServidorAPI
from .util import detectar_qualidade


def _comum() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dados", help="pasta de dados (padrao: ./dados)")
    parser.add_argument("--timeout", type=float, help="timeout de rede em segundos")
    parser.add_argument("--preferencia", help="ordem de provedores, ex: pipocatube,zapptv,carnavalflicks,fenixflix")
    parser.add_argument("--tmdb-chave", help="chave v3 ou token v4 do TMDB")
    return parser


def _config(args) -> Configuracao:
    config = Configuracao.de_ambiente()
    if args.dados:
        config.dados = Path(args.dados).expanduser().resolve()
    if args.timeout:
        config.timeout_rede = args.timeout
        config.timeout_probe = min(config.timeout_probe, args.timeout)
    if args.preferencia:
        config.preferencia = tuple(
            parte.strip().lower() for parte in args.preferencia.split(",") if parte.strip()
        )
    if args.tmdb_chave:
        config.tmdb_chave = args.tmdb_chave
    config.sincronizar_ao_iniciar = False
    config.validar()
    return config


def _imprimir(dados) -> None:
    print(json.dumps(dados, ensure_ascii=False, indent=2, default=str))


def criar_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kdkl",
        description="KDKL API - CarnavalFlicks + PipocaTube + ZappTV + FenixFlix + FastCine + Veyra",
    )
    parser.add_argument("--versao", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="comando", metavar="COMANDO")
    comum = _comum()

    p = sub.add_parser("servir", parents=[comum], help="sobe o servidor HTTP")
    p.add_argument("--host", default=None)
    p.add_argument("--porta", type=int, default=None)
    p.add_argument("--sincronizar", action="store_true", help="importa vinculos antes de servir")
    p.add_argument("--abrir", action="store_true", help="abre o navegador")

    p = sub.add_parser("saude", parents=[comum], help="verifica os provedores")
    p.add_argument("--provedores")
    p.add_argument("--reproduzir", action="store_true", help="testa reproducao em titulos multi-fonte")
    p.add_argument("--limite", type=int, default=3)

    p = sub.add_parser("sincronizar", parents=[comum], help="importa os mapas TMDB dos provedores")
    p.add_argument("--sem-exemplos", action="store_true")

    p = sub.add_parser("buscar", parents=[comum], help="busca federada")
    p.add_argument("consulta", nargs="+")
    p.add_argument("--limite", type=int, default=20)
    p.add_argument("--provedores")
    p.add_argument("--sem-tmdb", dest="tmdb", action="store_false", default=True)

    p = sub.add_parser("titulo", parents=[comum], help="ficha fundida por TMDB")
    p.add_argument("tmdb_id", type=int)
    p.add_argument("--tipo", required=True, choices=["movie", "tv"])
    p.add_argument("--temporada", type=int)
    p.add_argument("--provedores")
    p.add_argument("--sem-episodios", dest="episodios", action="store_false", default=True)
    p.add_argument("--sem-tmdb", dest="tmdb", action="store_false", default=True)

    p = sub.add_parser("tocar", parents=[comum], help="reproducao federada")
    p.add_argument("tmdb_id", type=int)
    p.add_argument("--tipo", required=True, choices=["movie", "tv"])
    p.add_argument("--temporada", type=int)
    p.add_argument("--episodio", type=int)
    p.add_argument("--qualidade", type=int)
    p.add_argument("--audio", choices=["dublado", "nacional", "legendado", "original"])
    p.add_argument("--provedores")
    p.add_argument("--sem-verificar", dest="verificar", action="store_false", default=None)
    p.add_argument("--limite", type=int, default=10)

    p = sub.add_parser("continuar", parents=[comum], help="retomada unificada")
    p.add_argument("--limite", type=int, default=20)
    p.add_argument("--tipo", choices=["movie", "tv"])

    p = sub.add_parser("historico", parents=[comum], help="historico recente")
    p.add_argument("--limite", type=int, default=50)
    p.add_argument("--tipo", choices=["movie", "tv"])

    p = sub.add_parser("progresso", parents=[comum], help="grava progresso unificado")
    p.add_argument("--tmdb-id", type=int, required=True)
    p.add_argument("--tipo", required=True, choices=["movie", "tv"])
    p.add_argument("--temporada", type=int)
    p.add_argument("--episodio", type=int)
    p.add_argument("--posicao", type=float, required=True)
    p.add_argument("--duracao", type=float)
    p.add_argument("--provedor")
    p.add_argument("--ref")
    p.add_argument("--titulo")
    p.add_argument("--ano", type=int)
    p.add_argument("--enviar", action="store_true")

    p = sub.add_parser("disponibilidade", parents=[comum], help="matriz de disponibilidade")
    p.add_argument("--tipo", choices=["movie", "tv"])
    p.add_argument("--limite", type=int, default=100)
    p.add_argument("--temporada", type=int)
    p.add_argument("--ids", help="lista tmdb:movie:603,tmdb:tv:1399")

    p = sub.add_parser("lacunas", parents=[comum], help="titulos ausentes por provedor")
    p.add_argument("--tipo", choices=["movie", "tv"])
    p.add_argument("--limite", type=int, default=50)
    p.add_argument("--temporada", type=int)

    p = sub.add_parser("vinculos", parents=[comum], help="lista o grafo")
    p.add_argument("--tipo", choices=["movie", "tv"])
    p.add_argument("--q")
    p.add_argument("--limite", type=int, default=100)

    sub.add_parser("conflitos", parents=[comum], help="conflitos de identidade")

    p = sub.add_parser("identidade", parents=[comum], help="triangula um titulo")
    p.add_argument("tmdb_id", type=int)
    p.add_argument("--tipo", required=True, choices=["movie", "tv"])

    p = sub.add_parser("sugerir", parents=[comum], help="sugere novos vinculos")
    p.add_argument("--tmdb-id", type=int)
    p.add_argument("--tipo", choices=["movie", "tv"])
    p.add_argument("--provedores")
    p.add_argument("--limite", type=int, default=10)

    p = sub.add_parser("vincular", parents=[comum], help="grava um vinculo manual")
    p.add_argument("tmdb_id", type=int)
    p.add_argument("--tipo", required=True, choices=["movie", "tv"])
    p.add_argument("--provedor", required=True)
    p.add_argument("--ref", required=True)
    p.add_argument("--temporada", type=int)
    p.add_argument("--confianca", type=float, default=0.99)
    p.add_argument("--fonte", default="manual")

    p = sub.add_parser("preferencias", parents=[comum], help="qualidade e audio prioritarios")
    p.add_argument("--qualidade", help="lista em ordem, ex: 1080,720,2160")
    p.add_argument("--audio", help="lista em ordem, ex: dublado,legendado")
    p.add_argument("--exigir-audio", dest="exigir_audio", action="store_true", default=None)
    p.add_argument("--sem-exigir-audio", dest="exigir_audio", action="store_false")
    p.add_argument("--redefinir", action="store_true")

    p = sub.add_parser("favoritos", parents=[comum], help="minha lista compartilhada")
    p.add_argument("acao", nargs="?", default="listar", choices=["listar", "adicionar", "remover"])
    p.add_argument("--tmdb-id", type=int)
    p.add_argument("--tipo", choices=["movie", "tv"])
    p.add_argument("--chave")
    p.add_argument("--titulo")
    p.add_argument("--ano", type=int)
    p.add_argument("--poster")
    p.add_argument("--provedores")
    p.add_argument("--observacao")
    p.add_argument("--limite", type=int, default=100)

    p = sub.add_parser("comparar", parents=[comum], help="compara qualidade/audio por provedor")
    p.add_argument("tmdb_id", type=int)
    p.add_argument("--tipo", required=True, choices=["movie", "tv"])
    p.add_argument("--temporada", type=int)
    p.add_argument("--episodio", type=int)
    p.add_argument("--audio", choices=["dublado", "nacional", "legendado", "original"])
    p.add_argument("--provedores")
    p.add_argument("--verificar", dest="verificar", action="store_true", default=False)
    p.add_argument("--sem-verificar", dest="verificar", action="store_false")

    sub.add_parser("estatisticas", parents=[comum], help="resumo geral")

    p = sub.add_parser("exportar", parents=[comum], help="exporta grafo, historico, preferencias e favoritos")
    p.add_argument("--saida", help="arquivo JSON (padrao: imprime na tela)")

    p = sub.add_parser("importar", parents=[comum], help="importa um backup do grafo")
    p.add_argument("caminho")

    p = sub.add_parser("sonda", parents=[comum], help="testa uma URL de midia")
    p.add_argument("url")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = criar_parser()
    args = parser.parse_args(argv)
    if not args.comando:
        parser.print_help()
        return 0
    config = _config(args)
    registro = Registro(config)

    if args.comando == "servir":
        if args.host is not None:
            config.host = args.host
        if args.porta is not None:
            config.porta = args.porta
        if args.sincronizar:
            _imprimir(registro.sincronizar(incluir_exemplos=config.incluir_exemplos))
        ServidorAPI(registro).iniciar(abrir=args.abrir)
        return 0
    if args.comando == "saude":
        if args.reproduzir:
            _imprimir(registro.saude.teste_reproducao(args.limite))
        else:
            _imprimir(registro.saude.verificar(args.provedores))
        return 0
    if args.comando == "sincronizar":
        _imprimir(registro.sincronizar(incluir_exemplos=not args.sem_exemplos))
        return 0
    if args.comando == "buscar":
        _imprimir(registro.busca.buscar(
            " ".join(args.consulta),
            provedores=args.provedores,
            limite=args.limite,
            incluir_tmdb=args.tmdb,
        ))
        return 0
    if args.comando == "titulo":
        _imprimir(registro.titulos.detalhar(
            args.tmdb_id, args.tipo,
            temporada=args.temporada,
            provedores=args.provedores,
            incluir_episodios=args.episodios,
            incluir_tmdb=args.tmdb,
        ))
        return 0
    if args.comando == "tocar":
        _imprimir(registro.reproducao.tocar(
            args.tmdb_id, args.tipo,
            temporada=args.temporada,
            episodio=args.episodio,
            qualidade=detectar_qualidade(args.qualidade),
            provedores=args.provedores,
            verificar=args.verificar,
            limite_faixas=args.limite,
            audio=args.audio,
        ))
        return 0
    if args.comando == "continuar":
        _imprimir({"itens": registro.historico.continuar(args.limite, args.tipo), "resumo": registro.historico.resumo()})
        return 0
    if args.comando == "historico":
        _imprimir({"itens": registro.historico.recentes(args.limite, args.tipo), "resumo": registro.historico.resumo()})
        return 0
    if args.comando == "progresso":
        ref = {"id": args.ref, "provedor": args.provedor, "tipo": args.tipo} if args.ref else None
        entrada = registro.historico.registrar(
            tmdb_id=args.tmdb_id, tipo=args.tipo,
            temporada=args.temporada, episodio=args.episodio,
            posicao=args.posicao, duracao=args.duracao,
            provedor=args.provedor or "", ref=ref, titulo=args.titulo or "", ano=args.ano,
        )
        resposta = {"historico": entrada}
        if args.enviar and entrada.get("ref"):
            from .modelos import Referencia
            try:
                resposta["envio"] = registro.provedor(entrada["provedor"]).registrar_progresso(
                    Referencia.de_dict(entrada["ref"]), args.temporada, args.episodio,
                    args.posicao, args.duracao,
                )
            except Exception as exc:  # noqa: BLE001
                resposta["envio"] = {"ok": False, "erro": f"{type(exc).__name__}: {exc}"}
        _imprimir(resposta)
        return 0
    if args.comando == "disponibilidade":
        if args.ids:
            itens = []
            for parte in args.ids.split(","):
                pedacos = parte.strip().split(":")
                if len(pedacos) == 3 and pedacos[0] == "tmdb":
                    itens.append({"tmdb_id": int(pedacos[2]), "tipo": pedacos[1]})
            _imprimir(registro.disponibilidade.matriz(itens, temporada=args.temporada))
        else:
            entradas = registro.grafo.listar(tipo=args.tipo, limite=args.limite)
            _imprimir(registro.disponibilidade.matriz(
                [{"tmdb_id": e["tmdb_id"], "tipo": e["tipo"]} for e in entradas],
                temporada=args.temporada,
            ))
        return 0
    if args.comando == "lacunas":
        _imprimir(registro.disponibilidade.lacunas(args.tipo, args.limite, args.temporada))
        return 0
    if args.comando == "vinculos":
        _imprimir({
            "total": registro.grafo.estatisticas()["total"],
            "itens": registro.grafo.listar(args.q, args.tipo, args.limite),
        })
        return 0
    if args.comando == "conflitos":
        _imprimir({"total": len(registro.grafo.conflitos()), "itens": registro.grafo.conflitos()})
        return 0
    if args.comando == "identidade":
        _imprimir(registro.identidade.validar(args.tmdb_id, args.tipo))
        return 0
    if args.comando == "sugerir":
        _imprimir(registro.identidade.sugerir(args.tmdb_id, args.tipo, args.provedores, args.limite))
        return 0
    if args.comando == "vincular":
        _imprimir(registro.identidade.vincular(
            args.tmdb_id, args.tipo, args.provedor, args.ref,
            temporada=args.temporada, confianca=args.confianca, fonte=args.fonte,
        ))
        return 0
    if args.comando == "preferencias":
        if args.redefinir:
            _imprimir(registro.preferencias.redefinir())
            return 0
        dados = {}
        if args.qualidade is not None:
            dados["qualidade"] = [
                detectar_qualidade(parte)
                for parte in args.qualidade.split(",")
                if parte.strip()
            ]
        if args.audio is not None:
            dados["audio"] = [
                parte.strip().lower() for parte in args.audio.split(",") if parte.strip()
            ]
        if args.exigir_audio is not None:
            dados["exigir_audio"] = args.exigir_audio
        _imprimir(
            registro.preferencias.atualizar(dados)
            if dados else registro.preferencias.para_dict()
        )
        return 0
    if args.comando == "favoritos":
        if args.acao == "adicionar":
            if args.tmdb_id is None or not args.tipo:
                raise SystemExit("favoritos adicionar exige --tmdb-id e --tipo")
            provedores = (
                [parte.strip() for parte in args.provedores.split(",") if parte.strip()]
                if args.provedores else []
            )
            _imprimir(registro.favoritos.adicionar(
                tmdb_id=args.tmdb_id, tipo=args.tipo,
                titulo=args.titulo or "", ano=args.ano, poster=args.poster or "",
                provedores=provedores, observacao=args.observacao or "",
            ))
        elif args.acao == "remover":
            if not args.chave:
                raise SystemExit("favoritos remover exige --chave")
            _imprimir({"removido": registro.favoritos.remover(args.chave)})
        else:
            _imprimir(registro.favoritos.para_dict(tipo=args.tipo, limite=args.limite))
        return 0
    if args.comando == "comparar":
        _imprimir(registro.comparador.comparar(
            args.tmdb_id, args.tipo,
            temporada=args.temporada, episodio=args.episodio,
            provedores=args.provedores, audio=args.audio, verificar=args.verificar,
        ))
        return 0
    if args.comando == "estatisticas":
        _imprimir(registro.estatisticas())
        return 0
    if args.comando == "exportar":
        dados = {
            "schema": "kdkl/backup/v1",
            "versao": __version__,
            "grafo": registro.grafo.carregar(),
            "historico": registro.historico.carregar(),
            "preferencias": registro.preferencias.carregar(),
            "favoritos": registro.favoritos.carregar(),
        }
        if args.saida:
            caminho = Path(args.saida).expanduser()
            caminho.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
            _imprimir({"salvo": str(caminho)})
        else:
            _imprimir(dados)
        return 0
    if args.comando == "importar":
        dados = json.loads(Path(args.caminho).read_text(encoding="utf-8"))
        grafo = dados.get("grafo", dados)
        total = registro.grafo.importar(grafo)
        _imprimir({"importados": total, "estatisticas": registro.grafo.estatisticas()})
        return 0
    if args.comando == "sonda":
        from .util import sondar_url
        _imprimir(sondar_url(args.url, timeout=config.timeout_probe))
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())