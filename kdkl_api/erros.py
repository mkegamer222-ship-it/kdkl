"""Exceções da KDKL API.

Todas herdam de :class:`ErroUnificado` e carregam um ``codigo`` estável que o
servidor HTTP usa para responder com o status adequado.
"""

from __future__ import annotations


class ErroUnificado(Exception):
    """Erro base da camada unificada."""

    codigo = "erro"
    status_http = 500

    def __init__(self, mensagem: str, *, detalhe: str | None = None):
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.detalhe = detalhe

    def para_dict(self) -> dict:
        saida = {"erro": self.codigo, "mensagem": self.mensagem}
        if self.detalhe:
            saida["detalhe"] = self.detalhe
        return saida


class ErroConfiguracao(ErroUnificado):
    codigo = "configuracao"
    status_http = 500


class ErroValidacao(ErroUnificado):
    codigo = "validacao"
    status_http = 400


class ErroAcessoNegado(ErroUnificado):
    codigo = "acesso_negado"
    status_http = 403


class ErroLimiteRequisicoes(ErroUnificado):
    codigo = "limite_requisicoes"
    status_http = 429


class ErroNaoEncontrado(ErroUnificado):
    codigo = "nao_encontrado"
    status_http = 404


class ErroProvedor(ErroUnificado):
    """Falha ao falar com um provedor específico."""

    codigo = "provedor"
    status_http = 502

    def __init__(self, provedor: str, mensagem: str, *, detalhe: str | None = None):
        super().__init__(mensagem, detalhe=detalhe)
        self.provedor = provedor

    def para_dict(self) -> dict:
        saida = super().para_dict()
        saida["provedor"] = self.provedor
        return saida


class ProvedorIndisponivel(ErroProvedor):
    codigo = "provedor_indisponivel"
    status_http = 503


class ErroTMDB(ErroUnificado):
    codigo = "tmdb"
    status_http = 502