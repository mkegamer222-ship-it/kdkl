"use strict";

const { montarConsulta, parteDoCaminho } = require("./query");
const {
  KdklError,
  KdklConnectionError,
  KdklHttpError,
  KdklTimeoutError,
  KdklValidationError,
} = require("./errors");

const BASE_PADRAO = "http://127.0.0.1:8787";
const TIMEOUT_PADRAO = 30000;
const AUDIOS = new Set(["dublado", "nacional", "legendado", "original"]);

function normalizarBaseUrl(valor) {
  const texto = String(valor || BASE_PADRAO).trim();
  let url;
  try {
    url = new URL(texto);
  } catch {
    throw new KdklValidationError("baseUrl invalida: " + texto);
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new KdklValidationError("baseUrl precisa usar http ou https");
  }
  if (url.username || url.password) {
    throw new KdklValidationError("baseUrl nao pode conter credenciais");
  }
  url.search = "";
  url.hash = "";
  url.pathname = url.pathname.replace(/\/+$/, "");
  return url.toString().replace(/\/$/, "");
}

function exigirId(valor, nome = "tmdbId") {
  if (typeof valor !== "number" && typeof valor !== "string") {
    throw new KdklValidationError(nome + " precisa ser um inteiro positivo");
  }
  if (typeof valor === "string" && valor.trim() === "") {
    throw new KdklValidationError(nome + " precisa ser um inteiro positivo");
  }
  const numero = Number(valor);
  if (!Number.isInteger(numero) || numero <= 0) {
    throw new KdklValidationError(nome + " precisa ser um inteiro positivo");
  }
  return numero;
}

function exigirTipo(valor) {
  const texto = typeof valor === "string" ? valor.trim().toLowerCase() : valor;
  if (texto !== "movie" && texto !== "tv") {
    throw new KdklValidationError("tipo precisa ser movie ou tv");
  }
  return texto;
}

function validarAudio(valor) {
  if (valor === undefined || valor === null || valor === "") return undefined;
  const texto = typeof valor === "string" ? valor.trim().toLowerCase() : valor;
  if (!AUDIOS.has(texto)) {
    throw new KdklValidationError("audio invalido: " + valor);
  }
  return texto;
}

function referenciaTexto(referencia) {
  if (referencia && typeof referencia === "object") {
    const valor = referencia.id ?? referencia.ref ?? referencia.chave;
    if (valor !== undefined && valor !== null && String(valor).trim() !== "") return valor;
    throw new KdklValidationError("informe a referencia do provedor");
  }
  return referencia;
}

class KdklClient {
  constructor(opcoes = {}) {
    if (typeof opcoes === "string") opcoes = { baseUrl: opcoes };
    if (!opcoes || typeof opcoes !== "object" || Array.isArray(opcoes)) {
      throw new KdklValidationError("opcoes do cliente invalidas");
    }
    this.baseUrl = normalizarBaseUrl(opcoes.baseUrl);
    this.apiKey = opcoes.apiKey == null ? null : String(opcoes.apiKey);
    this.timeout = opcoes.timeout === undefined ? TIMEOUT_PADRAO : Number(opcoes.timeout);
    if (!Number.isFinite(this.timeout) || this.timeout < 0 || this.timeout > 2147483647) {
      throw new KdklValidationError("timeout precisa ser um numero entre zero e 2147483647");
    }
    this.fetch = opcoes.fetch || globalThis.fetch;
    if (typeof this.fetch !== "function") {
      throw new KdklValidationError("fetch indisponivel; use Node.js 18 ou informe fetch");
    }
  }

  _url(caminho, parametros) {
    const url = new URL(this.baseUrl);
    const base = url.pathname.replace(/\/+$/, "");
    const limpo = String(caminho || "").replace(/^\/+/, "");
    url.pathname = (base + "/" + limpo).replace(/\/{2,}/g, "/");
    url.search = montarConsulta(parametros);
    return url.toString();
  }

