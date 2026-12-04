"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");
const {
  KdklClient,
  KdklHttpError,
  KdklTimeoutError,
  KdklValidationError,
} = require("../src");

function lerCorpo(req) {
  return new Promise((resolve, reject) => {
    const partes = [];
    req.on("data", (parte) => partes.push(parte));
    req.on("end", () => resolve(Buffer.concat(partes).toString("utf8")));
    req.on("error", reject);
  });
}

async function comServidor(manipulador, executar) {
  const servidor = http.createServer(manipulador);
  await new Promise((resolve) => servidor.listen(0, "127.0.0.1", resolve));
  const endereco = servidor.address();
  const baseUrl = "http://127.0.0.1:" + endereco.port;
  try {
    await executar(baseUrl);
  } finally {
    await new Promise((resolve) => servidor.close(resolve));
  }
}

function responderJson(res, status, dados) {
  const corpo = JSON.stringify(dados);
  res.writeHead(status, { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(corpo) });
  res.end(corpo);
}

test("busca envia query, booleanos e chave de API", async () => {
  let recebido;
  await comServidor((req, res) => {
    const url = new URL(req.url, "http://local");
    recebido = {
      metodo: req.method,
      caminho: url.pathname,
      query: Object.fromEntries(url.searchParams),
      apiKey: req.headers["x-api-key"],
    };
    responderJson(res, 200, { total: 0, itens: [] });
  }, async (baseUrl) => {
    const cliente = new KdklClient({ baseUrl, apiKey: "segredo" });
    const dados = await cliente.buscar("matrix", {
      limite: 5,
      provedores: ["carnaval", "zapp"],
      tmdb: false,
    });
    assert.deepEqual(dados, { total: 0, itens: [] });
  });
  assert.equal(recebido.metodo, "GET");
  assert.equal(recebido.caminho, "/v1/busca");
  assert.equal(recebido.query.q, "matrix");
  assert.equal(recebido.query.limite, "5");
  assert.equal(recebido.query.provedores, "carnaval,zapp");
  assert.equal(recebido.query.tmdb, "0");
  assert.equal(recebido.apiKey, "segredo");
});

test("reproducao retorna servidores neutros e o principal", async () => {
  const resposta = {
    titulo: "Matrix",
    faixas: [{ provedor: "carnaval", url: "https://a/1" }],
    recomendada: { provedor: "carnaval", url: "https://a/1" },
    servidores: [
      { nome: "Servidor Principal", principal: true, url: "https://a/1", qualidade: 1080 },
      { nome: "Servidor 1", principal: false, url: "https://b/2", qualidade: 720 },
    ],
    servidor_principal: { nome: "Servidor Principal", principal: true, url: "https://a/1", qualidade: 1080 },
  };
  let primeiraQuery;
  await comServidor((req, res) => {
    const url = new URL(req.url, "http://local");
    if (!primeiraQuery) primeiraQuery = Object.fromEntries(url.searchParams);
    responderJson(res, 200, resposta);
  }, async (baseUrl) => {
    const cliente = new KdklClient(baseUrl);
    const resultado = await cliente.tocar(603, " movie ", {
      audio: " Dublado ",
      verificar: false,
      limite: 2,
    });
    assert.equal(resultado.servidor_principal.nome, "Servidor Principal");
    assert.equal(resultado.servidores.length, 2);
    assert.equal(resultado.servidores[1].nome, "Servidor 1");

    const lista = await cliente.servidores(603, "movie");
    assert.equal(lista.length, 2);
    const principal = await cliente.servidorPrincipal(603, "movie");
    assert.equal(principal.nome, "Servidor Principal");
  });
  assert.equal(primeiraQuery.tmdb_id, "603");
  assert.equal(primeiraQuery.tipo, "movie");
  assert.equal(primeiraQuery.audio, "dublado");
  assert.equal(primeiraQuery.verificar, "0");
  assert.equal(primeiraQuery.limite, "2");
});

test("POST e DELETE enviam corpo e codificam a chave", async () => {
  const recebidos = [];
  await comServidor(async (req, res) => {
    const url = new URL(req.url, "http://local");
    recebidos.push({
      metodo: req.method,
      caminho: url.pathname,
      tipo: req.headers["content-type"],
      corpo: await lerCorpo(req),
    });
    if (req.method === "DELETE") {
      res.writeHead(204);
      res.end();
      return;
    }
    responderJson(res, 201, { ok: true });
  }, async (baseUrl) => {
    const cliente = new KdklClient(baseUrl);
    await cliente.adicionarFavorito({ tmdb_id: 603, tipo: "movie", titulo: "Matrix" });
    await cliente.removerFavorito("tmdb:movie:603");
    await cliente.removerHistorico("tmdb:movie:603:0:0");
  });
  assert.equal(recebidos[0].metodo, "POST");
  assert.equal(recebidos[0].caminho, "/v1/favoritos");
  assert.equal(recebidos[0].tipo, "application/json");
  assert.deepEqual(JSON.parse(recebidos[0].corpo), { tmdb_id: 603, tipo: "movie", titulo: "Matrix" });
  assert.equal(recebidos[1].metodo, "DELETE");
  assert.equal(recebidos[1].caminho, "/v1/favoritos/tmdb%3Amovie%3A603");
  assert.equal(recebidos[2].metodo, "DELETE");
  assert.equal(recebidos[2].caminho, "/v1/historico/tmdb%3Amovie%3A603%3A0%3A0");
});

