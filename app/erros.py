"""Exceções de domínio da aplicação (PROJETO §6.5)."""

from __future__ import annotations


class RegraNegocioError(Exception):
    """Violação de regra de negócio — traduzida para HTTP 422."""

    def __init__(self, mensagem: str, campo: str | None = None) -> None:
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.campo = campo


class NaoEncontradoError(Exception):
    """Recurso inexistente — traduzido para HTTP 404."""

    def __init__(self, mensagem: str = "Registro não encontrado.") -> None:
        super().__init__(mensagem)
        self.mensagem = mensagem
