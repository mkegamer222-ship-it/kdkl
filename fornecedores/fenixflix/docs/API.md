# API FenixFlix — catálogo e reprodução (engenharia reversa)

> Host: `https://fenixflix.fenixhub.online` · addon Stremio `com.fenixflix` v1.3.1 · backend FastAPI atrás de Cloudflare.
> Todas as conclusões foram obtidas por observação de tráfego (sem bypass de autenticação).
> Documento gerado em 2026-11-30 a partir de capturas vivas em `data/` e `reports/`.

## 1. Visão geral

O addon expõe o protocolo padrão do Stremio e mais três coisas próprias:

| Camada | Rota | Função |
|---|---|---|
| Landing/configurador | `/`, `/configure`, `/{config}/configure` | monta a URL personalizada |
| Manifesto | `/manifest.json` e `/{config}/manifest.json` | declara catálogos, tipos e prefixos de id |
| Catálogo | `/catalog/{type}/{id}.json` | lista de metadados (TMDB/IMDB) |
| Meta | `/meta/{type}/{id}.json` | ficha + episódios (formato Cinemeta) |
| Streams | `/stream/{type}/{id}.json` | fontes disponíveis (até 3 provedores por qualidade) |
| Resolvedor | `/r/{token}`, `/movie/v1.{token}`, `/series/v1.{token}` | 302 para a URL real de mídia |
| Relay | `/p/{token}`, `/p/{token}/manifest.m3u8`, `/p/{token}/seg.ts`, `/p/{token}/video.mp4` | proxy com Referer/Origin/UA para fontes que exigem |
| Telemetria | `/health`, `/banned`, `/admin/*` | saúde, lista de banidos, painel (exige chave) |

Fluxo completo de uma reprodução:

```
Stremio → /stream/{type}/{id}.json
        → escolhe um stream.url = /r/hf_<token>
        → GET /r/hf_<token>            (302, CORS *)
        → CDN máscara (dbonline.tech-cdn.top | grindplay.xyz | novomundo.live)
        → painel zjo.lat (302)
        → worker Cloudflare assinado /t/<exp>.<hmac>/u/<user>/e1.<token>
        → 206 video/mp4 + Content-Range + Content-Disposition
```

Existe um segundo padrão, sem assinatura, usado por parte das séries:

```
/r/hf_<token> → 302 → http://cdn.vdcdpstop.lat/series/play/<uuid>/<a>/<b>.mp4 → 206 video/mp4
```

O `verify.js` aceita os dois: se a URL final casa com o padrão do worker ele valida HMAC e expiração; caso contrário valida a entrega direta.

## 2. Gramática da URL de configuração

O configurador (JS em `/configure`) monta sempre nesta ordem, unindo as partes com `%7C` (pipe):

```
/{qualities=...|audio=...|catalogs=...|qualidade_certa=1|show_size=1|fallback=N}/manifest.json
```

| Parâmetro | Valores | Padrão | Efeito |
|---|---|---|---|
| `qualities` | `4k`, `1080p`, `720p`, `sd`, `cam` | `4k,1080p,720p,sd` | filtro **estrito** de qualidade; qualidade fora da lista não aparece |
| `audio` | `dublado`, `legendado` | os dois | filtro estrito; `audio=legendado` em título só dublado devolve `[]` |
| `catalogs` | `populares_movie`, `populares_series`, `recentes_movie`, `recentes_series`, `episodios_novos` ou `none` | todos | define `manifest.catalogs` |
| `qualidade_certa` | `1` | ausente | ativa modo preciso (não observável em diferença de payload) |
| `show_size` | `1` | ausente | tenta anexar tamanho; nas capturas reduziu fontes a 0 (custo de HEAD extra) |
| `fallback` | `0`, `1` | `1` | mantém fontes alternativas quando a principal falha |

Observações de campo:

- Pipe cru (`|`) também é aceito, além de `%7C`.
- Parâmetros desconhecidos são ignorados (`/xxx=1/manifest.json` → 200 com catálogos default).
- `catalogs=none` produz `"catalogs": []`.
- A ordem dos catálogos no manifest segue a ordem pedida em `catalogs=`.

## 3. Manifest

