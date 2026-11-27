"""Rotas de autenticação: login (senha única) e logout."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.erros import RegraNegocioError
from app.services.auth import autenticar_senha, segundos_bloqueio
from app.web import render

router = APIRouter(tags=["auth"])


def _chave_cliente(request: Request) -> str:
    return request.client.host if request.client else "local"


@router.get("/login")
def pagina_login(request: Request) -> Response:
    """Exibe a tela de login ou redireciona para o início se já autenticado."""
    if request.session.get("autenticado"):
        return RedirectResponse(url="/", status_code=303)
    restantes = segundos_bloqueio(_chave_cliente(request))
    erro = (
        f"Muitas tentativas incorretas. Aguarde {restantes}s para tentar novamente."
        if restantes > 0
        else None
    )
    return render(request, "auth/login.html", {"erro": erro})


@router.post("/login")
def entrar(
    request: Request,
    senha: str = Form(default=""),
    db: Session = Depends(get_db),
) -> Response:
    """Autentica a senha única e inicia cookie de sessão."""
    chave = _chave_cliente(request)
    try:
        autenticar_senha(db, senha, chave_cliente=chave)
    except RegraNegocioError as exc:
        status = 429 if segundos_bloqueio(chave) > 0 else 401
        return render(
            request,
            "auth/login.html",
            {"erro": exc.mensagem},
            status=status,
        )

    request.session.clear()
    request.session["autenticado"] = True
    return RedirectResponse(url="/", status_code=303)


@router.get("/sair")
def sair(request: Request) -> Response:
    """Encerra a sessão do usuário e redireciona para o login."""
    request.session.clear()
    return RedirectResponse(url="/login", status_code=303)
