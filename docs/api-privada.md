# KDKL API — CarnavalFlicks + PipocaTube + ZappTV + FenixFlix + FastCine + Veyra

**Versão 3.1.0 · API pública v2 com compatibilidade das rotas privadas v1**

Uma API com backend em Python e cliente oficial para Node.js que reúne **seis provedores** em um único contrato HTTP/CLI. O objetivo não é apenas criar um proxy: é fazer catálogos, identidades, áudios, qualidades e sessões conversarem para produzir coisas que nenhum deles entrega sozinho.

> **Uso pessoal e educacional.** O projeto conversa com serviços de terceiros, não contorna DRM e não hospeda conteúdo. Respeite os termos de uso e os direitos autorais de cada serviço. Em deploy público, proteja `/v1` e os endpoints de dados da `/v2` com `KDKL_CHAVE`; veja [a fachada de embed](api-publica.md) para os endpoints próprios do player.

## Sumário

1. [O que está pronto](#1-o-que-está-pronto)
2. [Arquitetura](#2-arquitetura)
3. [Os seis provedores](#3-os-seis-provedores)
4. [Funções que só existem com as APIs juntas](#4-funções-que-só-existem-com-as-apis-juntas)
5. [Instalação](#5-instalação)
6. [Início rápido](#6-início-rápido)
7. [Linha de comando](#7-linha-de-comando)
8. [API HTTP](#8-api-http)
9. [Exemplos de requisição e resposta](#9-exemplos-de-requisição-e-resposta)
10. [Configuração](#10-configuração)
11. [Dados, grafo e backup](#11-dados-grafo-e-backup)
12. [Testes](#12-testes)
13. [Limitações e segurança](#13-limitações-e-segurança)
14. [Solução de problemas](#14-solução-de-problemas)
15. [Estrutura do projeto](#15-estrutura-do-projeto)

---

## 1. O que está pronto

- **Busca federada** nos catálogos dos seis provedores, com deduplicação por provedor e agrupamento por identidade TMDB ou por título/ano compatíveis.
- **API pública v2 recomendada**: envelope `data`/`error`/`meta`, paginação por cursor, nomes neutros, OpenAPI 3.1 e SDK Node.js. A API privada `/v1` continua disponível para compatibilidade e operações administrativas.
- **Ficha fundida**: um único registro canônico (`tmdb:{tipo}:{id}`) com metadados, temporadas, episódios, disponibilidade e referências diretas por TMDB.
- **Reprodução com failover e ranking**: consulta vínculos e provedores com resolução direta por TMDB; para fontes sem vínculo, pesquisa por título/ano usando metadados locais ou TMDB. Uma falha não impede outros provedores. URLs são deduplicadas, streams podem ser testados com `Range` e as faixas são ordenadas por qualidade, áudio, provedor, verificação e latência.
- **Preferências de qualidade e áudio**: ordem de resolução preferida (padrão 2160 → 1080 → 720 → 480) e de áudio (padrão dublado → nacional → legendado → original), com pesos configuráveis.
- **Servidores automáticos**: escolhe a melhor faixa de cada provedor e entrega uma lista neutra com **Servidor Principal**, **Servidor 1**, **Servidor 2** e assim por diante, sem expor o nome da API no seletor.
- **Comparador de fontes**: mostra, por provedor, qualidades, áudios (incluindo dublado/nacional), streams verificados e a melhor opção.
- **Favoritos compartilhados**: uma lista única por `tmdb:{tipo}:{id}`, independente do provedor onde o título foi encontrado.
- **Retomada unificada**: um histórico só, independente do provedor onde o usuário parou; opcionalmente reenvia o progresso para a API nativa.
- **Matriz de disponibilidade e lacunas**: mostra quem tem cada título/temporada e o que falta em cada catálogo.
- **Triangulação de identidade**: compara título e ano entre fontes, aponta divergências, lista conflitos e sugere vínculos para provedores ausentes.
- **Saúde federada**: verifica os provedores e, opcionalmente, testa reprodução ponta a ponta em títulos multi-fonte.
- **CLI e servidor HTTP** em português, sem framework web; o núcleo usa apenas a biblioteca padrão.

Os clientes e mapas necessários foram organizados em `fornecedores/`. Os pacotes ZIP originais de referência não são copiados para este repositório: o código vendorizado necessário já está separado em diretórios, evitando duplicar arquivos binários. Os adaptadores carregam módulos opcionalmente.

## 2. Arquitetura

```text
CLI (argparse)                 HTTP (ThreadingHTTPServer)
       \                         /
        \_______________________/
                    |
               Registro
   (configuração, grafo, TMDB, histórico,
    preferências, favoritos e comparador)
                    |
  +-----------------+------------------+
  |                 |                  |
Busca            Títulos           Reprodução
Disponibilidade  Identidade        Saúde
  |                 |                  |
  +-----------------+------------------+
                    |
  Adaptadores: CarnavalFlicks | PipocaTube | ZappTV | FenixFlix | FastCine | Veyra
                    |
  fornecedores/ (clientes e dados originais vendorizados)
```

O coração da junção é o **grafo de vínculos**. Cada entrada tem uma chave canônica:

```text
tmdb:movie:603
tmdb:tv:1622
```

Dentro dela ficam as referências nativas de cada provedor (`movieId`, `contentId`, `resid`, IDs Stremio), com confiança, votos, status e, para séries, um mapa de temporada → referência. É isso que permite falar a mesma língua com protocolos completamente diferentes.

Status possíveis de um vínculo:

| Status | Significado |
| --- | --- |
| `confirmado` | Dois ou mais votos independentes, ou uma fonte verificada com confiança alta. |
| `provavel` | Voto único ou confiança intermediária. |
| `manual` | Criado explicitamente por `vincular`. |
| `conflito` | O mesmo título aponta para IDs TMDB incompatíveis. |

## 3. Os seis provedores

| Provedor | Protocolo | Identificadores | Séries | Reprodução | Progresso |
| --- | --- | --- | --- | --- | --- |
| **CarnavalFlicks 2.1.3** | JSON + AES/CBC, `securityKey`, assinatura | `movieId`, `episodeId` | Temporadas com `movieId` próprio | `getVideo2`, HLS, legendas, resoluções 480/720/1080 | `watchHistory/report` |
| **PipocaTube v1.1** | JSON + HTML scraping, player `SECURE_CONFIG` | `contentId`, `episodeId` | Temporadas e episódios por `ep=` | Player revela `tmdbId` e stream; resolve redirect | `save_progress` |
| **ZappTV 1.0.29** | Protobuf binário, AES-ECB, URLs assinadas | `resid` de título/temporada, `resid` de episódio | `resid` por temporada | `playback/v5`, múltiplos streams e áudios | Não possui endpoint de progresso |
| **FenixFlix 1.3.1** | Stremio addon JSON over HTTP | `tt...`, `tmdb:...`, `dramabox`, `zeusanime2:` | Episódios por `<id>:<temporada>:<episódio>` | `/stream/...` → `/r/hf_<token>` (302 para CDN), MP4/HLS | Não possui endpoint de progresso |
| **FastCine 0.3.0** | Stremio addon JSON over HTTP, chave no caminho | `fc:...`; `tt...` só no stream | Vídeos `fc:...:<temporada>:<episódio>` | `/stream/...` → `/p/<token>.mp4`, tokens rotativos | Não possui endpoint de progresso |
| **Veyra 2.1.5** | Stremio addon JSON over HTTP, chave/config no caminho | `tmdb:<id>`, `veyra:<fonte>:<tipo>:<id>`, `tt...` no stream | Vídeos `veyra:...:<temporada>:<episódio>` | Links assinados (48 h) → 302 para CDN, MP4/HLS | Não possui endpoint de progresso |

Cada adaptador normaliza o que é diferente:

- **Carnaval** usa `movieType == 2` para filme e o restante para série; a temporada é resolvida para outro `movieId`.
- **Pipoca** usa `type=filme|serie`; o ano e os episódios vêm do HTML; o player pode confirmar o TMDB automaticamente.
- **Zapp** usa `category`/campo 26 para distinguir série; a temporada vem do campo 25 ou do mapa TMDB local.
- **FenixFlix** é um addon Stremio: não tem busca textual nos catálogos, então a busca usa o catálogo em cache (populares e recentes) e a reprodução/ficha usam resolução direta por `tmdb:<id>` quando o ID é conhecido.

### 3.1 FenixFlix em detalhe

O cliente `fornecedores/fenixflix/fenixflix.py` é preservado como veio no pacote. O adaptador `kdkl_api/provedores/fenix.py` acrescenta:

- quatro catálogos (`populares_fenix` e `recentes_servidor`, em `movie` e `series`);
- cache local em `dados/cache/fenixflix_catalogo.json`, com TTL configurável (6 h por padrão);
- busca por similaridade **dentro desse cache**;
- resolução direta `tmdb:<id>` para reprodução e metadados, mesmo sem vínculo no grafo;
- leitura de `name/title/description` dos streams para inferir qualidade (2160/1080/720/480) e áudio (dublado/legendado);
- `/health` para a saúde federada.

O addon não oferece catálogo de busca por texto, nem endpoint de progresso. Quando `/stream` devolve `streams: []`, isso significa que a fonte está rotativa naquele momento; a API reporta o aviso em vez de inventar uma URL.

### 3.2 FastCine em detalhe

O adaptador `kdkl_api/provedores/fastcine.py` fala com `https://addon.fastcine.cc/c/<chave>/...` sem dependências externas.

- Busca textual usa o catálogo `fc_busca`; `/meta` só aceita IDs `fc:`.
- O resolvedor converte título/ano do grafo ou do TMDB em ID FastCine antes de obter metadados e streams; séries usam ID próprio por episódio.
- O playback conserva todas as faixas, áudio e qualidade. Os tokens de `/p/<token>.mp4` são rotativos.
- A chave pode ser personalizada com `KDKL_FASTCINE_KEY`; o host, com `KDKL_FASTCINE_HOST`.

### 3.3 Veyra em detalhe

O adaptador `kdkl_api/provedores/veyra.py` usa o prefixo `/{config}~{chave}/` do addon.

- Metadados e playback aceitam `tmdb:<id>` diretamente.
- Os catálogos ignoram `search`; a busca federada indexa uma amostra configurável em `KDKL_VEYRA_PAGINAS`, com cache em `dados/cache/veyra_catalogo_*.json`.
- Links assinados duram até 48 horas. O adaptador conserva `notWebReady`, `bingeGroup`, qualidade, áudio, tamanho e expiração; a camada de reprodução remove faixas não utilizáveis no navegador ou já expiradas.
- Canais só aparecem se a configuração do link incluir `-canais`. Evite varreduras em massa; respostas `403`/`429` indicam chave/configuração inválida ou limitação temporária.
- Configure `KDKL_VEYRA_KEY`, `KDKL_VEYRA_CONFIG`, `KDKL_VEYRA_BASE`, `KDKL_VEYRA_PAGINAS` e `KDKL_VEYRA_CACHE_TTL` conforme necessário.

## 4. Funções que só existem com as APIs juntas

### 4.1 Busca federada com identidade única

Uma busca retorna um grupo por título, não seis listas separadas. O agrupamento usa o grafo quando existe e, quando não existe, compara tipo, ano e similaridade de título normalizado (artigos, acentos e pontuação são removidos).

A busca do FenixFlix é limitada ao catálogo em cache; o Veyra indexa apenas a amostra de páginas configurada. Para títulos fora dessas amostras, a reprodução federada ainda pode resolver diretamente por TMDB (FastCine e Veyra) ou pesquisar título/ano nos provedores. Configure `TMDB_API_KEY` ou `TMDB_BEARER` para descoberta de alternativas quando não houver metadados locais.

```powershell
python -m kdkl_api buscar "matrix" --limite 10
```

```http
GET /v1/busca?q=matrix&limite=10
```

### 4.2 Ficha fundida

Reúne metadados dos provedores e, se configurado, do TMDB. Episódios de temporadas diferentes são consolidados por `(temporada, número)`. Divergências de título aparecem em `avisos`. Provedores com resolução direta (FenixFlix, FastCine e Veyra) entram em `diretos` mesmo sem vínculo.

```http
GET /v1/titulo/tmdb/tv/1622?temporada=1
```

### 4.3 Failover, qualidade e áudio

Tenta todos os provedores vinculados em paralelo. Se um falhar, os outros continuam. Provedores com `resolver_tmdb_direto` também são consultados por TMDB quando não há vínculo específico. As faixas são deduplicadas por URL e ranqueadas com os pesos de preferência:

```text
0,40 × qualidade + 0,30 × áudio + 0,10 × provedor + 0,10 × verificação + 0,10 × latência
```

A ordem de qualidade é uma **prioridade**, não um valor absoluto: com a ordem padrão `[2160, 1080, 720, 480]`, um 2160 vence um 1080; com `[1080, 2160]`, um 1080 vence um 2160. O mesmo vale para áudio: `["dublado", "legendado"]` prefere dublado, mas ainda aceita legendado. Para proibir áudio fora da lista, ligue `exigir_audio` nas preferências.

Quando a verificação está ligada, o servidor faz `Range: bytes=0-1023` em até oito URLs. Uma faixa verificada tem prioridade sobre uma não verificada. O campo `recomendada` aponta para a melhor opção, e `pontuacao_detalhe` mostra como a nota foi composta.

A resposta também traz `servidores`: uma opção por provedor, usando a melhor faixa de cada um, já ordenada pelo mesmo ranking. A primeira recebe o rótulo **Servidor Principal**, a segunda **Servidor 1**, a terceira **Servidor 2** e assim por diante. O nome do provedor não aparece nessa lista; use `servidor_principal` para iniciar o player e `servidores` para montar o seletor de servidores.

```http
GET /v1/tocar?tmdb_id=603&tipo=movie&qualidade=1080&audio=dublado
GET /v1/tocar/fenixflix/tmdb:157336?tipo=movie
```

`audio=dublado|nacional|legendado|original` apenas **prioriza** aquele tipo no ranking. Ele não filtra sozinho; use `exigir_audio` para obrigar.

### 4.4 Preferências de qualidade, áudio e pesos

As preferências ficam em `dados/preferencias.json` e valem para todos os clientes. A ordem padrão é:

- qualidade: `2160, 1080, 720, 480`;
- áudio: `dublado, nacional, legendado, original`;
- pesos: qualidade 0,40; áudio 0,30; provedor 0,10; verificação 0,10; rapidez 0,10.

```powershell
python -m kdkl_api preferencias
python -m kdkl_api preferencias --qualidade 1080,720 --audio legendado,dublado
python -m kdkl_api preferencias --redefinir
```

```http
GET  /v1/preferencias
POST /v1/preferencias
POST /v1/preferencias/redefinir
```

Exemplo de `POST /v1/preferencias`:

```json
{
  "qualidade": [1080, 2160, 720],
  "audio": ["dublado", "legendado"],
  "exigir_audio": false,
  "pesos": {"qualidade": 0.5, "audio": 0.25, "provedor": 0.1, "verificacao": 0.1, "rapidez": 0.05}
}
```

Os pesos são normalizados para somar 1. Alterar a ordem altera imediatamente `/v1/tocar`, `/v1/comparar` e o campo `recomendada`.

### 4.5 Comparador de fontes

Compara a reprodução de um título entre os provedores, sem escolher por você. Retorna qualidades, áudios, quantos streams foram verificados, a melhor pontuação e a recomendação.

```powershell
python -m kdkl_api comparar 603 --tipo movie --sem-verificar
```

```http
GET /v1/comparar?tmdb_id=603&tipo=movie&verificar=0
```

### 4.6 Favoritos compartilhados

Uma lista única por título canônico. O mesmo favorito serve para todos os provedores; não é uma lista por app.

```powershell
python -m kdkl_api favoritos adicionar --tmdb-id 603 --tipo movie --titulo "Matrix" --ano 1999
python -m kdkl_api favoritos listar --tipo movie
python -m kdkl_api favoritos remover --chave tmdb:movie:603
```

```http
GET    /v1/favoritos?tipo=movie
POST   /v1/favoritos
DELETE /v1/favoritos/tmdb:movie:603
```

### 4.7 Retomada e histórico únicos

Um único `historico.json` guarda a posição por `tmdb:{tipo}:{id}` + temporada + episódio, mesmo que o usuário alterne entre provedores. `POST /v1/progresso` pode gravar localmente e, com `"enviar": true`, repassar para a API nativa do provedor.

```http
GET /v1/continuar?limite=20
POST /v1/historico/sincronizar
```

### 4.8 Matriz de disponibilidade e lacunas

Para cada título do grafo, mostra quem tem, quem não tem e quantas temporadas estão cobertas. As lacunas listam exatamente os provedores ausentes, o que direciona a busca por novos vínculos.

```http
GET /v1/disponibilidade?tipo=tv&limite=50
GET /v1/lacunas?tipo=movie&limite=30
```

### 4.9 Triangulação, conflitos e sugestões

Compara as fichas dos provedores entre si e com o TMDB. O resultado mostra `consistente`, `divergencias` e `similaridade_media`. `sugerir` procura, nos provedores ausentes, candidatos com similaridade ≥ 0,88 e ano compatível — sem alterar o grafo automaticamente.

```http
GET /v1/identidade/movie/603
GET /v1/conflitos
GET /v1/vinculos/sugerir?tmdb_id=603&tipo=movie
```

### 4.10 Saúde federada

Cada provedor informa seu próprio estado (chave, sessão, host, `/health`). Com `--reproduzir`, o sistema escolhe títulos multi-fonte e tenta obter uma faixa de cada um.

```powershell
python -m kdkl_api saude --reproduzir --limite 3
```

## 5. Instalação

Requisitos: **Python 3.11+** e Windows, Linux ou macOS. A suíte foi validada em Python 3.11; o SDK Node.js requer **Node.js 18+**.

No diretório raiz do repositório, crie e ative um ambiente virtual:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

No Linux/macOS, ative com `source .venv/bin/activate`.

Dependências:

| Pacote | Usado por | Observação |
| --- | --- | --- |
| `requests` | PipocaTube | HTTP com sessão e redirects. |
| `cryptography` | CarnavalFlicks | AES/CBC do envelope. |
| `protobuf` | ZappTV | Decodificação das respostas binárias. |
| — | FenixFlix | Apenas biblioteca padrão (`urllib`). |

O núcleo HTTP, a CLI, o grafo, o histórico, as preferências, os favoritos e os testes usam apenas a biblioteca padrão. Se uma dependência faltar, somente o adaptador correspondente fica indisponível; os outros continuam funcionando.

O SDK em `nodejs/` também é independente: usa apenas `fetch`, `URL`, `node:http` e `node:test` do próprio Node.js 18+.

Se preferir, o script `iniciar_api.ps1` cria a `.venv`, instala as dependências e sobe o servidor:

```powershell
.\iniciar_api.ps1 -Porta 8787
```

Na primeira execução, importe os mapas TMDB dos provedores:

```powershell
python -m kdkl_api sincronizar
```

O FenixFlix não publica um `tmdb_map.json` no pacote; a integração dele é feita por resolução direta de TMDB e pelo catálogo em cache. O comando continua importando os mapas dos outros provedores.

## 6. Início rápido

### Subir o servidor

```powershell
python -m kdkl_api servir --host 127.0.0.1 --porta 8787
# ou, com importação inicial dos vínculos e abertura do navegador:
python -m kdkl_api servir --sincronizar --abrir
```

Abra `http://127.0.0.1:8787/` para usar a interface Player/Documentação; o índice JSON das rotas fica em `/api`. O servidor é `ThreadingHTTPServer`, com CORS `*` para respostas da API e autenticação opcional das rotas privadas. Respostas JSON incluem `X-Request-ID`, e corpos acima de 1 KB são comprimidos com gzip quando o cliente envia `Accept-Encoding: gzip`.

### Primeiro fluxo completo

```powershell
# 1. confira os provedores
python -m kdkl_api saude

# 2. importe os vínculos conhecidos
python -m kdkl_api sincronizar

# 3. busque
python -m kdkl_api buscar "matrix"

# 4. veja a ficha fundida
python -m kdkl_api titulo 603 --tipo movie

# 5. ajuste qualidade/áudio
python -m kdkl_api preferencias --qualidade 1080,2160 --audio dublado,legendado

# 6. reproduza com failover e prioridade
python -m kdkl_api tocar 603 --tipo movie --audio dublado --sem-verificar

# 7. compare as fontes
python -m kdkl_api comparar 603 --tipo movie --sem-verificar

# 8. favorite e grave progresso
python -m kdkl_api favoritos adicionar --tmdb-id 603 --tipo movie --titulo "Matrix" --ano 1999
python -m kdkl_api progresso --tmdb-id 603 --tipo movie --posicao 900 --duracao 8160 --provedor pipocatube --ref 16452 --titulo "Matrix" --ano 1999
python -m kdkl_api continuar
```

### Cliente Node.js

O backend continua em Python, mas o projeto inclui um SDK oficial para Node.js 18+, sem dependências externas. Ele consome a mesma API HTTP e devolve os mesmos campos, incluindo `servidores` e `servidor_principal`.

```powershell
cd seu-projeto-node
npm install ..\nodejs
```

```js
const { KdklClient } = require("kdkl-api-client");

const kdkl = new KdklClient({
  baseUrl: "http://127.0.0.1:8787",
  apiKey: process.env.KDKL_API_KEY, // opcional
});

const resultado = await kdkl.tocar(603, "movie", {
  audio: "dublado",
  verificar: false,
});

for (const servidor of resultado.servidores) {
  console.log(servidor.nome, servidor.qualidade, servidor.url);
}
```

A documentação completa do SDK, a tabela de métodos e os tipos TypeScript estão em `nodejs/README.md`. Para rodar os testes do SDK:

```powershell
cd nodejs
npm test
```

## 7. Linha de comando

As opções comuns (`--dados`, `--timeout`, `--preferencia`, `--tmdb-chave`) pertencem a **cada subcomando** e devem vir depois dele:

```powershell
python -m kdkl_api buscar "matrix" --limite 5 --preferencia pipocatube,zapptv,carnavalflicks,fenixflix
```

| Comando | Para que serve |
| --- | --- |
| `servir` | Sobe o servidor HTTP (`--host`, `--porta`, `--sincronizar`, `--abrir`). |
| `saude` | Verifica os provedores; `--reproduzir` testa reprodução. |
| `sincronizar` | Importa os mapas TMDB dos provedores; `--sem-exemplos` ignora exemplos. |
| `buscar` | Busca federada; `--sem-tmdb` desliga a busca complementar no TMDB. |
| `titulo` | Ficha fundida por TMDB (`--tipo`, `--temporada`, `--sem-episodios`). |
| `tocar` | Reprodução federada (`--tipo`, `--temporada`, `--episodio`, `--qualidade`, `--audio`, `--sem-verificar`). |
| `continuar` | Itens em andamento no histórico unificado. |
| `historico` | Histórico recente. |
| `progresso` | Grava progresso; `--enviar` repassa ao provedor. |
| `disponibilidade` | Matriz; `--ids tmdb:movie:603,tmdb:tv:1622` seleciona títulos. |
| `lacunas` | Provedores ausentes por título. |
| `vinculos` | Lista o grafo (`--q`, `--tipo`, `--limite`). |
| `conflitos` | Lista conflitos de identidade. |
| `identidade` | Triangula um título TMDB. |
| `sugerir` | Sugere vínculos para provedores ausentes. |
| `vincular` | Grava um vínculo manual (`--provedor`, `--ref`, `--temporada`). |
| `preferencias` | Mostra/atualiza qualidade, áudio e pesos; `--redefinir` volta ao padrão. |
| `favoritos` | `listar`, `adicionar`, `remover` e `resumo` da lista compartilhada. |
| `comparar` | Compara qualidades/áudios por provedor para um TMDB ID. |
| `estatisticas` | Resumo de grafo, provedores, preferências e favoritos. |
| `exportar` | Exporta grafo + histórico + preferências + favoritos (`--saida backup.json`). |
| `importar` | Importa um backup de grafo. |
| `sonda` | Testa uma URL de mídia com `Range`. |

Exemplos de séries e vínculos:

```powershell
python -m kdkl_api titulo 1622 --tipo tv --temporada 1
python -m kdkl_api tocar 1622 --tipo tv --temporada 1 --episodio 1 --audio legendado
python -m kdkl_api sugerir --tmdb-id 603 --tipo movie
python -m kdkl_api vincular 603 --tipo movie --provedor zapptv --ref 123456 --confianca 0.95
python -m kdkl_api disponibilidade --ids tmdb:movie:603,tmdb:tv:1622
```

## 8. API HTTP

### 8.1 API pública v2 (recomendada)

Todas as respostas da v2 usam o envelope `data`/`error`/`meta`; `request_id` também é enviado no cabeçalho `X-Request-ID`. A versão aparece em `X-API-Version`. Consulte a especificação OpenAPI em `/v2/openapi.json` e o playground público em `/v2/docs`.

| Método | Rota | Principais parâmetros |
| --- | --- | --- |
| GET | `/v2` | Índice do contrato e links para docs e legado. |
| GET | `/v2/search` | `q` (2–200), `limit` (1–50), `cursor`, `type`, `include=availability`. |
| GET | `/v2/media/{type}/{id}` | `season`, `include=availability,episodes,playback`. |
| GET | `/v2/media/{type}/{id}/playback` | `season`, `episode`, `quality`, `audio`. |
| GET | `/v2/media/{type}/{id}/availability` | `season`. |
| GET | `/v2/resolve/{type}/{id}` | Ficha, disponibilidade e reprodução em uma chamada; aceita `season`, `episode`, `quality`, `audio`. |
| GET | `/v2/health` | Saúde resumida; não testa URLs de stream. |
| GET | `/v2/openapi.json` | OpenAPI 3.1; público mesmo quando a chave está ativada. |
| GET | `/v2/docs` | Playground HTML; público mesmo quando a chave está ativada. |

`type` é `movie` ou `tv`; `audio` pode ser `dublado`, `nacional`, `legendado` ou `original`. O cursor é opaco: envie exatamente `meta.next_cursor` para buscar a próxima página.

O playback devolve `best` e uma lista `servers` com até 20 faixas web-ready ranqueadas, não apenas uma por provedor. Cada faixa tem identificador/rótulo neutro; o primeiro servidor é o principal. `expires_at` é um timestamp Unix em segundos ou `null`. URLs malformadas, assinaturas vencidas e faixas marcadas como `notWebReady` são descartadas antes de chegar ao contrato público. `verified`/`verification` refletem uma sonda HTTP, não uma garantia de reprodução ponta a ponta. As URLs continuam sendo de terceiros e podem expirar ou ficar indisponíveis depois da resposta.

Exemplo:

```bash
curl "https://SUA-API/v2/media/movie/603/playback?quality=1080&audio=dublado"
```

```json
{
  "data": {
    "best": {"id": "server-1", "name": "Servidor Principal", "primary": true, "url": "https://cdn.example/video.m3u8", "expires_at": 1796400000},
    "servers": [{"id": "server-1", "name": "Servidor Principal", "primary": true}, {"id": "server-2", "name": "Servidor 1", "primary": false}],
    "warnings": []
  },
  "error": null,
  "meta": {"request_id": "a1b2c3d4e5f60708", "api_version": "2", "took_ms": 12.4}
}
```

### 8.2 API privada v1 (compatibilidade)

As rotas abaixo continuam devolvendo o formato legado. Erros seguem o formato:

```json
{
  "erro": "nao_encontrado",
  "mensagem": "TMDB movie:999999 nao tem vinculo com nenhum provedor",
  "detalhe": "sincronize os vinculos: python -m kdkl_api sincronizar"
}
```

| Método | Rota | Principais parâmetros |
| --- | --- | --- |
| GET | `/` | Índice de rotas e versão. |
| GET | `/v1/saude` | `provedores=zapptv,pipocatube,fenixflix` |
| GET | `/v1/saude/reproducao` | `limite=3` |
| GET | `/v1/provedores` | Lista adaptadores, vínculos por provedor e TMDB. |
| GET | `/v1/estatisticas` | Resumo geral. |
| GET | `/v1/busca` | `q`, `limite`, `provedores`, `tmdb=0` |
| GET | `/v1/titulo/tmdb/{tipo}/{id}` | `temporada`, `provedores`, `episodios=0`, `tmdb=0` |
| GET | `/v1/titulo/{provedor}/{ref}` | `temporada`, `episodio` |
| GET | `/v1/tocar` | `tmdb_id`, `tipo`, `temporada`, `episodio`, `qualidade`, `audio`, `provedores`, `verificar=0`, `limite` |
| GET | `/v1/tocar/{provedor}/{ref}` | `temporada`, `episodio`, `qualidade`, `audio`, `verificar=0` |
| GET | `/v1/preferencias` | Mostra qualidade, áudio, `exigir_audio` e pesos. |
| POST | `/v1/preferencias` | Corpo JSON parcial ou completo. |
| POST | `/v1/preferencias/redefinir` | Volta ao padrão. |
| GET | `/v1/favoritos` | `tipo` opcional. |
| POST | `/v1/favoritos` | Corpo JSON abaixo. |
| DELETE | `/v1/favoritos/{chave}` | Remove pelo ID canônico. |
| GET | `/v1/comparar` | `tmdb_id`, `tipo`, `temporada`, `episodio`, `provedores`, `verificar=0`, `audio` |
| POST | `/v1/progresso` | Corpo JSON abaixo. |
| GET | `/v1/continuar` | `limite`, `tipo` |
| GET | `/v1/historico` | `limite`, `tipo` |
| POST | `/v1/historico/sincronizar` | Sem corpo obrigatório. |
| GET | `/v1/disponibilidade` | `ids`, `tipo`, `temporada`, `limite` |
| GET | `/v1/lacunas` | `tipo`, `temporada`, `limite` |
| GET | `/v1/vinculos` | `q`, `tipo`, `offset`, `limite`; `total` reflete o filtro |
| POST | `/v1/vinculos` | Corpo JSON abaixo. |
| POST | `/v1/vinculos/sincronizar` | `{"incluir_exemplos": true}` |
| GET | `/v1/vinculos/sugerir` | `tmdb_id` (opcional), `tipo`, `provedores`, `limite` |
| GET | `/v1/identidade/{tipo}/{id}` | Sem parâmetros. |
| GET | `/v1/conflitos` | Sem parâmetros. |
| GET | `/v1/sonda` | `url` |
| GET | `/v1/backup` | Exporta grafo + histórico + preferências + favoritos. |
| DELETE | `/v1/historico/{chave}` | Remove uma entrada. |

### 8.3 Autenticação

Defina `KDKL_CHAVE` para exigir uma chave nas rotas privadas `/v1/*` e nos endpoints de dados da `/v2` (o preflight CORS continua aberto). `/v2/docs` e `/v2/openapi.json` continuam públicos. A fachada de embed `/api/v1/*`, os health checks de processo e o player `/embed/*` não recebem nem precisam dessa chave; o playback do embed usa um token HMAC curto emitido quando o player é carregado em iframe:

```http
X-API-Key: minha-chave
# ou
Authorization: Bearer minha-chave
```

Sem a variável, a API privada `/v1` aceita qualquer requisição; mantenha `KDKL_CHAVE` definida em qualquer deploy público. Por padrão o servidor local escuta em `127.0.0.1`; no Render, o comando de inicialização faz bind em `0.0.0.0`.

## 9. Exemplos de requisição e resposta

### Busca

```powershell
curl.exe "http://127.0.0.1:8787/v1/busca?q=matrix&limite=5&tmdb=0"
```

```json
{
  "consulta": "matrix",
  "total": 1,
  "resultados": [
    {
      "id": "tmdb:movie:603",
      "tmdb_id": 603,
      "tipo": "movie",
      "titulo": "Matrix",
      "ano": 1999,
      "fontes": ["carnavalflicks", "pipocatube", "zapptv"],
      "vinculo": {"status": "confirmado", "confianca": 0.999, "votos": 3}
    }
  ],
  "por_provedor": {"carnavalflicks": 1, "pipocatube": 1, "zapptv": 1},
  "erros": {},
  "avisos": []
}
```

### Reprodução com qualidade e áudio

```json
{
  "id": "tmdb:movie:603",
  "tmdb_id": 603,
  "tipo": "movie",
  "titulo": "Matrix",
  "audio_solicitado": "dublado",
  "preferencias": {
    "qualidade": [2160, 1080, 720, 480],
    "audio": ["dublado", "nacional", "legendado", "original"],
    "exigir_audio": false,
    "pesos": {"qualidade": 0.4, "audio": 0.3, "provedor": 0.1, "verificacao": 0.1, "rapidez": 0.1}
  },
  "faixas": [
    {
      "provedor": "fenixflix",
      "url": "http://fenixflix.exemplo/r/hf_token",
      "midia": "mp4",
      "qualidade": 2160,
      "audios": [{"tipo": "dublado", "rotulo": "Dublado"}],
      "audio_principal": "dublado",
      "audio_rotulo": "Dublado",
      "prioridade_qualidade": 0,
      "prioridade_audio": 0,
      "verificacao": {"ok": true, "status": 206, "content_type": "video/mp4"},
      "pontuacao": 0.98,
      "pontuacao_detalhe": {"qualidade": 1.0, "audio": 1.0, "provedor": 0.8, "verificacao": 1.0, "rapidez": 1.0}
    }
  ],
  "recomendada": {"provedor": "fenixflix", "qualidade": 2160, "audio_principal": "dublado"},
  "servidores": [
    {
      "nome": "Servidor Principal",
      "principal": true,
      "url": "http://fenixflix.exemplo/r/hf_token",
      "qualidade": 2160,
      "audio": "dublado",
      "audio_rotulo": "Dublado",
      "pontuacao": 0.98,
      "verificacao": {"ok": true, "status": 206}
    }
  ],
  "servidor_principal": {
    "nome": "Servidor Principal",
    "principal": true,
    "url": "http://fenixflix.exemplo/r/hf_token",
    "qualidade": 2160,
    "audio": "dublado"
  },
  "legendas": [],
  "avisos": ["consulta direta por TMDB em: fenixflix"],
  "retomar": null
}
```

### Preferências

```http
POST /v1/preferencias
Content-Type: application/json

{"qualidade": [1080, 720], "audio": ["legendado", "dublado"], "exigir_audio": true}
```

### Favorito

```json
{
  "tmdb_id": 603,
  "tipo": "movie",
  "titulo": "Matrix",
  "ano": 1999,
  "poster": "https://image.tmdb.org/t/p/w500/exemplo.jpg",
  "provedores": ["carnavalflicks", "pipocatube"],
  "observacao": "rever com dublagem"
}
```

Resposta (`201`):

```json
{
  "chave": "tmdb:movie:603",
  "tmdb_id": 603,
  "tipo": "movie",
  "titulo": "Matrix",
  "ano": 1999,
  "provedores": ["carnavalflicks", "pipocatube"],
  "criadoEm": "2026-11-30T03:00:00Z",
  "atualizadoEm": "2026-11-30T03:00:00Z"
}
```

### Gravar progresso

```json
{
  "tmdb_id": 603,
  "tipo": "movie",
  "temporada": null,
  "episodio": null,
  "posicao": 900,
  "duracao": 8160,
  "provedor": "pipocatube",
  "ref": {"id": "16452", "provedor": "pipocatube", "tipo": "movie"},
  "titulo": "Matrix",
  "ano": 1999,
  "enviar": true
}
```

Resposta (`201`):

```json
{
  "historico": {
    "chave": "tmdb:movie:603:0:0",
    "posicao": 900,
    "duracao": 8160,
    "percentual": 11.03,
    "concluido": false,
    "provedor": "pipocatube"
  },
  "envio": {"suportado": true, "ok": true}
}
```

### Criar vínculo manual

```json
{
  "tmdb_id": 603,
  "tipo": "movie",
  "provedor": "zapptv",
  "ref": {"id": "123456"},
  "temporada": null,
  "confianca": 0.95,
  "fonte": "manual",
  "verificado": true
}
```

## 10. Configuração

Tudo é opcional. As variáveis de ambiente são lidas por `Configuracao.de_ambiente()`.

| Variável | Padrão | Efeito |
| --- | --- | --- |
| `KDKL_RAIZ` | pasta do projeto | Raiz usada para resolver `dados` e `fornecedores`. |
| `KDKL_DADOS` | `./dados` | Pasta de grafo, histórico, estado, preferências, favoritos e cache. |
| `KDKL_FORNECEDORES` | `./fornecedores` | Pasta dos clientes vendorizados. |
| `KDKL_LIMITE_BUSCA` | `20` | Máximo de resultados federados. |
| `KDKL_LIMITE_PROVEDOR` | `10` | Resultados pedidos a cada provedor. |
| `KDKL_TIMEOUT` | `20` | Timeout de rede, em segundos. |
| `KDKL_TIMEOUT_PROBE` | `6` | Timeout do teste de stream. |
| `KDKL_BYTES_PROBE` | `1024` | Bytes lidos no `Range` do probe. |
| `KDKL_SONDA_PRIVADA` | `0` | Permite testar streams em localhost/redes privadas. Mantenha desligado fora de testes locais. |
| `KDKL_PREFERENCIA` | `carnavalflicks,pipocatube,zapptv,fenixflix,fastcine,veyra` | Ordem de preferência no ranking. |
| `KDKL_PROVEDORES` | Todos os seis | Provedores ativos. |
| `KDKL_QUALIDADE` | `2160,1080,720,480` | Ordem inicial de qualidade quando ainda não há `preferencias.json`. |
| `KDKL_AUDIO` | `dublado,nacional,legendado,original` | Ordem inicial de áudio quando ainda não há `preferencias.json`. |
| `KDKL_EXIGIR_AUDIO` | `0` | Filtra faixas sem áudio na lista inicial. |
| `KDKL_FENIX_DELAY` | `2.0` | Intervalo mínimo entre chamadas ao FenixFlix. |
| `KDKL_FENIX_CACHE_TTL` | `21600` | TTL do catálogo FenixFlix em segundos (6 h). |
| `KDKL_FASTCINE_HOST` | `https://addon.fastcine.cc` | Host do addon FastCine. |
| `KDKL_FASTCINE_KEY` | chave pública padrão do addon | Chave do link FastCine; use a sua quando disponível. |
| `KDKL_VEYRA_BASE` | `https://veyra.shardweb.app` | Host do addon Veyra. |
| `KDKL_VEYRA_KEY` | chave pública padrão do addon | Chave do link Veyra; use a sua quando disponível. |
| `KDKL_VEYRA_CONFIG` | `auto` | Slug de configuração Veyra. |
| `KDKL_VEYRA_PAGINAS` | `1` | Páginas por catálogo indexadas pela busca local (1–10). |
| `KDKL_VEYRA_CACHE_TTL` | `21600` | TTL do índice Veyra em segundos (6 h). |
| `KDKL_CHAVE` | vazio | Exige `X-API-Key`/Bearer nas rotas privadas `/v1/*`. |
| `KDKL_HOST` | `127.0.0.1` | Endereço de escuta. |
| `KDKL_PORTA` | `8787` | Porta HTTP. |
| `KDKL_VERIFICAR` | `1` | Liga a verificação de streams. |
| `KDKL_PARALELO` | `1` | Consultas em paralelo. |
| `KDKL_IDIOMA_CONTEUDO` | `en-US` | Idioma pedido aos provedores. |
| `KDKL_IDIOMA_METADADOS` | `pt-BR` | Idioma do TMDB. |
| `KDKL_SINCRONIZAR` | `0` | Sincroniza ao criar o registro. |
| `KDKL_INCLUIR_EXEMPLOS` | `1` | Inclui vínculos de exemplo na sincronização. |
| `KDKL_CARNAVAL_HOST` | host do pacote | Troca o host do CarnavalFlicks. |
| `KDKL_ZAPP_BASE` | host do pacote | Troca a base do ZappTV. |
| `TMDB_API_KEY` | vazio | Chave v3 do TMDB. |
| `TMDB_BEARER` | vazio | Token v4 do TMDB. |

Os nomes antigos `API_UNIFICADA_*` continuam aceitos para não quebrar instalações existentes; quando os dois estão definidos, `KDKL_*` tem prioridade.

Com TMDB configurado, a ficha ganha sinopse, pôster, elenco, gêneros e temporadas oficiais. Sem TMDB, a API continua funcionando apenas com os provedores.

As preferências salvas em `dados/preferencias.json` têm prioridade sobre `KDKL_QUALIDADE`, `KDKL_AUDIO` e `KDKL_EXIGIR_AUDIO`. Use `preferencias --redefinir` para voltar aos padrões atuais da configuração.

## 11. Dados, grafo e backup

| Arquivo | Conteúdo |
| --- | --- |
| `dados/vinculos.json` | Grafo canônico; schema `kdkl/vinculos/v1`. |
| `dados/historico.json` | Histórico unificado; criado na primeira gravação. |
| `dados/preferencias.json` | Qualidade, áudio, `exigir_audio` e pesos. |
| `dados/favoritos.json` | Lista compartilhada por `tmdb:{tipo}:{id}`. |
| `dados/zapptv_state.json` | Token guest, device ids e base do ZappTV. |
| `dados/cache/tmdb/*.json` | Cache de respostas do TMDB (TTL de 24 h). |
| `dados/cache/fenixflix_catalogo.json` | Catálogo FenixFlix em cache (TTL padrão de 6 h). |
| `dados/cache/veyra_catalogo_*.json` | Amostras dos catálogos Veyra usadas pela busca (TTL padrão de 6 h). |

O grafo inicial vem com **11 vínculos documentados** (9 de séries do CarnavalFlicks e 2 de filmes do PipocaTube). Eles são exemplos reais extraídos dos pacotes, não o catálogo completo. `sincronizar` importa também os mapas dos provedores e pode acrescentar entradas.

Para não perder o trabalho:

```powershell
python -m kdkl_api exportar --saida backup.json
python -m kdkl_api importar backup.json
```

O `POST /v1/vinculos` grava atomicamente em `dados/vinculos.json`; não edite o arquivo com o servidor no meio de uma escrita. O backup inclui grafo, histórico, preferências e favoritos; o comando `importar` restaura apenas o grafo.

## 12. Testes

A suíte é offline: usa provedores falsos e um servidor em porta efêmera. Nenhuma chamada real é feita.

```powershell
python -m unittest discover -s kdkl_api/testes -t . -v
```

Cobertura atual: **139 testes Python** offline de busca, fusão de metadados, temporadas, reprodução/failover, expiração e validação de URLs, API pública v2, FastCine/Veyra com HTTP simulado, URLs TMDB/IMDb, áudio, qualidade, preferências, favoritos, tokens HMAC, rate limit, saúde, player embed e segurança HTTP.

### Testes do SDK Node.js

São **7 testes** offline com `node:test`, sem dependências externas:

```powershell
cd nodejs
npm test
```

Eles cobrem query/booleanos, autenticação, reprodução e servidores, POST/DELETE, erros HTTP e `request_id` do contrato v2, timeout e validação local.

## 13. Limitações e segurança

- Os serviços de terceiros podem mudar endpoints, assinaturas ou bloqueios geográficos sem aviso. O código reflete o comportamento documentado nos pacotes originais.
- Conteúdo VIP, aluguel, login ou região restrita pode falhar mesmo com o vínculo correto; a API reporta o erro do provedor em vez de inventar uma URL.
- O scraping do PipocaTube depende do HTML atual; mudanças de layout quebram a extração.
- O token guest do ZappTV expira. O adaptador tenta renovar em `401/403`; se o estado estiver corrompido, remova `dados/zapptv_state.json` e tente de novo.
- O FenixFlix é um addon Stremio sem busca textual e sem endpoint de progresso. A busca cobre o catálogo em cache; a reprodução e a ficha funcionam por TMDB ID direto. O catálogo é rotativo e pode devolver `streams: []`; os outros provedores são tentados por vínculos ou busca de título, mas cada catálogo pode falhar/estar indisponível.
- O catálogo FenixFlix é limitado e as chamadas são espaçadas (2 s por padrão) para não sobrecarregar o serviço. Não faça varreduras em massa.
- FastCine gera tokens temporários por chamada e a busca só funciona pelo catálogo próprio; Veyra não implementa busca textual e a descoberta cobre uma amostra configurável. URLs assinadas podem expirar e algumas faixas Veyra são `notWebReady`; o playback filtra as que não são apropriadas para navegador.
- O grafo só conhece o que foi importado ou vinculado. Não existe enumeração completa do catálogo de cada serviço.
- A API não faz bypass de DRM, não decifra conteúdo protegido além do envelope do próprio protocolo e não armazena credenciais de usuário.
- **Proteja a API privada `/v1` com `KDKL_CHAVE` em produção.** O proxy do Render fornece TLS; a fachada pública `/api/v1` tem somente operações de leitura, rate limit por instância e playback com sessão HMAC temporária. O CORS `*` facilita o consumo público; restrinja `KDKL_EMBED_ALLOWED_ORIGINS` quando a incorporação tiver domínios conhecidos.
- `KDKL_SONDA_PRIVADA=1` desliga a proteção contra SSRF e permite que `/v1/sonda` e a verificação de streams acessem `localhost` e faixas privadas. Use apenas em ambiente controlado.
- Use apenas conteúdo ao qual você tem acesso legal.

## 14. Solução de problemas

| Sintoma | Causa provável | Ação |
| --- | --- | --- |
| `ModuleNotFoundError: requests` / `cryptography` / `google.protobuf` | Dependência opcional ausente. | `python -m pip install -r requirements.txt` |
| `ProvedorIndisponivel` | Host fora do ar, DNS, timeout ou bloqueio. | `python -m kdkl_api saude`; aumente `--timeout`; teste outro provedor. |
| `404` em `/v1/titulo/tmdb/...` | TMDB sem vínculo no grafo. | `sincronizar`, `sugerir` e `vincular`; nos provedores com resolução direta, tente `/v1/titulo/{provedor}/tmdb:{id}`. |
| Entrada em `/v1/conflitos` | O mesmo título aponta para TMDBs diferentes. | Veja `/v1/conflitos`, confirme o ID correto e re-vincule. |
| ZappTV `401` persistente | Token guest vencido ou estado inválido. | Remova `dados/zapptv_state.json` e repita; o adapter faz guest login. |
| TMDB `401` | Chave/token inválido. | Confira `TMDB_API_KEY` ou `TMDB_BEARER`. |
| `nenhum provedor liberou uma faixa` | Todos falharam, o título é VIP/regional ou o FenixFlix está sem fonte naquele momento. | Veja `avisos`/`erros`; teste `--sem-verificar`; tente outro título ou repita depois. |
| `nenhum áudio aceitável` | `exigir_audio` está ligado e as faixas não têm o tipo pedido. | Ajuste `/v1/preferencias`, use `audio=...` ou desligue `exigir_audio`. |
| FenixFlix lento ou `429`/`403` | Intervalo mínimo entre chamadas ou bloqueio temporário. | Aumente `KDKL_FENIX_DELAY`; evite chamadas paralelas e repetições em massa. |
| PowerShell bloqueia `iniciar_api.ps1` | Política de execução. | `Set-ExecutionPolicy -Scope Process Bypass` na sessão. |
| Porta ocupada | Outra instância em `8787`. | `--porta 8788` ou encerre o processo. |

## 15. Organização do projeto

A estrutura completa, com a separação entre API pública/privada, tokens do iframe, player e deploy, está em [`arquitetura.md`](arquitetura.md). Os principais diretórios são:

```text
kdkl_api/
├── api/          # fachada pública, IDs TMDB/IMDb, tokens e rate limit
├── fusao/        # domínio da API privada: busca, título, reprodução e saúde
├── player/       # player próprio e assets de primeira parte
├── provedores/   # adaptadores privados
├── tmdb/         # cliente TMDB e grafo de identidade
└── testes/       # testes offline de domínio e rotas
fornecedores/     # clientes/maps necessários dos serviços integrados
nodejs/           # SDK compatível com as rotas privadas
render.yaml       # deploy com health check e disco persistente
Procfile          # comando web alternativo
```

A fachada pública e os detalhes do iframe estão em [`api-publica.md`](api-publica.md); instruções de hospedagem e uptime estão em [`deploy-render.md`](deploy-render.md).