`GET /{config}/manifest.json` → 200 `application/json`:

```json
{
  "id": "com.fenixflix",
  "version": "1.3.1",
  "name": "FenixFlix",
  "description": "Addon de filmes, séries, novelas, doramas e animes dublados e legendados em português (PT-BR), com conteúdos em qualidade HD e 4K",
  "logo": "https://files.catbox.moe/mtoh35.png",
  "background": "https://dl.strem.io/addon-background.jpg",
  "types": ["movie", "series", "anime"],
  "resources": ["stream", "catalog", { "name": "meta", "types": ["movie","series","anime"], "idPrefixes": ["tmdb","dramabox","zeusanime2:","zeusanimev2:"] }],
  "idPrefixes": ["tt","tmdb","dramabox","kitsu","mal","anilist","anidb","zeusanime2:","zeusanimev2:"],
  "catalogs": [
    { "type": "movie",  "id": "populares_fenix",   "name": "Filmes Populares",  "extra": [{ "name": "skip", "isRequired": false }] },
    { "type": "series", "id": "populares_fenix",   "name": "Séries Populares",  "extra": [{ "name": "skip", "isRequired": false }] },
    { "type": "movie",  "id": "recentes_servidor", "name": "Filmes Recentes",   "extra": [{ "name": "skip", "isRequired": false }] },
    { "type": "series", "id": "recentes_servidor", "name": "Séries Recentes",   "extra": [{ "name": "skip", "isRequired": false }] },
    { "type": "series", "id": "episodios_novos",   "name": "Novos Episódios",   "extra": [{ "name": "skip", "isRequired": false }] }
  ],
  "behaviorHints": { "configurable": true, "configurationRequired": false }
}
```

- Sem config: 4 catálogos fixos (sem `episodios_novos`).
- Com config: exatamente os catálogos pedidos.
- `extra` só anuncia `skip`; `genre` e `search` funcionam mas **não** são anunciados.

## 4. Catálogo

`GET /catalog/{type}/{id}.json` → `{ "metas": [ { id, type, name, poster } ] }`.

| `catalogs=` | rota real | tipo | itens observados |
|---|---|---|---|
| `populares_movie` | `/catalog/movie/populares_fenix.json` | movie | 28–37 |
| `recentes_movie` | `/catalog/movie/recentes_servidor.json` | movie | 28–37 |
| `populares_series` | `/catalog/series/populares_fenix.json` | series | 28–40 |
| `recentes_series` | `/catalog/series/recentes_servidor.json` | series | 28–37 |
| `episodios_novos` | `/catalog/series/episodios_novos.json` | series | 0–15 (rotativo) |

Extras aceitos (formato Stremio):

```
/catalog/{type}/{id}.json?skip=28
/catalog/{type}/{id}/skip=28.json
/catalog/movie/populares_fenix/genre=Ação.json
/catalog/movie/populares_fenix/search=matrix.json   # responde 200 com metas: [] (não implementado)
```

- `skip`: o addon **não pagina de verdade** — qualquer `skip>0` devolve `{"metas":[]}` (página única).
- `genre=...`: filtra/ordena no backend e muda o conjunto; nomes com acento funcionam.
- `search=...`: aceito e ignorado (lista vazia).

### 4.1 Cache por tipo (importante)

O cache do backend é indexado pelo **tipo**, não pelo id do catálogo. Efeito prático observado:

```
GET /catalog/movie/populares_fenix.json    → 37 itens (lista X)
GET /catalog/movie/recentes_servidor.json  → 37 itens (lista X de novo!)
GET /catalog/movie/recentes_servidor.json?x=1 → 28 itens (lista real)
```

Ou seja: o segundo catálogo do mesmo tipo herda a resposta do primeiro até o cache expirar. Qualquer verificador precisa usar cache-buster (`?_=<rand>`) ao comparar catálogos — o cliente `fenixflix.js` já faz isso com `bust: true`.

### 4.2 Catálogo `episodios_novos` e o id `zeusanime2:`

Cada item é **um episódio** de anime recém-adicionado. O id é `zeusanime2:` + base64url de um JSON comprimido com **deflate raw** (sem header zlib):

