# Suporte a TMDB IDs

Esta pasta é independente do restante do dossiê: nada aqui altera o app nem
consome as rotas de vídeo. O objetivo é dar uma identidade estável aos títulos do
catálogo (`movieId`, um inteiro de 18–19 dígitos) ligando-os a `tmdbId`,
`imdbId`, temporadas e episódios.

## Por que uma pasta separada

O app **não expõe `tmdbId` em nenhuma rota** (nem no detalhe, nem na busca).
Qualquer integração precisa de um índice próprio. Em vez de espalhar campos
novos pelos artefatos existentes, tudo vive aqui:

```
tmdb/
├─ config.py              credenciais/caminhos/limites (env vars)
├─ normalize.py           normalização de título e ano
├─ store.py               índice JSON com regras de unicidade
├─ client.py              cliente TMDB v3 (cache, retry, rate limit)
├─ mapper.py              casamento app <-> TMDB (pesos e limiares)
├─ appsearch.py           busca no catálogo do app (caminho reverso)
├─ cli.py                 comandos de linha de comando
├─ data/tmdb_index.json   índice (semente com 9 títulos verificados)
├─ schema/                JSON Schema do índice
├─ tmdb_endpoints.json    rotas da TMDB usadas e parâmetros
├─ tests/                 testes offline (65) + fixtures
└─ README.md              este documento
```

`tools/api_client.py` ganhou o parâmetro `--tmdb`, que resolve `tmdbId` para
`movieId` antes de chamar a API do app.

## Modelo do índice

`data/tmdb_index.json` segue `carnavalflicks.tmdb.index/v1`:

```json
{
  "schema": "carnavalflicks.tmdb.index/v1",
  "updatedAt": "2026-11-25T00:00:00Z",
  "generator": "carnavalflicks-tmdb/1.0.0",
  "metadata": {"notes": "..."},
  "links": [
    {
      "movieId": "10262227602414184",
      "tmdbId": 291507,
      "kind": "tv",
      "season": null,
      "episode": null,
      "imdbId": null,
      "title": "The Body",
      "originalTitle": null,
      "year": 2026,
      "confidence": 0.98,
      "status": "confirmed",
      "source": "seed:tmdb-web",
      "notes": "título, sinopse e elenco conferem com samples/04-movie-detail.json",
      "updatedAt": "2026-11-25T00:00:00Z"
    }
  ]
}
```

| campo | regra |
|---|---|
| `movieId` | só dígitos (1–25); é o `id` do app |
| `tmdbId` | inteiro positivo; filme ou série |
| `kind` | `movie`, `tv`, `tv_season` ou `tv_episode` |
| `season`/`episode` | só para `tv_season`/`tv_episode`; `tv_episode` exige os dois |
| `imdbId` | opcional, `tt` + 5–9 dígitos |
| `year` | 1800–2200; na prática o ano de `publishTime` |
| `confidence` | 0..1; quão forte é o casamento |
| `status` | `confirmed`, `probable`, `pending`, `rejected` |
| `source` | `manual`, `seed:tmdb-web`, `tmdb:match`, `tmdb:reverse`… |

Regras de unicidade aplicadas por `store.TmdbIndex.add`:

* um `movieId` tem no máximo **um** vínculo por `kind`;
* uma entidade TMDB (`movie:603`, `tv:1396`, `tv:1396:s1`, `tv:1396:s1e1`)
  aponta para no máximo **um** `movieId`.

`rejected` permanece no arquivo (histórico), mas nunca é devolvido por
`resolved()` nem por `best_for_movie()`.

### Semente

Os 9 vínculos iniciais saíram de títulos reais de `samples/02-search-rank.json`;
os IDs foram conferidos nas páginas públicas da TMDB em 2026-11-25. O
`publishTime` do app bate com o ano de estreia em todos (inclusive
`The Body`, 2026). Dois títulos da amostra ficaram de fora por não terem
correspondência segura: `Love in Disguise` (10214261467440186) e `Black Clover`
(10174398787490382) — para eles, use `link` manual depois de conferir.

