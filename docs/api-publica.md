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

## Reprodução indisponível

A disponibilidade depende dos catálogos ativos e das fontes de vídeo. Se o playback responder `503`, leia `proxima_acao` na resposta e confira os logs pelo `requisicao_id`. Para descoberta de fontes alternativas, configure `TMDB_API_KEY`/`TMDB_BEARER` ou sincronize os vínculos durante o deploy. O KDKL mantém o failover entre provedores, mas não hospeda nem faz proxy da mídia.

> Use somente fontes e conteúdos que você tem autorização para acessar e incorporar. O player não contorna DRM, login ou restrições de origem.