```json
{
  "v": 1,
  "t": "Oshi no Ko 3rd Season",
  "p": "...", "n": "...", "d": 1, "s": 3, "e": 11,
  "r": {
    "homura": {
      "candidates": [{ "id": "129891", "providerEpisodeId": "1406592", "audio": "dub", "sourceEpisode": 11, "numbering": "anime" }],
      "source": "catalog"
    }
  }
}
```

Decodificação em duas linhas:

```js
const buf = Buffer.from(id.slice(11).replace(/-/g,'+').replace(/_/g,'/'), 'base64');
JSON.parse(zlib.inflateRawSync(buf).toString('utf8'));
```

Validar esse id é uma boa prova de integridade do catálogo: se decodificar e tiver `v`, `t`, `s`, `e`, o item é genuíno.

## 5. Meta

`GET /meta/{type}/{id}.json` → `{ "meta": { ... } }` no formato Cinemeta:

- `id`, `type`, `name`, `poster`, `background`, `description`, `releaseInfo`, `imdbRating`, `genres`, `cast`…
- `videos[]` para séries, com `id` = `<id>:<temporada>:<episódio>` (ex.: `tt7631058:1:2`, `tmdb:171802:1:1`).
- Aceita ids `tt...`, `tmdb:...`, `dramabox:...`, `zeusanime2:...` conforme `idPrefixes`.
- Temporada especial vem como `season: 0`.

O `videos[].id` é exatamente o que deve ser passado em `/stream/series/<videoId>.json`.

## 6. Streams

`GET /{config}/stream/{type}/{id}.json` →

```json
{
  "streams": [
    {
      "name": "FenixFlix 4K",
      "title": "🐦‍🔥 Interestelar\n🇧🇷 Dublado\n⚡ Zeus",
      "url": "https://fenixflix.fenixhub.online/r/hf_<token>",
      "behaviorHints": { "notWebReady": false, "bingeGroup": "fenixflix-zeus", "filename": "2160p" },
      "_from_hf": true
    }
  ],
  "cacheMaxAge": 60
}
```

### 6.1 Anatomia do título (marcadores)

Filme — 3 linhas; episódio — 4 linhas:

```
🐦‍🔥 <Nome>
⏸️ T03 EP11          ← só em séries
🇧🇷 Dublado           ← áudio
⚡ Zeus               ← provedor
```

| Áudio | Marcador |
|---|---|
| Dublado PT-BR | `🇧🇷 Dublado` |
| Legendado inglês | `🇺🇸 Legendado` |
| Legendado japonês | `🇯🇵 Legendado` |
| Legendado coreano | `🇰🇷 Legendado` |
| Conteúdo nacional | `🇧🇷 Nacional` |

| Provedor | Marcador | `bingeGroup` |
|---|---|---|
| Badger | `🦡 Badger` | `fenixflix-badger` |
| Hypex | `🌪️ Hypex` | `fenixflix-hypex` |
| Figgs | `💥 Figgs` | `fenixflix-figgs` |
| Crown | `👑 Crown` | `fenixflix-crown` |
| Zeus | `⚡ Zeus` | `fenixflix-zeus` |
| Farah | `✨ Farah` | `fenixflix-farah` |
| Black | `📡 Black` | `fenixflix-black` |
| Hollymovies | `⭐️ Hollymovies` | — |

`name` = `FenixFlix 4K | 1080p | 720p | 480p | CAM`; `behaviorHints.filename` = `2160p | 1080p | 720p | 480p | CAM`. Para séries o `name` também carrega a qualidade e o título traz `Txx EPyy`.

### 6.2 Regras de filtragem observadas

| Config | Resultado |
|---|---|
| `qualities=cam` em título só 4K/1080p | `[]` |
| `qualities=720p` em título sem 720p | `[]` |
| `audio=legendado` em título só dublado | `[]` |
| `audio=dublado,legendado` | união |
| sem filtro | até ~8 streams (qualidades × provedores) |
| série com id de episódio inexistente | `{"streams":[]}` |
| série com id de filme (`tt...` sem `:s:e`) | `{"streams":[]}` |

`cacheMaxAge` observado: `60`, `300` e `3600` (o valor muda conforme o acerto de cache do backend).