Para auditar:

```bash
python tmdb/cli.py stats
python tmdb/cli.py lookup 291507 --kind tv
python tmdb/cli.py verify
```

## CLI

```bash
# o que já está no índice
python tmdb/cli.py lookup 1622 --kind tv

# vínculo manual (com metadados do detalhe do app)
python tmdb/cli.py link 10262227602414184 291507 --kind tv \
  --detail samples/04-movie-detail.json

# casar um detalhe com a TMDB (precisa de credencial; veja abaixo)
python tmdb/cli.py match samples/04-movie-detail.json --dry-run

# caminho reverso: tmdbId -> movieId, consultando a API do app se preciso
python tmdb/cli.py resolve 1622 --search

# exportar para planilha
python tmdb/cli.py export --out tmdb_links.csv
```

Opções comuns (valem em qualquer subcomando): `--index CAMINHO`,
`--language pt-BR`, `--offline`, `--json`.

| comando | o que faz |
|---|---|
| `search TÍTULO` | busca na TMDB e mostra candidatos pontuados |
| `lookup TMDB_ID` | lê o índice (não usa rede) |
| `link MOVIE_ID TMDB_ID` | grava/atualiza um vínculo manual |
| `unlink MOVIE_ID` | remove vínculos (`--all`, `--kind`, `--tmdb-id`) |
| `match DETALHE` | casa um JSON de detalhe (ou `--movie-id`) com a TMDB |
| `resolve TMDB_ID` | vínculo do índice; `--search` cai na API do app |
| `stats` | contagens por status/tipo |
| `verify` | valida schema, duplicatas e campos |
| `export --out ARQ` | CSV/TSV/JSON do índice |

`link` é a única forma de gravar sem credencial da TMDB. `match`/`search`/
`resolve --search` exigem `TMDB_API_KEY` ou `TMDB_ACCESS_TOKEN`.

## Credenciais e configuração

| variável | padrão | uso |
|---|---|---|
| `TMDB_API_KEY` | — | chave v3 (query `api_key`) |
| `TMDB_ACCESS_TOKEN` | — | token v4 (header `Authorization: Bearer`) |
| `TMDB_LANGUAGE` | `en-US` | idioma das respostas |
| `TMDB_INDEX` | `tmdb/data/tmdb_index.json` | índice alternativo |
| `TMDB_CACHE_DIR` | `tmdb/.cache` | cache em disco |
| `TMDB_CACHE_TTL` | 604800 (7 dias) | validade de buscas |
| `TMDB_DETAILS_TTL` | 2592000 (30 dias) | validade de detalhes |
| `TMDB_TIMEOUT` | 20 | timeout HTTP (s) |
| `TMDB_RATE_LIMIT` | 3 | requisições/s |
| `TMDB_RETRIES` | 3 | tentativas em 429/5xx |
| `TMDB_OFFLINE` | 0 | proíbe rede |

Nenhuma credencial é embutida no pacote. Sem chave, `lookup`, `link`, `stats`,
`verify` e `export` continuam funcionando.

## Casamento automático

`mapper.score_candidate` combina quatro sinais (pesos somam 1,0):

| sinal | peso | observação |
|---|---|---|
| título | 0,62 | maior similaridade entre título/título original; igualdade normalizada = 1,0 |
| ano | 0,16 | exato = 1,0; ±1 ano = 0,5; resto = 0 |
| gênero | 0,12 | interseção app (`tags`) × TMDB (`genres`) |
| país | 0,10 | interseção por nome ou código ISO |

Regras:

* título igual + ano igual → piso de 0,92 (evita perder por gênero/país);
* título < 0,55 → teto de 0,45 (não deixa um “quase homônimo” passar);
* sinal ausente de um dos lados é **removido** e os pesos são renormalizados;
* `confirmed` ≥ 0,90 **e** ≥ limiar; `probable` ≥ limiar; senão `pending`;
* dois candidatos a menos de 0,05 → `ambiguous`, rebaixado para `probable`.