  async request(metodo, caminho, opcoes = {}) {
    const verbo = String(metodo || "GET").toUpperCase();
    if (!caminho || String(caminho).trim() === "") {
      throw new KdklValidationError("informe o caminho da requisicao");
    }
    if (!opcoes || typeof opcoes !== "object" || Array.isArray(opcoes)) {
      throw new KdklValidationError("opcoes da requisicao invalidas");
    }
    const timeout = opcoes.timeout === undefined ? this.timeout : Number(opcoes.timeout);
    if (!Number.isFinite(timeout) || timeout < 0 || timeout > 2147483647) {
      throw new KdklValidationError("timeout invalido");
    }
    if (opcoes.headers !== undefined && (!opcoes.headers || typeof opcoes.headers !== "object" || Array.isArray(opcoes.headers))) {
      throw new KdklValidationError("cabecalhos invalidos");
    }

    const cabecalhos = { Accept: "application/json", ...(opcoes.headers || {}) };
    if (this.apiKey) cabecalhos["X-API-Key"] = this.apiKey;
    let corpo;
    if (opcoes.body !== undefined) {
      try {
        corpo = JSON.stringify(opcoes.body);
      } catch (erro) {
        throw new KdklValidationError("corpo nao pode ser serializado em JSON", { cause: erro });
      }
      cabecalhos["Content-Type"] = "application/json";
    }

    const controlador = new AbortController();
    const sinal = opcoes.signal;
    let temporizador = null;
    let expirou = false;
    const aoAbortar = () => controlador.abort(sinal && sinal.reason ? sinal.reason : undefined);

    if (sinal) {
      if (sinal.aborted) aoAbortar();
      else sinal.addEventListener("abort", aoAbortar, { once: true });
    }
    if (timeout > 0) {
      temporizador = setTimeout(() => {
        expirou = true;
        controlador.abort(new Error("timeout"));
      }, timeout);
    }

    try {
      if (sinal && sinal.aborted) throw new KdklConnectionError("requisicao cancelada");
      const resposta = await this.fetch(this._url(caminho, opcoes.query), {
        method: verbo,
        headers: cabecalhos,
        body: corpo,
        signal: controlador.signal,
      });
      const texto = await resposta.text();
      let dados = null;
      if (texto) {
        try { dados = JSON.parse(texto); } catch { dados = { mensagem: texto }; }
      }
      if (!resposta.ok) {
        const corpo = dados && typeof dados === "object" ? dados : null;
        const envelope = corpo && corpo.error && typeof corpo.error === "object" ? corpo.error : null;
        const mensagem = envelope && envelope.message
          ? envelope.message
          : (corpo ? (corpo.mensagem || corpo.erro) : null)
            || "KDKL API respondeu HTTP " + resposta.status;
        const requestId = (envelope && envelope.request_id)
          || (corpo && corpo.meta && corpo.meta.request_id)
          || null;
        throw new KdklHttpError(String(mensagem), {
          status: resposta.status,
          code: envelope && envelope.code
            ? String(envelope.code)
            : (corpo && corpo.erro ? String(corpo.erro) : null),
          details: dados,
          requestId,
        });
      }
      return dados;
    } catch (erro) {
      if (erro instanceof KdklError) throw erro;
      if (expirou) {
        throw new KdklTimeoutError("tempo esgotado apos " + timeout + " ms", { cause: erro });
      }
      if (sinal && sinal.aborted) {
        throw new KdklConnectionError("requisicao cancelada", { cause: erro });
      }
      const mensagem = erro && erro.message ? erro.message : String(erro);
      throw new KdklConnectionError("falha de conexao com a KDKL API: " + mensagem, { cause: erro });
    } finally {
      if (temporizador) clearTimeout(temporizador);
      if (sinal) sinal.removeEventListener("abort", aoAbortar);
    }
  }

  // --------------------------------------------------------------- leitura
  async saude(provedores) {
    return this.request("GET", "/v1/saude", { query: { provedores } });
  }

  async saudeReproducao(limite = 3) {
    return this.request("GET", "/v1/saude/reproducao", { query: { limite } });
  }

  async provedores() {
    return this.request("GET", "/v1/provedores");
  }

  async estatisticas() {
    return this.request("GET", "/v1/estatisticas");
  }

  async buscar(consulta, opcoes = {}) {
    if (typeof consulta !== "string" || consulta.trim() === "") {
      throw new KdklValidationError("informe a consulta da busca");
    }
    return this.request("GET", "/v1/busca", {
      query: {
        q: consulta.trim(),
        limite: opcoes.limite,
        provedores: opcoes.provedores,
        tmdb: opcoes.tmdb,
      },
    });
  }

  async titulo(tmdbId, tipo = "movie", opcoes = {}) {
    const id = exigirId(tmdbId);
    const tipoNormalizado = exigirTipo(tipo);
    return this.request("GET", "/v1/titulo/tmdb/" + tipoNormalizado + "/" + id, {
      query: {
        temporada: opcoes.temporada,
        provedores: opcoes.provedores,
        episodios: opcoes.episodios,
        tmdb: opcoes.tmdb,
      },
    });
  }

