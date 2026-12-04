# KDKL Embed API

A forma mais simples de usar o KDKL é passar um ID do TMDB e copiar o `iframe` retornado. Há um endpoint separado para filmes e séries.

## Filme

```http
GET https://SUA-API/api/v1/embed/movie/550
```

Exemplo com `curl`:

```bash
curl "https://SUA-API/api/v1/embed/movie/550"
```

O identificador `550` é o ID TMDB de **Clube da Luta**. A resposta traz a URL do player e o snippet pronto:

```json
{
  "id": "tmdb:movie:550",
  "type": "movie",
  "embed_url": "https://SUA-API/embed/movie/550",
  "iframe": "<iframe src=\"https://SUA-API/embed/movie/550\" ...></iframe>"
}
```

## Série

Passe o ID TMDB da série e, opcionalmente, a temporada e o episódio:

```http
GET https://SUA-API/api/v1/embed/series/66732?season=1&episode=1
```

```bash
curl "https://SUA-API/api/v1/embed/series/66732?season=1&episode=1"
```

`66732` é **Stranger Things**. Sem `season`/`episode`, o player tenta o primeiro episódio disponível; se passar apenas `episode`, a temporada padrão é 1.

## Incorpore o player

Use o campo `iframe` retornado pela API ou monte o elemento com `embed_url`:

```html
<iframe
  src="https://SUA-API/embed/movie/550"
  width="100%"
  height="480"
  loading="lazy"
  allow="autoplay; fullscreen; picture-in-picture; encrypted-media"
  allowfullscreen
  referrerpolicy="strict-origin-when-cross-origin"
  title="KDKL player">
</iframe>
```

Para um episódio, troque o `src` por `https://SUA-API/embed/series/66732?season=1&episode=1`. O player precisa ser carregado em um iframe. A API cria uma sessão curta para o playback; não chame `/api/v1/playback` diretamente nem exponha tokens no seu site.

Rotas curtas do gerador:

| Conteúdo | Endpoint | Parâmetros |
| --- | --- | --- |
| Filme | `/api/v1/embed/movie/{tmdb_id}` | ID TMDB do filme. |
| Série | `/api/v1/embed/series/{tmdb_id}` | ID TMDB da série; `season` e `episode` são opcionais. |

IDs numéricos são TMDB. A rota genérica `/api/v1/embed/{identifier}?type=movie|tv` continua disponível para compatibilidade com IDs canônicos e IMDb; para novas integrações, prefira as duas rotas acima.

## Metadados e imagens TMDB

Defina uma credencial **no servidor** para obter metadados/artwork e localizar fontes alternativas quando o grafo local não tiver vínculo:

```env
TMDB_API_KEY=sua_chave_v3
# ou, em vez dela:
TMDB_BEARER=seu_token_v4
```

Exemplo de consulta à API TMDB com bearer token:

```bash
curl -H "Authorization: Bearer $TMDB_BEARER" \
  "https://api.themoviedb.org/3/movie/550?language=pt-BR"
```

O objeto de **Clube da Luta** inclui caminhos de pôster e banner como estes:

```json
{
  "id": 550,
  "title": "Fight Club",
  "poster_path": "/pB8BM7pdSp6B6Ih7QZ4DrQ3PmJK.jpg",
  "backdrop_path": "/rr7E0NoGKxvbkb89eR1GwfoYjpA.jpg"
}
```

Monte a URL de imagem usando `https://image.tmdb.org/t/p/{tamanho}{caminho}`. Por exemplo:

- Pôster de Clube da Luta: [w500](https://image.tmdb.org/t/p/w500/pB8BM7pdSp6B6Ih7QZ4DrQ3PmJK.jpg)
- Banner de Clube da Luta: [w1280](https://image.tmdb.org/t/p/w1280/rr7E0NoGKxvbkb89eR1GwfoYjpA.jpg)
- Pôster de Stranger Things: [w500](https://image.tmdb.org/t/p/w500/x2LSRK2Cm7MZhjluni1msVJ3wDF.jpg)
- Banner de Stranger Things: [w1280](https://image.tmdb.org/t/p/w1280/56v2KjBlU4XaOv9rVYEQypROD7P.jpg)

```html
<img src="https://image.tmdb.org/t/p/w500/pB8BM7pdSp6B6Ih7QZ4DrQ3PmJK.jpg" alt="Clube da Luta">
<img src="https://image.tmdb.org/t/p/w1280/rr7E0NoGKxvbkb89eR1GwfoYjpA.jpg" alt="Banner de Clube da Luta">
```

Veja o [guia oficial de imagens do TMDB](https://developer.themoviedb.org/docs/image-basics). Este produto usa a API do TMDB, mas não é endossado nem certificado pelo TMDB. A chave fica no backend; imagens podem ser usadas sem enviar a chave ao navegador.

## API JSON v2

Para integrações que precisam de busca, ficha, disponibilidade ou playback diretamente, use o contrato JSON `/v2`. O playground e a especificação ficam nos endpoints `/v2/docs` e `/v2/openapi.json` da instância em execução.

| Endpoint | Uso |
| --- | --- |
| `GET /v2/search?q=matrix` | Busca paginada; `limit`, `cursor`, `type` e `include=availability` são opcionais. |
| `GET /v2/media/{type}/{id}` | Ficha; `include=availability,episodes,playback` inclui seções adicionais. |
| `GET /v2/media/{type}/{id}/playback` | Servidor principal e lista de alternativas. |
| `GET /v2/media/{type}/{id}/availability` | Disponibilidade agregada. |
| `GET /v2/resolve/{type}/{id}` | Ficha, disponibilidade e playback em uma chamada. |
| `GET /v2/health` | Saúde resumida do serviço; não testa streams reais. |

Use `type=movie` ou `type=tv`. Todas as respostas usam o envelope `data`, `error` e `meta`; `meta.request_id` é acompanhado pelo cabeçalho `X-Request-ID`. Consulte `/v2/openapi.json` para o contrato completo.

O playback entrega em `data.servers` as faixas elegíveis ranqueadas (até 20), com `data.best` apontando para a principal. Os nomes são neutros (`Servidor Principal`, `Servidor 1` etc.); `expires_at` é um timestamp Unix em segundos ou `null`. URLs expiradas e faixas marcadas como não prontas para Web não são incluídas. A resposta é uma lista de URLs de terceiros — a API não hospeda, não faz proxy da mídia e não garante que uma URL permaneça acessível depois da resposta.

Se `KDKL_CHAVE` estiver configurada, endpoints de dados da `/v2` exigem `X-API-Key` ou `Authorization: Bearer ...`. `/v2/docs` e `/v2/openapi.json` continuam públicos. Não exponha a chave em código executado no navegador.

> `verified` representa uma sonda HTTP parcial (quando ativada), não um teste de reprodução completo. Para diagnóstico ponta a ponta, use a rota privada `/v1/saude/reproducao` com autenticação.

## Reprodução indisponível

A disponibilidade depende dos catálogos ativos e das fontes de vídeo. Se o playback responder `503`, leia `proxima_acao` na resposta e confira os logs pelo `requisicao_id`. Para descoberta de fontes alternativas, configure `TMDB_API_KEY`/`TMDB_BEARER` ou sincronize os vínculos durante o deploy. O KDKL mantém o failover entre provedores, mas não hospeda nem faz proxy da mídia.

> Use somente fontes e conteúdos que você tem autorização para acessar e incorporar. O player não contorna DRM, login ou restrições de origem.