**Deduplicação:** provedores diferentes costumam entregar o **mesmo arquivo**. Em 01:12 UTC, `⚡ Zeus` e `🦡 Badger` retornaram `Content-Range` com total idêntico (6.609.592.791) por máscaras diferentes (`grindplay.xyz` e `dbonline.tech-cdn.top`). Para medir variedade real, compare o `totalBytes`/hash do primeiro bloco, não o nome do provedor.

## 7. Resolvedor `/r/{token}`

| Rota | Métodos | Comportamento |
|---|---|---|
| `/r/{token}` | GET/HEAD/OPTIONS | 302 para a mídia, `Access-Control-Allow-Origin: *` |
| `/movie/v1.{token}` | GET/HEAD/OPTIONS | alias (aceita token de filme ou série) |
| `/series/v1.{token}` | GET/HEAD/OPTIONS | alias |
| `/r/{token}/video.mp4` | GET/HEAD/OPTIONS | rota-armadilha: responde 302 para `cloudflare-terms-of-service-abuse.com/stream.mp4` |

Propriedades do token:

- prefixo `hf_`, 102–125 caracteres base64url (~76–94 bytes) — cifrado/opaco, não é JSON assinado.
- emitido por stream e estável (repetir a mesma URL devolve o mesmo 302).
- TTL ≥ 36 min confirmado (token emitido 00:31 ainda resolvia às 01:07); a URL final do worker expira em **3 h exatas** (`exp = agora + 10800`).
- token inválido/adulterado → `404 {"detail":"Link expirado ou token inválido"}`.

```bash
curl -sS -D - -o /dev/null --max-redirs 0 https://fenixflix.fenixhub.online/r/hf_<token>
# HTTP/2 302 · location: http://dbonline.tech-cdn.top/movie/<slug>/<hash>/<id>.mp4
```

## 8. Relay `/p/{token}`

Feito para fontes que exigem `Referer`, `Origin` e `User-Agent` específicos, e para HLS:

| Rota | Função |
|---|---|
| `/p/{token}` | repassa o arquivo com os headers injetados |
| `/p/{token}/video.mp4` | variante de vídeo |
| `/p/{token}/manifest.m3u8` | baixa e reescreve o manifesto HLS |
| `/p/{token}/seg.ts` | repassa segmentos TS |

Token do relay é HMAC próprio (não é um `hf_`): token inválido → `404 {"detail":"Link relay expirado ou inválido"}`. Com token `hf_` as rotas com sufixo caem no redirecionamento-armadilha para a página de abuso da Cloudflare.

## 9. Cadeia de reprodução (detalhada)

### 9.1 Padrão A — com worker assinado (filmes e parte das séries)

```
1) /r/hf_<tok>                                  302 → CDN máscara
2) http://dbonline.tech-cdn.top/movie/<slug>/<hash>/<id>.mp4
   ou http://novomundo.live/movie/<user>/<senha>/<id>.mp4
   ou http://grindplay.xyz/movie/<a>/<b>/<id>.mp4
                                                302 → painel
3) http://zjo.lat/movie/<usuario>/<rotulo>/<id>.mp4
                                                302 → worker
4) http://twilight-pine-8408.76d824cazwa1.workers.dev
     /t/<exp>.<hmac_sha256_hex64>/u/<usuario>/e1.<token>
                                                206 video/mp4
```

Headers da resposta final:

```
HTTP/1.1 206 Partial Content
content-type: video/mp4
content-range: bytes 0-1023/6609592791
content-disposition: inline; filename="Interestelar 4K.mp4"
access-control-allow-origin: *
access-control-allow-headers: Range
access-control-allow-methods: GET, HEAD, OPTIONS
```

Regras do worker (testadas):

| Teste | Resultado |
|---|---|
| HMAC alterado | `403 {"error":"Assinatura inválida"}` |
| `e1.<token>` alterado | `403 Assinatura inválida` (o token faz parte do caminho assinado) |
| `u/<usuario>` trocado ou removido | **200/206 normal** — usuário é cosmético |
| reutilizar a URL | 206 estável (não é one-shot) |
| `OPTIONS` | 200 + CORS |
| expiração | `exp` = emissão + 3 h |

### 9.2 Padrão B — entrega direta

