# FenixFlix API — catálogo e reprodução

Cliente e verificador da API do addon Stremio **FenixFlix** (`com.fenixflix` v1.3.1).
Somente biblioteca padrão do Python 3.9+ — não precisa instalar nada.

## Conteúdo

```
fenixflix-api/
├─ src/fenixflix.py   cliente: manifest, catálogo, meta, streams, resolve, probe da cadeia
├─ src/verify.py      verificador: catálogo + reprodução -> reports/report-<ts>.{json,html}
├─ src/play.py        resolve um título, mostra a cadeia e abre/baixa a mídia
├─ src/fenixflix.js   cliente equivalente em Node 18+
├─ src/verify.js      verificador em Node (mesmos checks)
├─ examples/quickstart.py
└─ docs/API.md        especificação completa (endpoints, cadeia, bloqueios)
```

## Uso

```bash
python src/verify.py --mode=all --ids=tt0816692,tt7631058:1:2
python src/verify.py --mode=catalog
python src/play.py --id tt0816692 --list
python src/play.py --id tt0816692 --quality 1080p --download 2
python examples/quickstart.py
```

## O que é verificado

- **Catálogo**: manifest, catálogos default e configurados, schema das metas, prefixos de id,
  ids `zeusanime2:` (deflate), paginação, `/meta` e vazamento de cache entre catálogos do mesmo tipo.
- **Reprodução**: schema do stream, marcadores de áudio/provedor, token `hf_`, 302 do resolvedor,
  classificação do host, cadeia completa, `206` + `Content-Range` + `video/mp4`, bytes reais,
  container e assinatura HMAC com expiração.

## Regras da API (resumo)

```
manter >= 2 s entre requisições      rajadas rendem 403 temporário
{"streams":[]} com HTTP 200         não é erro: sem fonte no momento
HEAD no CDN devolve 200 e tamanho 0  use GET com Range para provar
cache do backend é por TIPO          use ?_=<rand> ao comparar catálogos
```

Detalhes em `docs/API.md`; traços e evidências em `docs/EVIDENCE.md`.