  async tituloPorRef(provedor, referencia, opcoes = {}) {
    const caminho = "/v1/titulo/" + parteDoCaminho(provedor, "provedor") + "/" + parteDoCaminho(referenciaTexto(referencia), "ref");
    return this.request("GET", caminho, {
      query: { temporada: opcoes.temporada, episodio: opcoes.episodio },
    });
  }

  // ------------------------------------------------------------ reproducao
  async tocar(tmdbId, tipo = "movie", opcoes = {}) {
    const id = exigirId(tmdbId);
    const tipoNormalizado = exigirTipo(tipo);
    return this.request("GET", "/v1/tocar", {
      query: {
        tmdb_id: id,
        tipo: tipoNormalizado,
        temporada: opcoes.temporada,
        episodio: opcoes.episodio,
        qualidade: opcoes.qualidade,
        audio: validarAudio(opcoes.audio),
        provedores: opcoes.provedores,
        verificar: opcoes.verificar,
        limite: opcoes.limite,
      },
    });
  }

  async tocarPorRef(provedor, referencia, opcoes = {}) {
    const caminho = "/v1/tocar/" + parteDoCaminho(provedor, "provedor") + "/" + parteDoCaminho(referenciaTexto(referencia), "ref");
    return this.request("GET", caminho, {
      query: {
        temporada: opcoes.temporada,
        episodio: opcoes.episodio,
        qualidade: opcoes.qualidade,
        audio: validarAudio(opcoes.audio),
        verificar: opcoes.verificar,
      },
    });
  }

  async servidores(tmdbId, tipo = "movie", opcoes = {}) {
    const dados = await this.tocar(tmdbId, tipo, opcoes);
    return Array.isArray(dados && dados.servidores) ? dados.servidores : [];
  }

  async servidorPrincipal(tmdbId, tipo = "movie", opcoes = {}) {
    const lista = await this.servidores(tmdbId, tipo, opcoes);
    return lista.length ? lista[0] : null;
  }

  async comparar(tmdbId, tipo = "movie", opcoes = {}) {
    const id = exigirId(tmdbId);
    const tipoNormalizado = exigirTipo(tipo);
    return this.request("GET", "/v1/comparar", {
      query: {
        tmdb_id: id,
        tipo: tipoNormalizado,
        temporada: opcoes.temporada,
        episodio: opcoes.episodio,
        provedores: opcoes.provedores,
        audio: validarAudio(opcoes.audio),
        verificar: opcoes.verificar,
      },
    });
  }

  // ---------------------------------------------------------- API pública v2
  async saudeV2() {
    return this.request("GET", "/v2/health");
  }

  async buscarV2(consulta, opcoes = {}) {
    if (typeof consulta !== "string" || consulta.trim() === "") {
      throw new KdklValidationError("informe a consulta da busca");
    }
    return this.request("GET", "/v2/search", {
      query: {
        q: consulta.trim(),
        limit: opcoes.limit ?? opcoes.limite,
        cursor: opcoes.cursor,
        type: opcoes.type === undefined && opcoes.tipo === undefined
          ? undefined
          : exigirTipo(opcoes.type ?? opcoes.tipo),
        include: opcoes.include,
      },
    });
  }

  async midiaV2(tmdbId, tipo = "movie", opcoes = {}) {
    const id = exigirId(tmdbId);
    const tipoNormalizado = exigirTipo(tipo);
    return this.request("GET", "/v2/media/" + tipoNormalizado + "/" + id, {
      query: { season: opcoes.season, include: opcoes.include },
    });
  }

  async playbackV2(tmdbId, tipo = "movie", opcoes = {}) {
    const id = exigirId(tmdbId);
    const tipoNormalizado = exigirTipo(tipo);
    return this.request("GET", "/v2/media/" + tipoNormalizado + "/" + id + "/playback", {
      query: {
        season: opcoes.season,
        episode: opcoes.episode,
        quality: opcoes.quality ?? opcoes.qualidade,
        audio: validarAudio(opcoes.audio),
      },
    });
  }

  async resolverV2(tmdbId, tipo = "movie", opcoes = {}) {
    const id = exigirId(tmdbId);
    const tipoNormalizado = exigirTipo(tipo);
    return this.request("GET", "/v2/resolve/" + tipoNormalizado + "/" + id, {
      query: {
        season: opcoes.season,
        episode: opcoes.episode,
        quality: opcoes.quality ?? opcoes.qualidade,
        audio: validarAudio(opcoes.audio),
      },
    });
  }

  async openapiV2() {
    return this.request("GET", "/v2/openapi.json");
  }

  // -------------------------------------------------------------- preferencias
  async preferencias() {
    return this.request("GET", "/v1/preferencias");
  }