```
1) /r/hf_<tok>  302 → http://cdn.vdcdpstop.lat/series/play/<uuid>/<a>/<b>.mp4
2) 206 video/mp4 · content-range: bytes 0-1023/850863880   (sem assinatura)
```

Sem `Content-Disposition` em alguns casos. O verificador trata como válido se status 206 + `video/*` + bytes > 0.

### 9.3 Tamanhos reais observados (prova de que não é placeholder)

| Título | Qualidade | Total (bytes) |
|---|---|---|
| Interestelar | 2160p | 6.609.592.791 |
| Interestelar | 1080p | 3.419.863.800 |
| O Senhor dos Anéis S01E02 | 1080p | 850.863.880 |

## 10. Sinais de bloqueio e antiabuso

| Sinal | Onde | Significado |
|---|---|---|
| `403 {"error":"Acesso bloqueado temporariamente"}` | manifest/catalog/stream | rate limit por IP (curto, some em segundos/minutos) |
| `403 {"error":"IP bloqueado permanentemente"}` | `/r/` | ban do resolvedor (na prática, temporário — voltou após ~10 min) |
| `302 → .../bloqueado.mp4` | CDN | placeholder de conteúdo bloqueado/indisponível |
| `302 → cloudflare-terms-of-service-abuse.com/stream.mp4` | `/r/{tok}/video.mp4`, `/p/{tok}/video.mp4` | rota-armadilha / bloqueio do CDN |
| `404 {"detail":"Link expirado ou token inválido"}` | `/r/` | token inválido/expirado |
| `404 {"detail":"Link relay expirado ou inválido"}` | `/p/` | token de relay inválido/expirado |
| `{"streams":[]}` com HTTP 200 | stream | **não é erro**: sem fonte no banco ou filtro estrito |

## 11. Antiaabuso / limites

- Há registro de probes (`/admin/probes?limit=`) — cada requisição fica logada.
- Limite empírico: ~10 requisições em poucos segundos começam a devolver 403 temporário.
- Resolver `/r/` tem cota separada e mais rígida; rajadas derrubam com “IP bloqueado permanentemente” (volta depois).
- Atrase requisições (1,5–2,5 s) e trate 403 com backoff; nunca paralelize catálogo/stream.

## 12. IDs suportados

| Prefixo | Exemplo | Uso |
|---|---|---|
| `tt` | `tt0816692` | filmes/séries IMDb (catálogo e meta) |
| `tmdb:` | `tmdb:171802` | filmes/séries TMDB (catálogo e meta) |
| `dramabox` | `dramabox:...` | novelas/doramas |
| `kitsu:`, `mal:`, `anilist:`, `anidb:` | `mal:1` | animes |
| `zeusanime2:` | `zeusanime2:<base64url-deflate>` | episódios de anime (catálogo `episodios_novos`) |
| `zeusanimev2:` | idem, versão 2 | declarado no manifest |

Episódios sempre no formato `<id-do-título>:<temporada>:<episódio>`.

## 13. Endpoints administrativos e de telemetria

O backend é FastAPI e publica `/openapi.json` (60 operações). Resumo (todas exigem chave/admin, exceto `/health`):

| Rota | Método | Observação |
|---|---|---|
| `/health` | GET | público: `{"ok":true}` |
| `/banned`, `/admin/banned` | GET | lista de IPs banidos (página de login sem sessão) |
| `/admin/login`, `/admin/logout` | POST | sessão do painel |
| `/admin/probes?limit=` | GET | últimas requisições registradas |
| `/admin/unban?ip=`, `/admin/unban-all` | GET/POST | remove ban |
| `/admin/cache/clear?key=` | GET/POST | limpa cache |
| `/admin/referer/block`, `/admin/referer/unblock` | POST | bloqueio por Referer |
| `/admin/origin/ignore` | POST | libera Origin |
| `/admin/blacklist/add`, `/admin/blacklist/remove` | POST | blacklist |
| `/admin/analisador/sample` | GET | amostra do analisador |

Sem chave: `401 {"detail":"Acesso negado: Chave de administrador necessária."}`. A chave não foi obtida nem procurada — fora do escopo.

## 14. Receitas de verificação

