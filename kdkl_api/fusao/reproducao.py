"""Reprodução federada: tenta todos os provedores, verifica e ranqueia faixas."""

from __future__ import annotations

import time
from urllib.parse import urlsplit

from ..erros import ErroNaoEncontrado, ErroProvedor, ErroValidacao, ProvedorIndisponivel
from ..modelos import Referencia, chave_tmdb, normalizar_tipo
from ..util import (
    booleano,
    detectar_audio,
    detectar_qualidade,
    executar_paralelo,
    flutuante,
    inteiro,
    normalizar_audio,
    normalizar_audios,
    similaridade,
    sondar_url,
)


class FusaoReproducao:
    def __init__(self, registro, historico):
        self.registro = registro
        self.historico = historico

    @staticmethod
    def _anos_compativeis(ano_a, ano_b, tolerancia: int = 2) -> bool:
        try:
            return abs(int(ano_a) - int(ano_b)) <= tolerancia
        except (TypeError, ValueError):
            return True

    def _resolver_por_titulo(
        self,
        nome_provedor: str,
        *,
        titulos: list[str],
        ano: int | None,
        tipo: str,
        temporada: int | None,
        episodio: int | None,
    ) -> Referencia | None:
        """Resolve mapas ausentes pesquisando e validando no próprio provedor."""

        consultas = list(dict.fromkeys(
            texto.strip() for texto in titulos if isinstance(texto, str) and texto.strip()
        ))
        if not consultas:
            return None
        provedor = self.registro.provedor(nome_provedor)
        candidatos: dict[str, tuple[float, int, Referencia]] = {}

        erros_busca: list[Exception] = []
        for consulta in consultas[:2]:
            try:
                resultados = provedor.buscar(consulta, limite=10)
            except Exception as exc:  # noqa: BLE001 - tenta o título alternativo
                erros_busca.append(exc)
                continue
            for item in resultados or []:
                titulo_item = getattr(item, "titulo", "")
                ref_bruta = getattr(item, "ref", None)
                if not titulo_item or ref_bruta is None:
                    continue
                try:
                    ref = Referencia.de_dict(ref_bruta, provedor=nome_provedor)
                except (TypeError, ValueError):
                    continue
                if not ref.id or ref.provedor != nome_provedor:
                    continue
                tipo_item = normalizar_tipo(
                    getattr(item, "tipo", None)
                    or ref.extras.get("type")
                    or ref.extras.get("kind")
                )
                if tipo_item and tipo_item != tipo:
                    continue
                ano_item = getattr(item, "ano", None)
                if ano and ano_item and not self._anos_compativeis(ano, ano_item):
                    continue
                pontuacao = max(similaridade(titulo, titulo_item) for titulo in consultas)
                if pontuacao < 0.88:
                    continue
                try:
                    diferenca_ano = abs(int(ano) - int(ano_item)) if ano and ano_item else 99
                except (TypeError, ValueError):
                    diferenca_ano = 99
                atual = candidatos.get(ref.id)
                candidato = (pontuacao, -diferenca_ano, ref)
                if atual is None or candidato[:2] > atual[:2]:
                    candidatos[ref.id] = candidato

        ultimo_erro = erros_busca[-1] if erros_busca and not candidatos else None
        ordenados = sorted(candidatos.values(), key=lambda item: (item[0], item[1]), reverse=True)
        for _, _, ref in ordenados[:5]:
            try:
                ficha = provedor.detalhar(ref)
            except ErroNaoEncontrado:
                continue
            except Exception as exc:  # noqa: BLE001 - tenta o próximo candidato
                ultimo_erro = exc
                continue
            if normalizar_tipo(getattr(ficha, "tipo", None)) != tipo:
                continue
            titulo_ficha = getattr(ficha, "titulo", "")
            if max((similaridade(titulo, titulo_ficha) for titulo in consultas), default=0.0) < 0.88:
                continue
            if ano and getattr(ficha, "ano", None) and not self._anos_compativeis(ano, ficha.ano):
                continue
            ref_validada = getattr(ficha, "ref", None)
            if ref_validada is None:
                continue
            try:
                ref_validada = Referencia.de_dict(ref_validada, provedor=nome_provedor)
            except (TypeError, ValueError):
                continue
            if not ref_validada.id or ref_validada.provedor != nome_provedor:
                continue
            return ref_validada.com(temporada=temporada, episodio=episodio)
        if ultimo_erro is not None:
            raise ultimo_erro
        return None

    @property
    def preferencias(self):
        return self.registro.preferencias

    def tocar(
        self,
        tmdb_id: int,
        tipo: str,
        temporada: int | None = None,
        episodio: int | None = None,
        qualidade: int | None = None,
        provedores: list[str] | None = None,
        verificar: bool | None = None,
        limite_faixas: int = 10,
        audio: str | None = None,
    ) -> dict:
        inicio = time.perf_counter()
        tipo = normalizar_tipo(tipo)
        if tipo not in ("movie", "tv"):
            raise ErroValidacao("tipo deve ser movie ou tv")
        if not isinstance(tmdb_id, int) or isinstance(tmdb_id, bool) or tmdb_id <= 0:
            raise ErroValidacao("tmdb_id invalido")
        temporada = self._inteiro_opcional(temporada, "temporada", minimo=0)
        episodio = self._inteiro_opcional(episodio, "episodio", minimo=1)
        if qualidade is not None:
            qualidade = detectar_qualidade(qualidade)
            if qualidade is None:
                raise ErroValidacao("qualidade invalida")
        if verificar is not None and not isinstance(verificar, bool):
            raise ErroValidacao("verificar precisa ser booleano")
        limite_faixas = self._inteiro_opcional(limite_faixas, "limite_faixas", minimo=1) or 10
        limite_faixas = min(limite_faixas, 100)
        audio = self._validar_audio(audio)
        if tipo == "movie":
            temporada = None
            episodio = None
        elif episodio is not None and temporada is None:
            temporada = 1

        entrada = self.registro.grafo.obter(tmdb_id, tipo)
        if not isinstance(entrada, dict):
            entrada = None
        selecionados = self.registro.selecionar(provedores)
        avisos_auto: list[str] = []
        if tipo == "tv" and episodio is None:
            # Sem episodio explicito, toca o primeiro episodio disponivel.
            try:
                ficha = self.registro.titulos.detalhar(
                    tmdb_id, tipo, temporada=temporada,
                    provedores=selecionados, incluir_tmdb=False,
                )
            except Exception as exc:  # noqa: BLE001 - segue para o player
                ficha = {}
                avisos_auto.append(f"nao foi possivel escolher o primeiro episodio: {exc}")
            episodios = ficha.get("episodios") or []
            if episodios:
                primeiro = episodios[0]
                episodio = primeiro.get("numero") or episodio
                temporada = primeiro.get("temporada") or temporada
            elif not avisos_auto:
                avisos_auto.append("nenhum episodio listado; tentando reproducao sem episodio")

        refs = self.registro.grafo.refs(tmdb_id, tipo, temporada)
        alvos = {nome: refs[nome] for nome in selecionados if nome in refs}
        diretos: list[str] = []
        erros_resolucao: dict[str, str] = {}
        for nome in selecionados:
            if nome in alvos:
                continue
            provedor = self.registro.provedor(nome)
            if not getattr(provedor, "resolver_tmdb_direto", False):
                continue
            try:
                ref_direta = provedor.resolver_tmdb(
                    tmdb_id, tipo, temporada=temporada, episodio=episodio
                )
                if ref_direta is not None:
                    alvos[nome] = ref_direta
                    diretos.append(nome)
            except Exception as exc:  # noqa: BLE001 - tenta fallback por título
                avisos_auto.append(f"{nome}: nao resolveu TMDB direto: {exc}")
                erros_resolucao[nome] = f"{type(exc).__name__}: {exc}"

        sem_vinculo = [nome for nome in selecionados if nome not in alvos]
        dados_tmdb = {}
        titulo_grafo = str((entrada or {}).get("titulo") or "").strip()
        titulo_original_grafo = str((entrada or {}).get("titulo_original") or "").strip()
        ano_alvo = (entrada or {}).get("ano")
        if sem_vinculo and self.registro.tmdb.configurado:
            try:
                dados_tmdb = self.registro.tmdb.detalhes(tmdb_id, tipo)
            except Exception as exc:  # noqa: BLE001 - vínculos existentes ainda podem tocar
                erros_resolucao["tmdb"] = f"{type(exc).__name__}: {exc}"
                avisos_auto.append(f"TMDB: nao foi possivel buscar metadados para procurar outras fontes: {exc}")

        dados_provedor = {}
        tem_titulo = bool(
            titulo_grafo
            or titulo_original_grafo
            or dados_tmdb.get("titulo")
            or dados_tmdb.get("titulo_original")
        )
        if sem_vinculo and not tem_titulo:
            for nome in self.registro.ordem_provedores(list(alvos)):
                try:
                    ficha = self.registro.provedor(nome).detalhar(alvos[nome])
                except ErroNaoEncontrado:
                    continue
                except Exception as exc:  # noqa: BLE001 - tenta metadados de outra fonte
                    erros_resolucao[nome] = f"{type(exc).__name__}: {exc}"
                    avisos_auto.append(f"{nome}: nao foi possivel obter título para buscar outras fontes: {exc}")
                    continue
                if normalizar_tipo(getattr(ficha, "tipo", None)) != tipo:
                    continue
                if not str(getattr(ficha, "titulo", "") or "").strip():
                    continue
                dados_provedor = {
                    "titulo": getattr(ficha, "titulo", ""),
                    "titulo_original": getattr(ficha, "titulo_original", ""),
                    "ano": getattr(ficha, "ano", None),
                }
                break

        titulos_alvo = list(dict.fromkeys(
            texto for texto in (
                titulo_grafo,
                titulo_original_grafo,
                str(dados_tmdb.get("titulo") or "").strip(),
                str(dados_tmdb.get("titulo_original") or "").strip(),
                str(dados_provedor.get("titulo") or "").strip(),
                str(dados_provedor.get("titulo_original") or "").strip(),
            ) if texto
        ))
        ano_alvo = ano_alvo or dados_tmdb.get("ano") or dados_provedor.get("ano")

        if sem_vinculo and titulos_alvo:
            tarefas_resolucao = {
                nome: (lambda nome=nome: self._resolver_por_titulo(
                    nome,
                    titulos=titulos_alvo,
                    ano=ano_alvo,
                    tipo=tipo,
                    temporada=temporada,
                    episodio=episodio,
                ))
                for nome in sem_vinculo
            }
            refs_encontradas, erros_busca = executar_paralelo(
                tarefas_resolucao,
                timeout=self.registro.config.timeout_rede + 10,
                paralelo=self.registro.config.paralelo,
            )
            for nome, ref_encontrada in refs_encontradas.items():
                if ref_encontrada is not None:
                    alvos[nome] = ref_encontrada
                    erros_resolucao.pop(nome, None)
                    avisos_auto.append(f"{nome}: fonte localizada por título/ano")
            erros_resolucao.update(erros_busca)
        elif sem_vinculo:
            avisos_auto.append(
                "fontes sem vínculo não podem ser pesquisadas sem metadados de título; "
                "configure TMDB_API_KEY ou TMDB_BEARER ou sincronize o grafo"
            )

        if not alvos:
            if erros_resolucao:
                raise ProvedorIndisponivel(
                    "unificado",
                    "não foi possível consultar os provedores para localizar uma fonte",
                    detalhe="; ".join(f"{nome}: {erro}" for nome, erro in sorted(erros_resolucao.items())),
                )
            raise ErroNaoEncontrado(
                f"TMDB {tipo}:{tmdb_id} nao tem vinculo com os provedores selecionados",
                detalhe="sincronize os vínculos ou configure TMDB_API_KEY/TMDB_BEARER para buscar por título",
            )
        if diretos:
            avisos_auto.append(
                "consulta direta por TMDB em: " + ", ".join(sorted(diretos))
            )

        tarefas = {
            nome: (lambda nome=nome, ref=ref: self.registro.provedor(nome).reproduzir(
                ref, temporada=temporada, episodio=episodio, qualidade=qualidade,
                audio=audio,
            ))
            for nome, ref in alvos.items()
        }
        resultados, erros = executar_paralelo(
            tarefas,
            timeout=self.registro.config.timeout_rede + 12,
            paralelo=self.registro.config.paralelo,
        )
        ordem = {nome: indice for indice, nome in enumerate(self.registro.ordem_provedores(list(alvos)))}
        faixas: list[dict] = []
        avisos: list[str] = list(avisos_auto)
        for nome, reproducao in resultados.items():
            for faixa in reproducao.faixas:
                item = faixa.para_dict()
                if not self._faixa_web_valida(item):
                    avisos.append(f"{nome}: faixa ignorada (URL inválida, expirada ou não web-ready)")
                    continue
                item["provedor"] = nome
                item["ref"] = reproducao.ref.para_dict()
                item["titulo_reproducao"] = reproducao.titulo
                item["ordem"] = ordem.get(nome, 9)
                faixas.append(item)
            avisos.extend(f"{nome}: {aviso}" for aviso in reproducao.avisos)
        for nome, mensagem in erros.items():
            avisos.append(f"{nome}: {mensagem}")

        faixas = self._deduplicar(faixas)
        if self.preferencias.carregar().get("exigir_audio"):
            faixas = [faixa for faixa in faixas if self.preferencias.audio_aceitavel(
                self._audios_faixa(faixa), audio
            )]
            if not faixas:
                raise ErroProvedor(
                    "unificado",
                    "nenhuma faixa atende ao audio exigido nas preferencias",
                    detalhe=f"audio solicitado: {audio or self.preferencias.para_dict()['audio']}",
                )
        if verificar is None:
            verificar = self.registro.config.verificar_streams
        if verificar and faixas:
            self._verificar(faixas)

        for faixa in faixas:
            faixa["audios"] = self._audios_faixa(faixa)
            faixa["pontuacao"], detalhe = self._avaliar(faixa, bool(verificar), audio)
            faixa["pontuacao_detalhe"] = detalhe
            faixa["prioridade_qualidade"] = detalhe["qualidade_posicao"]
            faixa["prioridade_audio"] = detalhe["audio_posicao"]
            faixa["audio_principal"] = detalhe["audio_tipo"]
            faixa["audio_rotulo"] = self._rotulo_audio(faixa["audios"], detalhe["audio_tipo"])
        faixas.sort(
            key=lambda item: (
                self._prioridade_verificacao(item, bool(verificar)),
                item["pontuacao"],
                item.get("qualidade") or 0,
            ),
            reverse=True,
        )
        faixas = faixas[:limite_faixas]
        servidores = self._montar_servidores(faixas)

        if not faixas:
            raise ProvedorIndisponivel(
                "unificado",
                "nenhum provedor liberou uma faixa reproduzível",
                detalhe="; ".join(avisos) or "sem detalhes",
            )

        retomada = self.historico.obter(tmdb_id, tipo, temporada, episodio)
        legendas: list[dict] = []
        vistos: set[str] = set()
        for faixa in faixas:
            for legenda in faixa.get("legendas") or []:
                if not isinstance(legenda, dict):
                    continue
                url = legenda.get("url") or ""
                if not url or url in vistos:
                    continue
                vistos.add(url)
                legenda = dict(legenda)
                legenda["provedor"] = faixa["provedor"]
                legendas.append(legenda)

        return {
            "id": chave_tmdb(tmdb_id, tipo),
            "tmdb_id": tmdb_id,
            "tipo": tipo,
            "titulo": (entrada or {}).get("titulo") or (faixas[0].get("titulo_reproducao") if faixas else ""),
            "ano": (entrada or {}).get("ano"),
            "temporada": temporada,
            "episodio": episodio,
            "faixas": faixas,
            "recomendada": faixas[0],
            "servidores": servidores,
            "servidor_principal": servidores[0] if servidores else None,
            "legendas": legendas,
            "fontes": sorted(resultados),
            "diretos": sorted(diretos),
            "erros": erros,
            "avisos": avisos,
            "verificacao": bool(verificar),
            "audio_solicitado": audio,
            "preferencias": self.preferencias.para_dict(),
            "retomar": (
                {
                    "posicao": retomada.get("posicao"),
                    "duracao": retomada.get("duracao"),
                    "percentual": retomada.get("percentual"),
                    "concluido": retomada.get("concluido"),
                    "provedor": retomada.get("provedor"),
                    "atualizadoEm": retomada.get("atualizadoEm"),
                }
                if retomada else None
            ),
            "duracao_ms": round((time.perf_counter() - inicio) * 1000, 1),
        }

    def tocar_por_ref(
        self,
        provedor: str,
        id_nativo: str,
        temporada: int | None = None,
        episodio: int | None = None,
        qualidade: int | None = None,
        verificar: bool | None = None,
        audio: str | None = None,
    ) -> dict:
        provedor = str(provedor or "").strip().lower()
        id_nativo = str(id_nativo or "").strip()
        if not provedor or not id_nativo:
            raise ErroValidacao("informe provedor e referencia")
        temporada = self._inteiro_opcional(temporada, "temporada", minimo=0)
        episodio = self._inteiro_opcional(episodio, "episodio", minimo=1)
        if qualidade is not None:
            qualidade = detectar_qualidade(qualidade)
            if qualidade is None:
                raise ErroValidacao("qualidade invalida")
        if verificar is not None and not isinstance(verificar, bool):
            raise ErroValidacao("verificar precisa ser booleano")
        audio = self._validar_audio(audio)
        entrada = self.registro.grafo.por_ref(provedor, id_nativo)
        if (
            isinstance(entrada, dict)
            and isinstance(entrada.get("tmdb_id"), int)
            and not isinstance(entrada.get("tmdb_id"), bool)
            and entrada["tmdb_id"] > 0
            and entrada.get("tipo") in ("movie", "tv")
        ):
            dados = self.tocar(
                entrada["tmdb_id"], entrada["tipo"], temporada=temporada,
                episodio=episodio, qualidade=qualidade, verificar=verificar,
                audio=audio,
            )
            dados["consultado_por"] = {"provedor": provedor, "id": str(id_nativo)}
            return dados
        tipo = "tv" if temporada is not None or episodio is not None else "movie"
        reproducao = self.registro.provedor(provedor).reproduzir(
            Referencia(provedor, str(id_nativo), tipo=tipo, temporada=temporada, episodio=episodio),
            temporada=temporada, episodio=episodio, qualidade=qualidade, audio=audio,
        )
        faixas = []
        avisos = list(reproducao.avisos)
        for faixa in reproducao.faixas:
            item = faixa.para_dict()
            if not self._faixa_web_valida(item):
                avisos.append("faixa ignorada (URL inválida, expirada ou não web-ready)")
                continue
            item["provedor"] = provedor
            item["ref"] = reproducao.ref.para_dict()
            item["ordem"] = 0
            item["audios"] = self._audios_faixa(item)
            faixas.append(item)
        if verificar is None:
            verificar = self.registro.config.verificar_streams
        if verificar and faixas:
            self._verificar(faixas)
        for item in faixas:
            item["pontuacao"], detalhe = self._avaliar(item, bool(verificar), audio)
            item["pontuacao_detalhe"] = detalhe
            item["prioridade_qualidade"] = detalhe["qualidade_posicao"]
            item["prioridade_audio"] = detalhe["audio_posicao"]
            item["audio_principal"] = detalhe["audio_tipo"]
            item["audio_rotulo"] = self._rotulo_audio(item["audios"], detalhe["audio_tipo"])
        if not faixas:
            raise ErroProvedor(
                provedor,
                "provedor nao liberou faixas reproduziveis em navegador",
                detalhe="; ".join(avisos) or "nenhuma faixa valida",
            )
        faixas.sort(
            key=lambda item: (
                self._prioridade_verificacao(item, bool(verificar)),
                item["pontuacao"],
                item.get("qualidade") or 0,
            ),
            reverse=True,
        )
        servidores = self._montar_servidores(faixas)
        return {
            "id": f"local:{provedor}:{id_nativo}",
            "tmdb_id": None,
            "tipo": tipo,
            "titulo": reproducao.titulo,
            "ano": None,
            "temporada": temporada,
            "episodio": episodio,
            "faixas": faixas,
            "recomendada": faixas[0],
            "servidores": servidores,
            "servidor_principal": servidores[0] if servidores else None,
            "legendas": [l.para_dict() for l in reproducao.legendas],
            "fontes": [provedor],
            "diretos": [],
            "erros": {},
            "avisos": avisos,
            "verificacao": bool(verificar),
            "audio_solicitado": audio,
            "preferencias": self.preferencias.para_dict(),
            "retomar": None,
            "consultado_por": {"provedor": provedor, "id": str(id_nativo)},
        }

    # ------------------------------------------------------------ ranking
    @staticmethod
    def _inteiro_opcional(valor, nome: str, minimo: int = 0) -> int | None:
        if valor is None:
            return None
        if isinstance(valor, bool):
            raise ErroValidacao(f"{nome} precisa ser inteiro")
        try:
            numero = int(valor)
        except (TypeError, ValueError) as exc:
            raise ErroValidacao(f"{nome} precisa ser inteiro") from exc
        if numero < minimo:
            raise ErroValidacao(f"{nome} precisa ser maior ou igual a {minimo}")
        return numero

    @staticmethod
    def _validar_audio(audio: str | None) -> str | None:
        if audio is None or not str(audio).strip():
            return None
        tipo = normalizar_audio(audio)
        if not tipo:
            raise ErroValidacao(
                f"audio invalido: {audio!r}",
                detalhe="use dublado, nacional, legendado ou original",
            )
        return tipo

    @staticmethod
    def _audios_faixa(faixa: dict) -> list[dict]:
        audios = faixa.get("audios") or []
        if not audios:
            audios = normalizar_audios(
                [],
                rotulo=faixa.get("rotulo") or "",
                extras=faixa.get("extras") or {},
            )
        return normalizar_audios(audios, rotulo=faixa.get("rotulo") or "")

    @staticmethod
    def _rotulo_audio(audios: list[dict], tipo: str | None) -> str:
        if not tipo:
            return ""
        for item in audios:
            if detectar_audio(item) == tipo:
                return str(item.get("rotulo") or item.get("label") or tipo)
        return tipo

    @staticmethod
    def _prioridade_verificacao(faixa: dict, verificar: bool) -> int:
        """Links confirmados reproduzíveis sempre precedem falhas conhecidas."""
        if not verificar:
            return 1
        resultado = faixa.get("verificacao")
        if not isinstance(resultado, dict) or "ok" not in resultado:
            return 1
        if resultado.get("ok") is True:
            return 2
        if resultado.get("ok") is False:
            return 0
        return 1

    @staticmethod
    def _faixa_web_valida(faixa: dict, *, agora: float | None = None) -> bool:
        """Descarta URLs malformadas, assinaturas vencidas e fontes não web-ready."""
        url = str(faixa.get("url") or "").strip()
        if not url or len(url) > 8192 or any(ord(char) < 32 for char in url):
            return False
        try:
            partes = urlsplit(url)
            if (
                partes.scheme.lower() not in {"http", "https"}
                or not partes.hostname
                or partes.username
                or partes.password
            ):
                return False
            _ = partes.port
        except ValueError:
            return False

        extras = faixa.get("extras")
        extras = extras if isinstance(extras, dict) else {}
        if booleano(
            extras.get("not_web_ready", extras.get("notWebReady", faixa.get("not_web_ready")))
        ):
            return False

        expira_em = flutuante(faixa.get("expira_em"))
        if expira_em is not None and expira_em <= (agora if agora is not None else time.time()) + 5:
            return False
        return True

    @staticmethod
    def _montar_servidores(faixas: list[dict]) -> list[dict]:
        """Uma opcao por provedor, ja ordenada, com rotulos neutros.

        A primeira vira "Servidor Principal"; as seguintes viram "Servidor 1",
        "Servidor 2" e assim por diante. O nome do provedor nao aparece nessa
        visao para que ela possa ser exibida ao usuario final.
        """
        servidores: list[dict] = []
        vistos: set[str] = set()
        for faixa in faixas:
            provedor = faixa.get("provedor")
            if not provedor or provedor in vistos:
                continue
            vistos.add(provedor)
            indice = len(servidores)
            verificacao = faixa.get("verificacao")
            servidores.append({
                "nome": "Servidor Principal" if indice == 0 else f"Servidor {indice}",
                "principal": indice == 0,
                "url": faixa.get("url"),
                "qualidade": faixa.get("qualidade"),
                "audio": faixa.get("audio_principal"),
                "audio_rotulo": faixa.get("audio_rotulo"),
                "audios": [dict(item) for item in (faixa.get("audios") or []) if isinstance(item, dict)],
                "pontuacao": faixa.get("pontuacao"),
                "verificacao": dict(verificacao) if isinstance(verificacao, dict) else {},
                "legendas": [dict(item) for item in (faixa.get("legendas") or []) if isinstance(item, dict)],
                "cabecalhos": dict(faixa.get("cabecalhos")) if isinstance(faixa.get("cabecalhos"), dict) else {},
            })
        return servidores

    @staticmethod
    def _deduplicar(faixas: list[dict]) -> list[dict]:
        saida: dict[str, dict] = {}
        for faixa in faixas:
            url = faixa.get("url") or ""
            if not url:
                continue
            atual = saida.get(url)
            if atual is None:
                saida[url] = faixa
                continue
            if (faixa.get("qualidade") or 0) > (atual.get("qualidade") or 0):
                saida[url] = faixa
        return list(saida.values())

    def _verificar(self, faixas: list[dict]) -> None:
        alvos = faixas[:8]
        tarefas = {}
        for indice, faixa in enumerate(alvos):
            tarefas[str(indice)] = (
                lambda faixa=faixa: sondar_url(
                    str(faixa.get("url") or ""),
                    cabecalhos=faixa.get("cabecalhos"),
                    timeout=self.registro.config.timeout_probe,
                    max_bytes=self.registro.config.bytes_probe,
                )
            )
        resultados, _ = executar_paralelo(
            tarefas,
            timeout=self.registro.config.timeout_probe + 6,
            paralelo=True,
        )
        for indice, faixa in enumerate(alvos):
            faixa["verificacao"] = resultados.get(
                str(indice),
                {"ok": False, "motivo": "sem resposta", "latencia_ms": None},
            )

    def _avaliar(
        self,
        faixa: dict,
        verificado: bool,
        audio: str | None = None,
    ) -> tuple[float, dict]:
        prefs = self.preferencias.carregar()
        qualidade = detectar_qualidade(faixa.get("qualidade") or faixa.get("rotulo")) or 0
        qualidade_score, qualidade_posicao = self.preferencias.qualidade_score(qualidade)
        audios = self._audios_faixa(faixa)
        audio_score, audio_tipo, audio_posicao = self.preferencias.audio_score(audios, audio)
        preferencia_norm = max(0.0, 1.0 - min(inteiro(faixa.get("ordem")) or 0, 4) * 0.20)
        verificacao = faixa.get("verificacao")
        if not isinstance(verificacao, dict):
            verificacao = {}
        if verificacao.get("ok") is True:
            estado = 1.0
        elif verificacao.get("ok") is False:
            estado = 0.0
        else:
            estado = 0.5
        if not verificado:
            estado = 0.5
        latencia = flutuante(verificacao.get("latencia_ms"))
        rapidez = 0.5
        if latencia is not None:
            rapidez = max(0.0, min(1.0, 1.0 - latencia / 3000.0))
        pesos = prefs["pesos"]
        pontos = (
            pesos["qualidade"] * qualidade_score
            + pesos["audio"] * audio_score
            + pesos["provedor"] * preferencia_norm
            + pesos["verificacao"] * estado
            + pesos["rapidez"] * rapidez
        )
        detalhe = {
            "qualidade": qualidade,
            "qualidade_posicao": qualidade_posicao,
            "qualidade_score": round(qualidade_score, 4),
            "audio_tipo": audio_tipo,
            "audio_posicao": audio_posicao,
            "audio_score": round(audio_score, 4),
            "provedor_score": round(preferencia_norm, 4),
            "verificacao_score": round(estado, 4),
            "rapidez_score": round(rapidez, 4),
            "pesos": dict(pesos),
        }
        return round(pontos, 4), detalhe

    def _pontuar(self, faixa: dict, verificado: bool, audio: str | None = None) -> float:
        return self._avaliar(faixa, verificado, audio)[0]