test("erros HTTP preservam status, codigo e detalhes", async () => {
  await comServidor((req, res) => {
    responderJson(res, 404, { erro: "nao_encontrado", mensagem: "titulo ausente" });
  }, async (baseUrl) => {
    const cliente = new KdklClient(baseUrl);
    await assert.rejects(cliente.titulo(999999, "movie"), (erro) => {
      assert.ok(erro instanceof KdklHttpError);
      assert.equal(erro.status, 404);
      assert.equal(erro.code, "nao_encontrado");
      assert.equal(erro.message, "titulo ausente");
      assert.equal(erro.details.erro, "nao_encontrado");
      return true;
    });
  });
});

test("API v2 preserva envelope, codigo e request id", async () => {
  const pedidos = [];
  await comServidor((req, res) => {
    const url = new URL(req.url, "http://local");
    pedidos.push({ caminho: url.pathname, query: Object.fromEntries(url.searchParams) });
    if (url.pathname === "/v2/search") {
      responderJson(res, 200, {
        data: { items: [], query: "matrix" },
        error: null,
        meta: { request_id: "req-1", api_version: "2", total: 0 },
      });
      return;
    }
    responderJson(res, 404, {
      data: null,
      error: { code: "not_found", message: "mídia não encontrada", request_id: "req-2" },
      meta: { request_id: "req-2", api_version: "2" },
    });
  }, async (baseUrl) => {
    const cliente = new KdklClient({ baseUrl });
    const busca = await cliente.buscarV2(" matrix ", { limit: 3, type: " movie ", include: "availability" });
    assert.deepEqual(busca.data.items, []);
    assert.equal(busca.meta.request_id, "req-1");
    await assert.rejects(cliente.midiaV2(999999, "movie"), (erro) => {
      assert.ok(erro instanceof KdklHttpError);
      assert.equal(erro.status, 404);
      assert.equal(erro.code, "not_found");
      assert.equal(erro.message, "mídia não encontrada");
      assert.equal(erro.requestId, "req-2");
      return true;
    });
  });
  assert.equal(pedidos[0].caminho, "/v2/search");
  assert.equal(pedidos[0].query.q, "matrix");
  assert.equal(pedidos[0].query.limit, "3");
  assert.equal(pedidos[0].query.type, "movie");
  assert.equal(pedidos[1].caminho, "/v2/media/movie/999999");
});

test("timeout e cancelamento usam erros proprios", async () => {
  const fetchQueNaoResponde = (entrada, init) => new Promise((resolve, reject) => {
    init.signal.addEventListener("abort", () => {
      const erro = new Error("abortado");
      erro.name = "AbortError";
      reject(erro);
    });
  });
  const cliente = new KdklClient({ fetch: fetchQueNaoResponde, timeout: 15 });
  await assert.rejects(cliente.saude(), KdklTimeoutError);
});

test("validacao local evita requisicoes invalidas", async () => {
  assert.throws(() => new KdklClient("ftp://localhost"), KdklValidationError);
  assert.throws(() => new KdklClient("http://usuario:senha@localhost"), KdklValidationError);
  assert.throws(() => new KdklClient({ timeout: Infinity }), KdklValidationError);
  assert.throws(() => new KdklClient({ timeout: 2147483648 }), KdklValidationError);
  const cliente = new KdklClient({ fetch: async () => ({ ok: true, status: 200, text: async () => "{}" }) });
  await assert.rejects(cliente.buscar(""), KdklValidationError);
  await assert.rejects(cliente.tocar("abc"), KdklValidationError);
  await assert.rejects(cliente.tocar(true), KdklValidationError);
  await assert.rejects(cliente.tocar(603, "anime"), KdklValidationError);
  await assert.rejects(cliente.tocar(603, "movie", { audio: "surround" }), KdklValidationError);
  await assert.rejects(cliente.request("GET", "/v1/saude", null), KdklValidationError);
  await assert.rejects(cliente.request("GET", "/v1/saude", { headers: "x" }), KdklValidationError);
  await assert.rejects(cliente.request("GET", "/v1/saude", { query: null }), KdklValidationError);
  await assert.rejects(cliente.request("GET", "/v1/saude", { query: { filtro: {} } }), KdklValidationError);
  const circular = {};
  circular.self = circular;
  await assert.rejects(cliente.request("POST", "/v1/favoritos", { body: circular }), KdklValidationError);
});