### 14.1 Catálogo (o que checar e por quê)

| # | Check | Critério |
|---|---|---|
| 1 | `/manifest.json` | 200, `id`, `version`, `types`, `resources` com `catalog`/`meta`/`stream` |
| 2 | catálogos default | 4 itens, sem `episodios_novos` |
| 3 | manifest configurado | `catalogs` == pedido, na ordem pedida |
| 4 | cada catálogo | 200, `metas[].length > 0` (exceto rotativo), `id`/`name`/`poster` presentes |
| 5 | `type` de cada meta | igual ao tipo do catálogo |
| 6 | prefixo de id | pertence a `idPrefixes` |
| 7 | episódios em `zeusanime2:` | decodificam por deflate raw |
| 8 | paginação | `skip=N` devolve vazio (página única) |
| 9 | `meta` do primeiro item | resolve e traz `videos` quando série |
| 10 | cache por tipo | duas listas do mesmo tipo não podem ser idênticas **sem** cache-buster |

### 14.2 Reprodução

| # | Check | Critério |
|---|---|---|
| 1 | `streams` | 200, `streams[]` (vazio = sem fonte, não erro) |
| 2 | objeto do stream | `name`, `title`, `url`, `behaviorHints.bingeGroup`, `filename`, `_from_hf` |
| 3 | título | 3 linhas (filme) / 4 (série), áudio e provedor reconhecíveis |
| 4 | token | `url` contém `/r/hf_` e 100+ caracteres |
| 5 | `/r/` | 302 + `Location` para host de mídia |
| 6 | cadeia | segue até o fim (máx. 5 saltos) |
| 7 | mídia | `206` + `video/*` + `Content-Range: bytes 0-1023/<total>` com total > 0 |
| 8 | bytes | primeiros 1 KB baixados de fato |
| 9 | container | MP4 (`ftyp`) ou MPEG-TS (`0x47`) |
| 10 | assinatura | quando worker: HMAC 64 hex e `exp` no futuro (~3 h) |

Prova mínima por `curl`:

```bash
curl -sS -o /dev/null -D - -r 0-1023 -A libmpv "http://<cdn>/<caminho>.mp4"
# exigir: 206, content-type: video/mp4, content-range: bytes 0-1023/<total>
```

> `HEAD`/`curl -I` no CDN devolve `200` com `Content-Length: 0` — **não serve** como prova. Use GET com `Range`.

## 15. Ferramentas entregues

| Arquivo | Papel |
|---|---|
| `src/fenixflix.py` | **cliente principal** (stdlib, Python 3.9+): manifest, catálogo, meta, streams, resolve, probe |
| `src/verify.py` | **verificador principal**: catálogo + reprodução → `reports/report-<ts>.{json,html}` |
| `src/play.py` | resolve um título, mostra a cadeia e abre/baixa a mídia |
| `src/fenixflix.js` | cliente equivalente em Node (sem dependências) |
| `src/verify.js` | CLI de verificação: gera `reports/report-<ts>.json` e `.html` |
| `data/` | capturas usadas como evidência (`openapi.json`, `streams_scan.json`, `tokens.json`, `samples/`) |
| `reports/` | execuções reais do verificador |

```bash
python src/verify.py --mode=all --ids=tt0816692,tt7631058:1:2
python src/verify.py --mode=catalog
python src/play.py --id tt0816692 --quality 1080p --download 2
```

## 16. Limitações e pontos não conclusivos

- TTL exato do token `/r/` (≥ 36 min) não medido até o fim; o do worker é 3 h.
- `qualidade_certa` e `show_size` não produziram diferença observável no payload (só no custo/latência).
- `search=` é aceito e ignorado.
- **Cobertura de episódios é parcial e rotativa.** Amostra de 5 episódios em 2 séries: 3 tinham fonte (1–4 fontes), 2 voltaram `[]` mesmo após retry, e o mesmo episódio alternou entre 1 fonte e 0 em minutos diferentes. Trate vazio como “sem fonte agora”, não como API quebrada.
- Thresholds exatos de rate limit/ban não foram mapeados (evitou-se bombardear o serviço).
- Hosts de CDN podem rotacionar; o verificador classifica por papel, não por lista fechada.