  async salvarPreferencias(preferencias) {
    if (!preferencias || typeof preferencias !== "object" || Array.isArray(preferencias)) {
      throw new KdklValidationError("preferencias precisam ser um objeto");
    }
    return this.request("POST", "/v1/preferencias", { body: preferencias });
  }

  async redefinirPreferencias() {
    return this.request("POST", "/v1/preferencias/redefinir", { body: {} });
  }

  // ---------------------------------------------------------------- favoritos
  async listarFavoritos(opcoes = {}) {
    return this.request("GET", "/v1/favoritos", {
      query: { tipo: opcoes.tipo, limite: opcoes.limite },
    });
  }

  async adicionarFavorito(favorito) {
    if (!favorito || typeof favorito !== "object" || Array.isArray(favorito)) {
      throw new KdklValidationError("favorito precisa ser um objeto");
    }
    return this.request("POST", "/v1/favoritos", { body: favorito });
  }

  async removerFavorito(chave) {
    return this.request("DELETE", "/v1/favoritos/" + parteDoCaminho(chave, "chave"));
  }

  // ---------------------------------------------------------------- historico
  async continuar(opcoes = {}) {
    return this.request("GET", "/v1/continuar", {
      query: { limite: opcoes.limite, tipo: opcoes.tipo },
    });
  }

  async historico(opcoes = {}) {
    return this.request("GET", "/v1/historico", {
      query: { limite: opcoes.limite, tipo: opcoes.tipo },
    });
  }

  async registrarProgresso(progresso) {
    if (!progresso || typeof progresso !== "object" || Array.isArray(progresso)) {
      throw new KdklValidationError("progresso precisa ser um objeto");
    }
    return this.request("POST", "/v1/progresso", { body: progresso });
  }

  async sincronizarHistorico() {
    return this.request("POST", "/v1/historico/sincronizar", { body: {} });
  }

  async removerHistorico(chave) {
    return this.request("DELETE", "/v1/historico/" + parteDoCaminho(chave, "chave"));
  }

  // ------------------------------------------------------------ disponibilidade
  async disponibilidade(opcoes = {}) {
    return this.request("GET", "/v1/disponibilidade", {
      query: {
        ids: opcoes.ids,
        tipo: opcoes.tipo,
        temporada: opcoes.temporada,
        limite: opcoes.limite,
      },
    });
  }

  async lacunas(opcoes = {}) {
    return this.request("GET", "/v1/lacunas", {
      query: { tipo: opcoes.tipo, limite: opcoes.limite, temporada: opcoes.temporada },
    });
  }

  // ------------------------------------------------------------------ vinculos
  async vinculos(opcoes = {}) {
    return this.request("GET", "/v1/vinculos", {
      query: {
        q: opcoes.q ?? opcoes.consulta,
        tipo: opcoes.tipo,
        limite: opcoes.limite,
      },
    });
  }

  async sugerirVinculos(opcoes = {}) {
    const tmdb = opcoes.tmdbId ?? opcoes.tmdb_id;
    return this.request("GET", "/v1/vinculos/sugerir", {
      query: {
        tmdb_id: tmdb === undefined ? undefined : exigirId(tmdb),
        tipo: opcoes.tipo,
        provedores: opcoes.provedores,
        limite: opcoes.limite,
      },
    });
  }

  async criarVinculo(vinculo) {
    if (!vinculo || typeof vinculo !== "object" || Array.isArray(vinculo)) {
      throw new KdklValidationError("vinculo precisa ser um objeto");
    }
    return this.request("POST", "/v1/vinculos", { body: vinculo });
  }

  async sincronizarVinculos(opcoes = {}) {
    const incluir = opcoes.incluirExemplos ?? opcoes.incluir_exemplos;
    return this.request("POST", "/v1/vinculos/sincronizar", {
      body: incluir === undefined ? {} : { incluir_exemplos: incluir },
    });
  }

  async identidade(tipo, tmdbId) {
    const tipoNormalizado = exigirTipo(tipo);
    return this.request("GET", "/v1/identidade/" + tipoNormalizado + "/" + exigirId(tmdbId));
  }

  async conflitos() {
    return this.request("GET", "/v1/conflitos");
  }

  async sondar(url) {
    if (typeof url !== "string" || url.trim() === "") {
      throw new KdklValidationError("informe a url da sonda");
    }
    return this.request("GET", "/v1/sonda", { query: { url: url.trim() } });
  }

  async backup() {
    return this.request("GET", "/v1/backup");
  }
}

module.exports = { KdklClient };
