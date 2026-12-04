# Deploy no Render e disponibilidade 24/7

O blueprint `render.yaml` é a configuração de produção recomendada: um serviço Web Python, bind em `0.0.0.0:$PORT`, health check, chave privada gerada pelo Render, segredo HMAC gerado pelo Render e disco persistente para `dados/`.

> **Custo e disponibilidade:** o blueprint usa o plano pago `starter` e um disco persistente. Serviços gratuitos podem suspender após inatividade; nenhum health endpoint ou auto-ping transforma o plano gratuito em 24/7. Confira os valores atuais do Render antes de criar os recursos.

## Implantação

1. Envie o repositório para o GitHub e, no Render, crie um **Blueprint** selecionando esse repositório.
2. Revise o `render.yaml`. Ele configura `healthCheckPath: /health/ready`, ativa os seis adaptadores, gera `KDKL_CHAVE` e `KDKL_EMBED_SECRET`, desativa mapas de demonstração e monta o volume em `/var/data`.
3. No painel do serviço, crie a variável secreta `TMDB_API_KEY` (chave v3) ou `TMDB_BEARER` (token v4). Além de resolver IDs IMDb e enriquecer metadados, essa credencial habilita a busca de fontes alternativas pelo título quando nenhum vínculo/provedor local fornecer metadados.
4. Espere o primeiro deploy. O comando inicial sincroniza os mapas locais e sobe a API em `0.0.0.0:$PORT`.
5. Use a URL HTTPS do serviço. `RENDER_EXTERNAL_URL` é usado para gerar o `iframe`; se usar domínio customizado, defina `KDKL_PUBLIC_BASE_URL` com a URL pública HTTPS final.
6. Para restringir a incorporação, defina `KDKL_EMBED_ALLOWED_ORIGINS` como lista separada por vírgulas, por exemplo `https://site.example,https://app.example`.

As variáveis de segredo ficam no painel do Render, não no Git. `/api/v1/*` é a fachada de embed e não recebe `KDKL_CHAVE`; `/v1/*` e os endpoints de dados da `/v2` exigem a chave privada quando ela está definida. `/v2/docs` e `/v2/openapi.json` continuam públicos. Para clientes Node.js, passe a chave pelo SDK no servidor; não coloque `KDKL_CHAVE` em JavaScript entregue ao navegador.

## Sistema de disponibilidade

- `GET /health/live`: prova que o processo HTTP está respondendo.
- `GET /health/ready`: valida readiness local e é a rota configurada para o health check do Render. Falhas fazem o Render marcar a instância como não pronta e seguir a política de recuperação da plataforma.
- `GET /api/v1/health`: estado público simples e tempo de atividade.
- A saúde real dos adaptadores/fornecedores continua em `/v1/saude` (privada) e pode ser consultada com `X-API-Key` ou `Authorization: Bearer ...`.
- Um serviço externo de monitoramento pode consultar `/health/ready` e avisar quando houver indisponibilidade. Essa monitoração **não** substitui um plano sempre ativo.

Não há loop de auto-ping para contornar a suspensão de instâncias gratuitas. Em um plano sempre ativo, o processo continua rodando; o health check monitora o processo, e o disco montado evita perder grafo/cache/estado em reinicializações.

## Execução local equivalente

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
export TMDB_API_KEY="sua-chave"
export KDKL_CHAVE="uma-chave-privada-local"
export KDKL_EMBED_SECRET="um-segredo-aleatorio-com-pelo-menos-32-bytes"
python -m kdkl_api servir --host 0.0.0.0 --porta 8787 --sincronizar
```

No PowerShell, use `./iniciar_api.ps1 -Endereco 127.0.0.1 -Porta 8787`. Para produção atrás de proxy confiável, `KDKL_TRUST_PROXY=true` permite usar `X-Forwarded-Proto`/`X-Forwarded-For` encaminhados pelo proxy; não habilite essa opção em um servidor que recebe tráfego direto da internet.