Constantes em `mapper.py`: `DEFAULT_THRESHOLD = 0.72`,
`CONFIRM_THRESHOLD = 0.90`, `AMBIGUITY_MARGIN = 0.05`. A CLI aceita
`--threshold` para apertar/afrouxar sem editar código.

## Caminho reverso (TMDB -> app)

`appsearch.resolve_tmdb` faz:

1. procura no índice e devolve na hora, se existir;
2. consulta `GET /tv/{id}` ou `/movie/{id}` na TMDB;
3. busca o título (e o original) em
   `film-api/v2.1.2/movie/searchByKeywordAndHighLight`;
4. busca o detalhe completo dos melhores por
   `film-api/v2.1.2/movie` e repontua com ano/gênero/país;
5. devolve `matches` + `MatchResult` (pronto para `apply`).

Verificado ao vivo nesta análise: a busca do app devolve só `id`, `title` e
`highLightTitle`; o detalhe é quem traz `movieType`, `publishTime`, `tags` e
`countries`. Por isso a revalidação do detalhe é obrigatória.

## Usando no cliente da API

```bash
# detalhe por TMDB id (o movieId sai do índice)
python tools/api_client.py get film-api/v2.1.2/movie --tmdb 291507 mode=0

# em POST, o movieId do body é substituído
python tools/api_client.py post film-api/v2.0.7/movie/getVideo2 @body.json --tmdb 291507
```

A resolução imprime no `stderr` o vínculo usado e interrompe com instruções se
não houver vínculo (nada é “adivinhado” em tempo real). Para forçar a criação:

```bash
python tmdb/cli.py link 10262227602414184 291507 --kind tv
```

## Uso como biblioteca

```python
from tmdb import Config, TmdbClient, TmdbIndex, TmdbMatcher, app_meta_from_detail

index = TmdbIndex.load()
link = index.resolved(291507, "tv")          # offline
print(link["movieId"])                       # 10262227602414184

client = TmdbClient(Config.from_env())
matcher = TmdbMatcher(client, index)
meta = app_meta_from_detail(detail_json)
result = matcher.match(meta)
if result.status == "confirmed":
    matcher.apply(result)
```

`TmdbMatcher` aceita `threshold` no construtor ou em `match(...)`; `apply`
grava e salva o índice (nfalha se `pending`, salvo `allow_pending=True`).

## Testes

```bash
python -m unittest discover -s tmdb/tests -t . -v
```

65 testes, todos offline: normalização, índice (round-trip, conflitos,
validação), casamento (pesos, ambiguidade, limiares), cliente TMDB com
transporte falso (cache, 401/404/429, token v4) e CLI (link/lookup/verify/
export). Nenhum teste toca a rede ou credenciais.

## Limitações e cuidados

* O app não tem campo de TMDB; a qualidade depende do índice e do casamento.
* Títulos localizados (`Cidade de Deus: A Luta Não Para`, `Terra da Máfia`)
  podem exigir `--title`/revisão manual; a semente já cobre os casos testados.
* Correspondência no nível de episódio só é gravada manualmente
  (`link ... --season 1 --episode 2`); não há mapeamento automático de
  episódios porque a TMDB e o app ordenam temporadas/episódios de forma
  diferente em alguns casos.
* Anime (`movieType` 5) é tratado como `tv`; a TMDB separa filmes e séries,
  então confira o `kind` antes de gravar.
* O índice é um arquivo local: versionar mudanças e rodar `verify` depois de
  editar à mão.
* O cache fica em `tmdb/.cache` e não deve ir para o ZIP de entrega.

## Rotas da TMDB usadas

Estão detalhadas em `tmdb_endpoints.json`: `/search/movie`, `/search/tv`,
`/movie/{id}`, `/tv/{id}`, `/external_ids`, `/find/{id}` e as rotas de
temporada/episódio. A autenticação é a padrão v3/v4; o cliente usa 3 req/s e
cache em disco para não estourar o limite.
