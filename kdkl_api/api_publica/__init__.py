"""Camada pública v2 da KDKL API."""

from .docs import DOCS_HTML
from .openapi import ENDPOINTS, openapi_spec
from .rotas import RoteadorPublico

__all__ = ["DOCS_HTML", "ENDPOINTS", "RoteadorPublico", "openapi_spec"]
