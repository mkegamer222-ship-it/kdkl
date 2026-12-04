# KDKL · Embed API

Uma API simples para gerar players iframe de filmes e séries a partir de IDs TMDB. A interface em `/` inclui um playground; `/docs` abre o guia rápido.

> Use apenas fontes e conteúdos que você tem autorização para acessar. O KDKL não hospeda vídeos, não faz proxy de mídia e não contorna DRM ou autenticação.

## Comece rápido

Requisitos: Python 3.11+.

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m kdkl_api servir --host 127.0.0.1 --porta 8787
```

Abra `http://127.0.0.1:8787`. Para acessar de fora do computador, configure o servidor para escutar em `0.0.0.0` e publique atrás de HTTPS.

## Gerar um embed

| Conteúdo | Endpoint |
| --- | --- |
| Filme | `GET /api/v1/embed/movie/{tmdb_id}` |
| Série/episódio | `GET /api/v1/embed/series/{tmdb_id}?season=1&episode=1` |

```bash
curl "http://127.0.0.1:8787/api/v1/embed/movie/550"
curl "http://127.0.0.1:8787/api/v1/embed/series/66732?season=1&episode=1"
```

A resposta inclui `embed_url` e um snippet HTML em `iframe`. Se preferir, use a URL diretamente:

```html
<iframe
  src="https://SUA-API/embed/movie/550"
  width="100%" height="480"
  allow="autoplay; fullscreen; picture-in-picture; encrypted-media"
  allowfullscreen
  title="KDKL player"></iframe>
```

Veja os exemplos completos, a API TMDB e artwork real em [`docs/api-publica.md`](docs/api-publica.md). Para integrações de busca, ficha, disponibilidade e reprodução, há também a API JSON v2 em `/v2/docs` e `/v2/openapi.json`.

## Configuração de produção

Defina segredos no ambiente do servidor, nunca no HTML:

- `KDKL_EMBED_SECRET`: assinatura das sessões curtas do player.
- `KDKL_CHAVE`: protege as rotas privadas `/v1/*`.
- `TMDB_API_KEY` ou `TMDB_BEARER`: metadados/artwork e descoberta por título quando não há vínculo local.
- `KDKL_PUBLIC_BASE_URL`: domínio público do serviço, se o proxy não o determinar automaticamente.

O Blueprint [`render.yaml`](render.yaml) configura o comando de inicialização, health check, sincronização de vínculos e armazenamento persistente. Cadastre as credenciais como secrets do serviço no Render; a disponibilidade contínua depende do plano e dos provedores externos.

## Reprodução e limites

O player tenta as fontes ativas em ordem de preferência e muda para outra fonte quando uma falha. Um `503` significa que nenhuma fonte liberou uma faixa reproduzível naquele momento; a resposta inclui `diagnostico`, `proxima_acao` e `requisicao_id`. Sem vínculos locais ou metadados do TMDB, a API não consegue pesquisar alternativas por título.

O player precisa de iframe e usa um token temporário para playback. As rotas antigas `/api/v1/embed/{identifier}` e `/embed/{identifier}` continuam funcionando por compatibilidade. A superfície pública não recebe nem revela `KDKL_CHAVE`; operações privadas seguem disponíveis em `/v1/*`.

## Testes

```bash
python -m unittest discover -s kdkl_api/testes -t . -v
npm test --prefix nodejs
```

A suíte Python usa provedores falsos e roda offline. O SDK Node.js e detalhes da API privada estão em [`docs/api-privada.md`](docs/api-privada.md).
