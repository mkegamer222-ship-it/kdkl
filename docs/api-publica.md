# API pública e player embed

A interface do serviço fica em `/` e tem as abas **Player** e **Documentação**; `/docs` abre o guia diretamente e `/api` mantém um índice JSON das rotas. A fachada pública fica em `/api/v1`. Ela chama o registro privado dentro do mesmo processo; **não** envia `KDKL_CHAVE` ao navegador e não repassa as rotas administrativas `/v1`. A superfície pública é somente de leitura, tem limite de requisições e filtra IDs/referências internas dos provedores.

O player é do próprio projeto. O endpoint `/embed/...` foi feito para ser usado em um `<iframe>`; uma navegação direta retorna erro. O embed não falsifica a origem de terceiros nem contorna DRM, autenticação ou restrições dos serviços de origem.

## Identificadores aceitos

| Forma | Exemplo | Observação |
| --- | --- | --- |
| TMDB canônico | `tmdb:movie:603` / `tmdb:tv:1622` | Inclui o tipo no próprio identificador. |
| TMDB numérico | `603?type=movie` | O tipo é obrigatório; IDs de filme e série não são intercambiáveis. |
| IMDb | `imdb:tt0133093`, `tt0133093` ou `https://www.imdb.com/title/tt0133093/` | Resolvido no servidor via TMDB. Precisa de `TMDB_API_KEY` ou `TMDB_BEARER`. |
| URL TMDB | `https://www.themoviedb.org/movie/603-the-matrix` ou `/tv/66732-stranger-things` | O ID e o tipo vêm do caminho; não precisa de credencial TMDB para extrair a identidade. |

A interface abre no exemplo **Stranger Things** (`tmdb:tv:66732`, temporada 1, episódio 1) e permite alternar para **Clube da Luta** (`tmdb:movie:550`). São embeds reais: a API consulta as fontes disponíveis; a reprodução depende dos catálogos ativos.

As URLs aceitas são apenas analisadas localmente; o servidor não acessa o host informado. Em uma rota HTTP, codifique caracteres reservados da URL (como `/` → `%2F`) para mantê-la em um único segmento. Os domínios permitidos são `imdb.com` e `themoviedb.org`, e caminhos fora de `/title/tt...`, `/movie/{id}` ou `/tv/{id}` são rejeitados.

O parâmetro `type` aceita `movie`/`tv` (também `filme`/`série`). Se o tipo do identificador canônico conflitar com o parâmetro, a requisição é rejeitada.

## Endpoints

| Método | Rota | O que faz |
| --- | --- | --- |
| `GET` | `/api/v1/health` | Estado simples do serviço e tempo de atividade. |
| `GET` | `/api/v1/search?q=matrix&type=movie&limit=10` | Busca agregada, sem IDs privados dos provedores. |
| `GET` | `/api/v1/resolve/{identifier}?type=movie` | Converte TMDB/IMDb em identidade TMDB canônica. |
| `GET` | `/api/v1/content/{identifier}?type=tv&season=1` | Metadados e episódios públicos. |
| `GET` | `/api/v1/embed/{identifier}?type=movie` | Gera URL e snippet `<iframe>` para copiar. |
| `GET` | `/api/v1/playback/{identifier}?type=movie` | Retorna fontes de reprodução; exige `X-KDKL-Embed-Token` assinado pelo player. |
| `GET` | `/embed/{identifier}?type=movie` | Documento do player. Exige `Sec-Fetch-Dest: iframe`. |
| `GET` | `/health/live` | Liveness probe, sem dependência de serviços de terceiros. |
| `GET` | `/health/ready` | Readiness probe usado pelo Render. |

Os endpoints públicos de catálogo e embed usam o rate limit configurado por `KDKL_PUBLIC_RATE_LIMIT` e `KDKL_PUBLIC_RATE_WINDOW` (padrão: 120 requisições por 60 segundos, por instância e IP). `/health/*` não consome a cota.

## Exemplos

### Resolver um IMDb ID

```bash
curl "https://SUA-API.onrender.com/api/v1/resolve/imdb:tt0133093"
```

Resposta resumida:

```json
{
  "id": "tmdb:movie:603",
  "ids": { "tmdb": 603, "imdb": "tt0133093" },
  "tipo": "movie",
  "origem_solicitada": "imdb"
}
```

### Ler metadados por TMDB

```bash
curl "https://SUA-API.onrender.com/api/v1/content/tmdb:movie:603"
```

A resposta usa nomes em inglês (`title`, `overview`, `poster`, `availability`) e inclui os IDs TMDB/IMDb conhecidos. Referências nativas, tokens e nomes internos dos provedores não são retornados.

### Gerar um embed

```bash
curl "https://SUA-API.onrender.com/api/v1/embed/imdb:tt0133093"
```

A resposta inclui `embed_url`, `iframe` e `requires_iframe: true`. Exemplo do snippet:

```html
<iframe
  src="https://SUA-API.onrender.com/embed/tmdb%3Amovie%3A603"
  width="100%"
  height="480"
  loading="lazy"
  allow="autoplay; fullscreen; picture-in-picture; encrypted-media"
  allowfullscreen
  referrerpolicy="strict-origin-when-cross-origin"
  title="KDKL player">
</iframe>
```

Use o snippet em uma página HTML. Abrir a URL do player em uma aba comum retorna `403` com a mensagem de que o iframe é obrigatório. O navegador deve enviar `Sec-Fetch-Dest: iframe`; o documento também verifica que continua dentro de um frame.

### Escolher episódio de série

```bash
curl "https://SUA-API.onrender.com/api/v1/embed/tmdb:tv:1622?season=1&episode=1"
```

Sem temporada/episódio explícitos, a camada de reprodução escolhe o primeiro episódio disponível. O token do embed é assinado e vinculado ao título, tipo e episódio, expira após 15 minutos por padrão e não substitui a disponibilidade real da fonte.

## Busca de fontes e failover

O playback tenta, em paralelo, os vínculos do grafo e os provedores ativos configurados em `KDKL_PROVEDORES`. Quando não existe vínculo para um provedor, o serviço usa o título/ano do grafo, dos metadados de uma fonte direta já encontrada ou do TMDB para pesquisar nesse provedor e validar tipo/ano antes de reproduzir. Assim, FenixFlix é uma opção entre várias — uma falha de stream não cancela as demais.

Configure `TMDB_API_KEY` ou `TMDB_BEARER` para resolver IMDb e descobrir alternativas quando nenhum vínculo ou provedor disponível fornecer metadados de título. Se todas as fontes falharem, o playback retorna `503` (`servico_indisponivel`) em vez de um `502` genérico; o player mostra uma mensagem de indisponibilidade e tenta automaticamente a próxima fonte quando uma transmissão falha. A disponibilidade depende dos catálogos, credenciais e rede de cada fornecedor.

## Integração e limites

- `/api/v1/playback` **não** é uma rota anônima de listagem de streams. Ela só atende com `X-KDKL-Embed-Token`, obtido pelo carregamento legítimo do player dentro do iframe. A resposta pode conter URLs temporárias de mídia para o navegador reproduzir.
- O player suporta MP4 e HLS (HLS.js local, sem CDN externa). Fontes DASH são detectadas e exibidas como não suportadas.
- A mídia é entregue pelo host de origem; a KDKL não faz proxy nem armazena o vídeo. CORS, expiração, região e disponibilidade do fornecedor ainda podem impedir a reprodução.
- A API pública é de leitura. Alterações, backups e controles administrativos permanecem nas rotas privadas `/v1/*`, protegidas por `KDKL_CHAVE` quando configurada.
- O limitador em memória é por processo/instância. Para múltiplas instâncias que precisem de uma cota global, mova a limitação para um gateway/Redis.
- Para restringir os domínios que podem incorporar o player, configure `KDKL_EMBED_ALLOWED_ORIGINS=https://site.example,https://app.example`. O CSP `frame-ancestors` também recebe essa allowlist. Com allowlist ativa, o `Referer` é obrigatório e precisa corresponder à origem; páginas que o suprimem serão recusadas.
- Use apenas conteúdo que você tem autorização para acessar e distribuir. Consulte os termos de uso e a legislação aplicável.
