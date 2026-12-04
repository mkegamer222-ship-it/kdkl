"""Especificação OpenAPI 3.1 e catálogo de endpoints públicos."""

from __future__ import annotations

from .. import __version__

ENDPOINTS = [
    {
        "method": "GET",
        "path": "/search",
        "summary": "Busca unificada, paginada e sem duplicatas",
    },
    {
        "method": "GET",
        "path": "/media/{type}/{id}",
        "summary": "Ficha canônica com disponibilidade e seções opcionais",
    },
    {
        "method": "GET",
        "path": "/media/{type}/{id}/playback",
        "summary": "Melhor reprodução e servidores alternativos",
    },
    {
        "method": "GET",
        "path": "/media/{type}/{id}/availability",
        "summary": "Cobertura agregada da mídia",
    },
    {
        "method": "GET",
        "path": "/resolve/{type}/{id}",
        "summary": "Atalho: ficha + disponibilidade + reprodução em uma chamada",
    },
    {
        "method": "GET",
        "path": "/health",
        "summary": "Estado resumido do serviço",
    },
    {
        "method": "GET",
        "path": "/openapi.json",
        "summary": "Especificação legível por máquina",
    },
]


def _parametro(nome: str, local: str, esquema: dict, descricao: str) -> dict:
    return {
        "name": nome,
        "in": local,
        "required": local == "path",
        "description": descricao,
        "schema": esquema,
    }


def _resposta(ref: str) -> dict:
    return {
        "200": {
            "description": "Sucesso",
            "content": {
                "application/json": {"schema": {"$ref": f"#/components/schemas/{ref}"}},
            },
        },
        "400": {"$ref": "#/components/responses/InvalidRequest"},
        "404": {"$ref": "#/components/responses/NotFound"},
        "502": {"$ref": "#/components/responses/UpstreamError"},
        "503": {"$ref": "#/components/responses/Unavailable"},
    }


