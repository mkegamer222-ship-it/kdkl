# KDKL API Client para Node.js

Cliente oficial, sem dependências, para consumir a **KDKL API 3.1.0** em Node.js 18+.

O SDK não substitui o backend: ele conversa com o servidor Python da KDKL API por HTTP. Assim, a mesma instância atende CLI, Python e Node.js.

## Requisitos

- Node.js **18 ou superior** (`fetch` nativo).
- Uma KDKL API em execução, por exemplo em `http://127.0.0.1:8787`.

## Instalação

Dentro de um projeto Node.js:

```powershell
npm install ..\nodejs
```

Para desenvolver o próprio SDK:

```powershell
cd nodejs
npm test
```

## Início rápido

```js
const { KdklClient } = require("kdkl-api-client");

const kdkl = new KdklClient({
  baseUrl: process.env.KDKL_API_URL || "http://127.0.0.1:8787",
  apiKey: process.env.KDKL_API_KEY, // opcional
});

async function main() {
  const resultado = await kdkl.tocar(603, "movie", {
    audio: "dublado",
    verificar: false,
  });

  console.log(resultado.titulo);
  for (const servidor of resultado.servidores) {
    console.log(servidor.nome, servidor.qualidade, servidor.audio, servidor.url);
  }
}

main().catch(console.error);
```

A lista `servidores` já vem pronta para a interface:

- `Servidor Principal`: a melhor opção automática;
- `Servidor 1`, `Servidor 2`, ...: as alternativas, em ordem;
- os nomes das APIs não aparecem nessa lista;
- `servidor_principal` é um atalho para o primeiro item.

`resultado.faixas` e `resultado.recomendada` continuam disponíveis para diagnóstico e para quem precisa do identificador técnico do provedor.

## API pública v2

O cliente também fala o contrato público novo, com envelope `data`/`error`/`meta`, cursores e servidores neutros. É a opção recomendada para aplicativos novos.

```js
const resultado = await kdkl.resolverV2(603, "movie", { audio: "dublado" });
console.log(resultado.data.title);
console.log(resultado.data.playback.best.name); // Servidor Principal
```

| Método | Rota |
| --- | --- |
| `saudeV2()` | `GET /v2/health` |
| `buscarV2(consulta, opcoes?)` | `GET /v2/search` |
| `midiaV2(tmdbId, tipo?, opcoes?)` | `GET /v2/media/{tipo}/{id}` |
| `playbackV2(tmdbId, tipo?, opcoes?)` | `GET /v2/media/{tipo}/{id}/playback` |
| `resolverV2(tmdbId, tipo?, opcoes?)` | `GET /v2/resolve/{tipo}/{id}` |
| `openapiV2()` | `GET /v2/openapi.json` |

Os métodos `/v1` continuam disponíveis para compatibilidade e para operações administrativas.

## Métodos

Os métodos seguem os nomes da API em português.

| Método | Rota |
| --- | --- |
| `saude(provedores?)` | `GET /v1/saude` |
| `saudeReproducao(limite?)` | `GET /v1/saude/reproducao` |
| `provedores()` | `GET /v1/provedores` |
| `estatisticas()` | `GET /v1/estatisticas` |
| `buscar(consulta, opcoes?)` | `GET /v1/busca` |
| `titulo(tmdbId, tipo?, opcoes?)` | `GET /v1/titulo/tmdb/{tipo}/{id}` |
| `tituloPorRef(provedor, ref, opcoes?)` | `GET /v1/titulo/{provedor}/{ref}` |
| `tocar(tmdbId, tipo?, opcoes?)` | `GET /v1/tocar` |
| `tocarPorRef(provedor, ref, opcoes?)` | `GET /v1/tocar/{provedor}/{ref}` |
| `servidores(tmdbId, tipo?, opcoes?)` | atalho para `tocar().servidores` |
| `servidorPrincipal(tmdbId, tipo?, opcoes?)` | atalho para o primeiro servidor |
| `comparar(tmdbId, tipo?, opcoes?)` | `GET /v1/comparar` |
| `preferencias()` | `GET /v1/preferencias` |
| `salvarPreferencias(dados)` | `POST /v1/preferencias` |
| `redefinirPreferencias()` | `POST /v1/preferencias/redefinir` |
| `listarFavoritos(opcoes?)` | `GET /v1/favoritos` |
| `adicionarFavorito(dados)` | `POST /v1/favoritos` |
| `removerFavorito(chave)` | `DELETE /v1/favoritos/{chave}` |
| `continuar(opcoes?)` | `GET /v1/continuar` |
| `historico(opcoes?)` | `GET /v1/historico` |
| `registrarProgresso(dados)` | `POST /v1/progresso` |
| `sincronizarHistorico()` | `POST /v1/historico/sincronizar` |
| `removerHistorico(chave)` | `DELETE /v1/historico/{chave}` |
| `disponibilidade(opcoes?)` | `GET /v1/disponibilidade` |
| `lacunas(opcoes?)` | `GET /v1/lacunas` |
| `vinculos(opcoes?)` | `GET /v1/vinculos` |
| `sugerirVinculos(opcoes?)` | `GET /v1/vinculos/sugerir` |
| `criarVinculo(dados)` | `POST /v1/vinculos` |
| `sincronizarVinculos(opcoes?)` | `POST /v1/vinculos/sincronizar` |
| `identidade(tipo, tmdbId)` | `GET /v1/identidade/{tipo}/{id}` |
| `conflitos()` | `GET /v1/conflitos` |
| `sondar(url)` | `GET /v1/sonda` |
| `backup()` | `GET /v1/backup` |
| `request(metodo, caminho, opcoes?)` | chamada livre para novas rotas |

## Opções do cliente

```js
const kdkl = new KdklClient({
  baseUrl: "http://127.0.0.1:8787", // padrão
  apiKey: "sua-chave",              // opcional; X-API-Key
  timeout: 30000,                   // ms; 0 desativa
  fetch: customFetch,               // opcional, para testes/proxy
});
```

Também é possível usar `new KdklClient("http://127.0.0.1:8787")`.

## Erros

```js
const { KdklHttpError, KdklTimeoutError, KdklConnectionError } = require("kdkl-api-client");

try {
  await kdkl.tocar(603, "movie");
} catch (erro) {
  if (erro instanceof KdklHttpError) {
    console.error(erro.status, erro.code, erro.message, erro.requestId, erro.details);
  } else if (erro instanceof KdklTimeoutError) {
    console.error("a API demorou demais");
  } else if (erro instanceof KdklConnectionError) {
    console.error("API fora do ar");
  }
}
```

Classes exportadas: `KdklError`, `KdklHttpError`, `KdklConnectionError`, `KdklTimeoutError` e `KdklValidationError`. Em erros do `/v2`, `erro.requestId` traz o identificador de rastreio do servidor.

## Exemplo executável

Com a API rodando:

```powershell
cd nodejs
npm run example
```

O exemplo imprime os servidores de `tmdb:movie:603` (Matrix).

## Testes

```powershell
cd nodejs
npm test
```

Os testes usam apenas `node:test`, `node:assert` e `node:http`, sem instalar dependências.

## Observações

- O SDK requer Node.js 18+ por causa do `fetch` global.
- O backend continua sendo o servidor Python; o Node.js é um cliente oficial.
- A autenticação é opcional e usa o mesmo `X-API-Key` do servidor.
- O cliente não faz cache: cada chamada reflete o estado atual da API.
