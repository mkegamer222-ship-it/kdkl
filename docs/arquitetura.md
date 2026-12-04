# Arquitetura e organização

## Camadas

```text
Browser / integrador
        │
        ├── / e /docs       interface Player/Documentação
        ├── /api/v1/*       fachada pública, só leitura, rate limit
        ├── /embed/*        player próprio em iframe + token HMAC curto
        └── /v1/*           API privada, protegida por KDKL_CHAVE
                │
        kdkl_api/servidor.py  transporte HTTP, CORS, validação e dispatch
                │
        kdkl_api/api/         identidade TMDB/IMDb, sessão do embed e limites
                │
        kdkl_api/registro.py  composição de serviços de domínio
                │
        ├── fusao/            busca, metadados, reprodução, saúde e histórico
        ├── provedores/       adaptadores privados, um contrato por fornecedor
        ├── tmdb/             cliente TMDB e grafo de IDs nativos
        ├── ui/               interface web e documentação simplificada
        ├── player/           HTML, CSS, JS e dependência HLS local
        └── fornecedores/     clientes/fontes originais usados pelos adaptadores
```

A fachada pública **não** chama a API privada por HTTP: ela usa o mesmo `Registro` dentro do processo. Assim, a chave privada não é copiada para a camada pública, nem aparece no HTML/JavaScript.

## Responsabilidades

- `kdkl_api/api/identificadores.py`: valida IDs/URLs oficiais do TMDB e IMDb e resolve IMDb → TMDB sem buscar a URL fornecida.
- `kdkl_api/api/publica.py`: formato público, sanitização de respostas, URL do iframe, metadados e playback.
- `kdkl_api/api/tokens.py`: assinatura HMAC e expiração/escopo do token do player.
- `kdkl_api/api/limites.py`: rate limit em janela deslizante, limitado à instância.
- `kdkl_api/servidor.py`: interface em `/`, documentação em `/docs`, índice JSON em `/api`, endpoints HTTP, autenticação privada, probes e entrega de assets.
- `kdkl_api/ui/`: interface responsiva de duas abas e os exemplos de embed TMDB para Stranger Things e Clube da Luta.
- `kdkl_api/fusao/`: regras de domínio existentes da API unificada e failover entre fontes.
- `kdkl_api/player/`: player de primeira parte. O servidor HTML exige `Sec-Fetch-Dest: iframe`; o próprio JavaScript verifica novamente que está dentro de um frame.
- `fornecedores/`: código vendorizado dos clientes originais. Não contém segredos de deploy.
- `dados/`: grafo, cache e estado persistente. Em Render, fica no disco montado em `/var/data/kdkl`.
- `nodejs/`: SDK legado da API privada; sua autenticação continua separada da API pública.
- `docs/`: contrato público, deploy e documentação da API privada.

## Contrato de IDs

A identidade canônica é `tmdb:{movie|tv}:{id}`. O parser aceita IDs e URLs de título oficiais (`themoviedb.org/movie|tv/{id}` e `imdb.com/title/tt...`) sem acessar o link enviado. Um IMDb `tt...` é resolvido no servidor pelo endpoint `find` do TMDB, que escolhe `movie_results` ou `tv_results`. O tipo explícito é aceito para evitar ambiguidades; o token do iframe fica escopado à identidade canônica e ao episódio.

Na reprodução, vínculos existentes e fontes de resolução direta são tentados em conjunto. Para provedores sem vínculo, o serviço usa título/ano do grafo, de metadados obtidos em uma fonte existente ou do TMDB para buscar e validar candidatos; a falha de um adaptador não interrompe os outros. A descoberta não é possível se nenhum desses caminhos fornecer o título do ID numérico.

## Persistência e processo

O servidor usa `ThreadingHTTPServer`, biblioteca padrão e adaptadores independentes. O arquivo `dados/vinculos.json` é o grafo de relações entre TMDB e IDs nativos. O cache TMDB/Fenix e o estado do ZappTV também são escritos em `KDKL_DADOS`.

Em Render, o blueprint cria um serviço Web `starter`, configura `/health/ready`, preserva `KDKL_DADOS` em disco e mantém o processo acordado no plano sempre ativo. O endpoint de health verifica o processo/diretório local, não faz chamadas lentas a todos os provedores.