def openapi_spec() -> dict:
    tipo = {"type": "string", "enum": ["movie", "tv"]}
    identificador = {"type": "integer", "minimum": 1}
    parametros_midia = [
        _parametro("type", "path", tipo, "Tipo de mídia."),
        _parametro("id", "path", identificador, "ID do TMDB."),
    ]
    parametros_temporada = [
        _parametro("season", "query", {"type": "integer", "minimum": 0}, "Temporada (séries)."),
        _parametro("episode", "query", {"type": "integer", "minimum": 1}, "Episódio (séries)."),
        _parametro("quality", "query", {"type": "string"}, "Qualidade preferida: 480, 720, 1080, 2160."),
        _parametro("audio", "query", {"type": "string"}, "Áudio preferido: dublado, legendado, original."),
    ]
    include = _parametro(
        "include", "query", {"type": "string"},
        "Seções extras separadas por vírgula: availability, playback, episodes.",
    )
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "KDKL API",
            "version": __version__,
            "description": (
                "Contrato público unificado. Os consumidores nunca recebem nomes "
                "internos de provedores: a reprodução expõe apenas servidores neutros."
            ),
        },
        "servers": [{"url": "/v2", "description": "API pública v2"}],
        "security": [{"ApiKeyAuth": []}, {}],
        "paths": {
            "/search": {
                "get": {
                    "summary": "Busca unificada",
                    "description": "Consulta todos os catálogos em paralelo e devolve grupos canônicos, sem duplicatas.",
                    "parameters": [
                        _parametro("q", "query", {"type": "string", "minLength": 2, "maxLength": 200}, "Termo buscado."),
                        _parametro("limit", "query", {"type": "integer", "minimum": 1, "maximum": 50, "default": 10}, "Itens por página."),
                        _parametro("cursor", "query", {"type": "string"}, "Cursor opaco devolvido em meta.next_cursor."),
                        _parametro("type", "query", tipo, "Filtra filmes ou séries."),
                        _parametro("include", "query", {"type": "string"}, "Use availability para incluir cobertura."),
                    ],
                    "responses": _resposta("SearchEnvelope"),
                },
            },
            "/media/{type}/{id}": {
                "get": {
                    "summary": "Ficha canônica",
                    "parameters": parametros_midia + parametros_temporada + [include],
                    "responses": _resposta("MediaEnvelope"),
                },
            },
            "/media/{type}/{id}/playback": {
                "get": {
                    "summary": "Reprodução federada",
                    "parameters": parametros_midia + parametros_temporada,
                    "responses": _resposta("PlaybackEnvelope"),
                },
            },
            "/media/{type}/{id}/availability": {
                "get": {
                    "summary": "Disponibilidade agregada",
                    "parameters": parametros_midia + [
                        _parametro("season", "query", {"type": "integer", "minimum": 0}, "Temporada (séries)."),
                    ],
                    "responses": _resposta("AvailabilityEnvelope"),
                },
            },
            "/resolve/{type}/{id}": {
                "get": {
                    "summary": "Resolução completa",
                    "description": "Equivale a /media/{type}/{id} com include=availability,playback.",
                    "parameters": parametros_midia + parametros_temporada,
                    "responses": _resposta("MediaEnvelope"),
                },
            },
            "/health": {
                "get": {
                    "summary": "Estado resumido",
                    "responses": _resposta("HealthEnvelope"),
                },
            },
            "/openapi.json": {
                "get": {
                    "summary": "Especificação OpenAPI",
                    "responses": {"200": {"description": "Documento OpenAPI"}},
                },
            },
        },
        "components": {
            "securitySchemes": {
                "ApiKeyAuth": {
                    "type": "apiKey",
                    "in": "header",
                    "name": "X-API-Key",
                    "description": "Opcional quando o servidor não define KDKL_CHAVE.",
                },
            },
            "responses": {
                "InvalidRequest": {
                    "description": "Requisição inválida",
                    "content": {"application/json": {"schema": {"$ref": "#/components/schemas/ErrorEnvelope"}}},
                },
                "NotFound": {
                    "description": "Mídia não encontrada",
                    "content": {"application/json": {"schema": {"$ref": "#/components/schemas/ErrorEnvelope"}}},
                },
                "UpstreamError": {
                    "description": "Falha temporária em um serviço externo",
                    "content": {"application/json": {"schema": {"$ref": "#/components/schemas/ErrorEnvelope"}}},
                },
                "Unavailable": {
                    "description": "Serviço indisponível",
                    "content": {"application/json": {"schema": {"$ref": "#/components/schemas/ErrorEnvelope"}}},
                },
            },
            "schemas": {
                "Meta": {
                    "type": "object",
                    "required": ["request_id", "api_version", "took_ms"],
                    "properties": {
                        "request_id": {"type": "string"},
                        "api_version": {"type": "string", "const": "2"},
                        "took_ms": {"type": "number"},
                        "total": {"type": "integer"},
                        "returned": {"type": "integer"},
                        "next_cursor": {"type": ["string", "null"]},
                        "partial": {"type": "boolean"},
                    },
                },
                "Error": {
                    "type": "object",
                    "required": ["code", "message", "request_id"],
                    "properties": {
                        "code": {"type": "string"},
                        "message": {"type": "string"},
                        "details": {"type": ["string", "null"]},
                        "request_id": {"type": "string"},
                    },
                },
                "ErrorEnvelope": {
                    "type": "object",
                    "required": ["data", "error", "meta"],
                    "properties": {
                        "data": {"type": "null"},
                        "error": {"$ref": "#/components/schemas/Error"},
                        "meta": {"$ref": "#/components/schemas/Meta"},
                    },
                },
                "Availability": {
                    "type": "object",
                    "required": ["available", "server_count", "server_total", "coverage", "complete"],
                    "properties": {
                        "available": {"type": "boolean"},
                        "server_count": {"type": "integer"},
                        "server_total": {"type": "integer"},
                        "coverage": {"type": "number"},
                        "complete": {"type": "boolean"},
                    },
                },
                "Episode": {
                    "type": "object",
                    "properties": {
                        "season": {"type": ["integer", "null"]},
                        "number": {"type": ["integer", "null"]},
                        "title": {"type": "string"},
                        "overview": {"type": "string"},
                        "runtime_seconds": {"type": ["integer", "null"]},
                        "poster": {"type": "string"},
                        "available": {"type": "boolean"},
                    },
                },
                "Subtitle": {
                    "type": "object",
                    "properties": {
                        "language": {"type": "string"},
                        "label": {"type": "string"},
                        "url": {"type": "string"},
                        "format": {"type": "string"},
                        "default": {"type": "boolean"},
                    },
                },
                "Server": {
                    "type": "object",
                    "required": ["id", "name", "primary", "quality", "audio", "url", "format"],
                    "properties": {
                        "id": {"type": "string"},
                        "name": {"type": "string"},
                        "primary": {"type": "boolean"},
                        "quality": {"type": ["integer", "null"]},
                        "audio": {"type": "string"},
                        "audio_label": {"type": "string"},
                        "url": {"type": "string"},
                        "format": {"type": "string"},
                        "expires_at": {"type": ["number", "null"], "description": "Unix timestamp in seconds when the signed URL expires."},
                        "verified": {"type": ["boolean", "null"]},
                        "verification": {"type": "string", "enum": ["ok", "failed", "unknown"]},
                        "headers": {"type": "object", "additionalProperties": {"type": "string"}},
                        "subtitles": {"type": "array", "items": {"$ref": "#/components/schemas/Subtitle"}},
                        "resume": {"$ref": "#/components/schemas/Resume"},
                    },
                },
                "Resume": {
                    "type": "object",
                    "properties": {
                        "position": {"type": ["number", "null"]},
                        "duration": {"type": ["number", "null"]},
                        "percent": {"type": ["number", "null"]},
                        "completed": {"type": "boolean"},
                        "updated_at": {"type": ["string", "null"]},
                    },
                },
                "Playback": {
                    "type": "object",
                    "properties": {
                        "media_id": {"type": "string"},
                        "season": {"type": ["integer", "null"]},
                        "episode": {"type": ["integer", "null"]},
                        "best": {"$ref": "#/components/schemas/Server"},
                        "servers": {"type": "array", "items": {"$ref": "#/components/schemas/Server"}},
                        "subtitles": {"type": "array", "items": {"$ref": "#/components/schemas/Subtitle"}},
                        "resume": {"$ref": "#/components/schemas/Resume"},
                        "checked": {"type": "boolean"},
                        "warnings": {"type": "array", "items": {"type": "object"}},
                        "took_ms": {"type": ["number", "null"]},
                    },
                },
                "Media": {
                    "type": "object",
                    "required": ["id", "type", "title"],
                    "properties": {
                        "id": {"type": "string"},
                        "type": {"type": ["string", "null"], "enum": ["movie", "tv", None]},
                        "tmdb_id": {"type": ["integer", "null"]},
                        "title": {"type": "string"},
                        "original_title": {"type": "string"},
                        "year": {"type": ["integer", "null"]},
                        "poster": {"type": "string"},
                        "backdrop": {"type": "string"},
                        "overview": {"type": "string"},
                        "rating": {"type": ["number", "null"]},
                        "genres": {"type": "array", "items": {"type": "string"}},
                        "runtime_minutes": {"type": ["integer", "null"]},
                        "seasons": {"type": "array", "items": {"type": "integer"}},
                        "cast": {"type": "array", "items": {"type": "string"}},
                        "episodes": {"type": "array", "items": {"$ref": "#/components/schemas/Episode"}},
                        "availability": {"$ref": "#/components/schemas/Availability"},
                        "playback": {"$ref": "#/components/schemas/Playback"},
                        "warnings": {"type": "array", "items": {"type": "object"}},
                    },
                },
                "SearchItem": {
                    "type": "object",
                    "required": ["id", "title"],
                    "properties": {
                        "id": {"type": "string"},
                        "type": {"type": ["string", "null"]},
                        "tmdb_id": {"type": ["integer", "null"]},
                        "title": {"type": "string"},
                        "year": {"type": ["integer", "null"]},
                        "poster": {"type": "string"},
                        "overview": {"type": "string"},
                        "rating": {"type": ["number", "null"]},
                        "server_count": {"type": "integer"},
                        "availability": {"$ref": "#/components/schemas/Availability"},
                    },
                },
                "Health": {
                    "type": "object",
                    "properties": {
                        "status": {"type": "string", "enum": ["ok", "degraded"]},
                        "version": {"type": "string"},
                        "providers_total": {"type": "integer"},
                        "providers_available": {"type": "integer"},
                        "graph_titles": {"type": "integer"},
                        "tmdb_configured": {"type": "boolean"},
                        "playback_status": {"type": "string", "enum": ["not_checked"]},
                        "playback_probe": {"type": "string"},
                    },
                },
                "SearchData": {
                    "type": "object",
                    "properties": {
                        "items": {"type": "array", "items": {"$ref": "#/components/schemas/SearchItem"}},
                        "query": {"type": "string"},
                    },
                },
                "SearchEnvelope": {
                    "type": "object",
                    "required": ["data", "error", "meta"],
                    "properties": {
                        "data": {"$ref": "#/components/schemas/SearchData"},
                        "error": {"type": "null"},
                        "meta": {"$ref": "#/components/schemas/Meta"},
                    },
                },
                "MediaEnvelope": {
                    "type": "object",
                    "required": ["data", "error", "meta"],
                    "properties": {
                        "data": {"$ref": "#/components/schemas/Media"},
                        "error": {"type": "null"},
                        "meta": {"$ref": "#/components/schemas/Meta"},
                    },
                },
                "PlaybackEnvelope": {
                    "type": "object",
                    "required": ["data", "error", "meta"],
                    "properties": {
                        "data": {"$ref": "#/components/schemas/Playback"},
                        "error": {"type": "null"},
                        "meta": {"$ref": "#/components/schemas/Meta"},
                    },
                },
                "AvailabilityEnvelope": {
                    "type": "object",
                    "required": ["data", "error", "meta"],
                    "properties": {
                        "data": {"$ref": "#/components/schemas/Availability"},
                        "error": {"type": "null"},
                        "meta": {"$ref": "#/components/schemas/Meta"},
                    },
                },
                "HealthEnvelope": {
                    "type": "object",
                    "required": ["data", "error", "meta"],
                    "properties": {
                        "data": {"$ref": "#/components/schemas/Health"},
                        "error": {"type": "null"},
                        "meta": {"$ref": "#/components/schemas/Meta"},
                    },
                },
            },
        },
    }
