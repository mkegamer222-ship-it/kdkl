# KDKL · API pública e player embed

Backend Python com uma interface web responsiva de duas abas: **Player** (Stranger Things e Clube da Luta como exemplos com IDs TMDB reais) e **Documentação** simplificada. A API identifica conteúdo por TMDB/IMDb e consulta os adaptadores privados para reproduzir fontes no player próprio dentro de iframe.

> Use somente fontes e conteúdos que você tem autorização para acessar. O projeto não hospeda mídia, não contorna DRM e não deve ser usado para burlar login, região ou direitos autorais.

## Em resumo

- Interface em `/` com duas abas, seleção dos dois títulos de demonstração e snippet de iframe copiável; `/docs` abre a documentação e `/api` lista as rotas em JSON.
- API pública de leitura em `/api/v1/*`; não expõe `KDKL_CHAVE` nem referências internas de provedores.
- API privada existente em `/v1/*`, protegida por `KDKL_CHAVE` em produção.
- IDs aceitos: `tmdb:movie:603`, `tmdb:tv:1622`, `imdb:tt0133093`, `tt0133093` e URLs de título do TMDB/IMDb. Links são analisados localmente; IDs IMDb são resolvidos no servidor via TMDB.
- Reprodução federada: tenta vínculos existentes, resolução direta e busca por título nos outros provedores ativos; uma fonte que falha não impede as demais. Para descobrir fontes, usa títulos/anos do grafo, de provedores disponíveis ou do TMDB; credenciais TMDB cobrem títulos ainda sem metadados locais.
- Player próprio em `/embed/{id}`. A rota recusa navegação fora de iframe; fontes de playback exigem um token HMAC curto, escopado ao título/episódio.
- MP4 e HLS no player, com HLS.js servido localmente. DASH é sinalizado como não suportado.
- Limite de requisições públicas e rotas `/health/live` e `/health/ready`.
- `render.yaml` configura serviço sempre ativo (`starter`), health check e disco persistente. O plano e o disco podem ter custo.

## Começar localmente

Requisitos: Python 3.11+.

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

Configure as variáveis de ambiente (veja [`.env.example`](.env.example)). Defina `TMDB_API_KEY` ou `TMDB_BEARER` para resolver URLs/IDs IMDb e obter metadados; isso também habilita descoberta alternativa quando o título não está no grafo nem pode ser obtido de outro provedor. Inicie:

```bash
export KDKL_CHAVE="chave-privada-local"
export KDKL_EMBED_SECRET="segredo-aleatorio-longo"
python -m kdkl_api servir --host 127.0.0.1 --porta 8787 --sincronizar
```

No Windows/PowerShell, use `./iniciar_api.ps1 -Endereco 127.0.0.1 -Porta 8787`.

## API pública

Base local: `http://127.0.0.1:8787`.

| Método | Endpoint | Uso |
| --- | --- | --- |
| `GET` | `/api/v1/health` | Saúde pública/uptime. |
| `GET` | `/api/v1/search?q=matrix&type=movie` | Busca agregada. |
| `GET` | `/api/v1/resolve/imdb:tt0133093` | Resolve IMDb → TMDB. Também aceita URL de título oficial. |
| `GET` | `/api/v1/resolve/https%3A%2F%2Fwww.themoviedb.org%2Fmovie%2F603-the-matrix` | Resolve uma URL do TMDB para a identidade canônica. |
| `GET` | `/api/v1/content/tmdb:movie:603` | Ficha pública por TMDB ou IMDb. |
| `GET` | `/api/v1/embed/imdb:tt0133093` | Cria URL e snippet do iframe. |
| `GET` | `/api/v1/playback/{id}` | Fontes de mídia; exige `X-KDKL-Embed-Token` do player. |
| `GET` | `/embed/{id}` | Player; exige header de navegação `Sec-Fetch-Dest: iframe`. |

IDs TMDB numéricos precisam de `type=movie|tv`; o formato canônico já inclui o tipo. Links aceitos são páginas de título do `themoviedb.org` (`/movie/{id}-slug` ou `/tv/{id}-slug`) e do IMDb (`/title/tt...`). Ao enviar uma URL como segmento de rota, codifique caracteres reservados (por exemplo, `/` como `%2F`). O servidor não acessa a URL fornecida: apenas valida domínio, caminho e ID. Para série, use `season` e `episode` no endpoint de embed:

```text
GET /api/v1/embed/tmdb:tv:1622?season=1&episode=1
```

Exemplo de embed retornado pela API:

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

O player abre somente dentro do iframe. `/api/v1/playback` não aceita chamadas sem sessão; o token é criado no servidor quando o embed é carregado, não é a chave privada da API. Consulte o contrato completo em [`docs/api-publica.md`](docs/api-publica.md).

## Render e 24/7

1. Crie um Blueprint no Render apontando para este repositório; ele lerá [`render.yaml`](render.yaml).
2. Defina `TMDB_API_KEY` ou `TMDB_BEARER` como secret no serviço.
3. Use a URL HTTPS do serviço; para domínio próprio, configure `KDKL_PUBLIC_BASE_URL`.
4. O Render usa `/health/ready`; `/health/live` pode ser configurado em um monitor externo.

O blueprint escolhe `starter` e um disco persistente para não perder dados locais. **O plano gratuito pode suspender por inatividade**; health checks não mantêm um serviço gratuito acordado. A disponibilidade 24/7 depende de um plano sempre ativo e da disponibilidade do próprio Render/fornecedores. Detalhes em [`docs/deploy-render.md`](docs/deploy-render.md).

## Organização

```text
.
├── kdkl_api/
│   ├── api/               # fachada pública, IDs, tokens e rate limit
│   ├── fusao/             # busca, metadados, reprodução, saúde e histórico
│   ├── player/            # player de reprodução e HLS.js local
│   ├── ui/                # interface Player/Documentação
│   ├── provedores/        # adaptadores do backend privado
│   ├── tmdb/              # cliente TMDB e grafo canônico
│   ├── testes/            # testes offline de domínio e HTTP
│   ├── servidor.py        # transporte HTTP / Render
│   ├── config.py          # configuração por ambiente
│   └── registro.py        # composição dos serviços
├── fornecedores/          # clientes/fonte originais usados pelos adaptadores
├── nodejs/                # SDK da API privada
├── docs/                  # API pública, deploy e API privada
├── render.yaml            # blueprint de produção no Render
├── Procfile               # comando web alternativo
└── requirements.txt
```

As respostas públicas são sanitizadas: não incluem IDs nativos, objetos `refs`, nomes privados de provedores nem a chave privada. O player recebe URLs temporárias das fontes para reprodução direta no navegador; a KDKL não faz proxy nem armazena os vídeos.

## Testes

```bash
python -m unittest discover -s kdkl_api/testes -t . -v
cd nodejs && npm test
```

A suíte Python usa provedores falsos e roda offline. O SDK Node.js cobre a API privada.

## Documentação

- [API pública, IDs, iframe e playback](docs/api-publica.md)
- [Deploy Render e disponibilidade 24/7](docs/deploy-render.md)
- [Arquitetura e responsabilidades](docs/arquitetura.md)
- [API privada e CLI](docs/api-privada.md)
