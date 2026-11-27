"""Rotas do módulo Configurações (/config): geral, segurança e backups."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

import app.config
from app.db import get_db
from app.erros import RegraNegocioError
from app.services import config_service as svc
from app.services._validacao import extrair_erros_pydantic
from app.web import eh_htmx, render, resposta_erro_formulario, toast

router = APIRouter(prefix="/config", tags=["config"])


def _resolver_caminhos(request: Request, db: Session) -> tuple[Path, Path]:
    cfg = app.config.settings
    db_state = getattr(request.app.state, "db_path", None)
    db_url = getattr(db.get_bind().url, "database", None)
    db_path = Path(db_state or db_url or cfg.db_path)

    backups_state = getattr(request.app.state, "backups_dir", None)
    if backups_state:
        backups_dir = Path(backups_state)
    elif cfg.modo == "prod":
        backups_dir = cfg.data_dir / "backups"
    else:
        backups_dir = db_path.parent / "backups"
    return db_path, backups_dir


def _contexto_dados(request: Request, db: Session) -> dict[str, object]:
    cfg = app.config.settings
    db_path, backups_dir = _resolver_caminhos(request, db)
    drive_dir = cfg.data_dir if cfg.modo == "prod" else None
    return {
        "dados": svc.obter_info_dados(
            db_path,
            backups_dir,
            modo=cfg.modo,
            drive_dir=drive_dir,
        )
    }


def _form_geral_de_config(cfg_dados: dict[str, object]) -> dict[str, object]:
    return {
        "empresa_nome": cfg_dados["empresa_nome"],
        "comissao_padrao": cfg_dados["comissao_padrao_fmt"],
        "estoque_minimo_padrao": str(cfg_dados["estoque_minimo_padrao"]),
    }


@router.get("")
def pagina_config(request: Request, db: Session = Depends(get_db)) -> Response:
    """Exibe a tela de Configurações (Geral, Segurança, Dados & Backups)."""
    geral = svc.obter_configuracoes(db)
    contexto = {
        "titulo_pagina": "Configurações",
        "geral": geral,
        "form_geral": _form_geral_de_config(geral),
        "erros_geral": {},
        "form_senha": {"encerrar_sessao": False},
        "erros_senha": {},
        **_contexto_dados(request, db),
    }
    return render(request, "config/index.html", contexto)


@router.post("/geral")
async def salvar_geral(request: Request, db: Session = Depends(get_db)) -> Response:
    """Atualiza parâmetros gerais (nome da empresa, comissão e estoque mínimo padrão)."""
    form_raw = await request.form()
    bruto = {
        "empresa_nome": str(form_raw.get("empresa_nome", "")),
        "comissao_padrao": str(form_raw.get("comissao_padrao", "")),
        "estoque_minimo_padrao": str(form_raw.get("estoque_minimo_padrao", "")),
    }
    geral_atual = svc.obter_configuracoes(db)

    try:
        entrada = svc.ConfigGeralEntrada(**bruto)
        geral_novo = svc.atualizar_configuracoes_gerais(db, entrada)
    except ValidationError as exc:
        erros = extrair_erros_pydantic(exc)
        return resposta_erro_formulario(
            request,
            "config/_geral.html",
            {"geral": geral_atual, "form_geral": bruto, "erros_geral": erros},
            mensagem_toast="Revise os campos destacados.",
        )
    except RegraNegocioError as exc:
        erros = {exc.campo or "_geral": exc.mensagem}
        return resposta_erro_formulario(
            request,
            "config/_geral.html",
            {"geral": geral_atual, "form_geral": bruto, "erros_geral": erros},
            mensagem_toast=exc.mensagem,
        )

    resp = render(
        request,
        "config/_geral.html",
        {
            "geral": geral_novo,
            "form_geral": _form_geral_de_config(geral_novo),
            "erros_geral": {},
        },
    )
    return toast(resp, "Configurações gerais salvas com sucesso.")


@router.post("/senha")
async def salvar_senha(request: Request, db: Session = Depends(get_db)) -> Response:
    """Valida senha atual, atualiza hash scrypt e opcionalmente encerra a sessão."""
    form_raw = await request.form()
    encerrar = str(form_raw.get("encerrar_sessao", "")).lower() in ("1", "true", "on", "sim")
    bruto = {
        "senha_atual": str(form_raw.get("senha_atual", "")),
        "nova_senha": str(form_raw.get("nova_senha", "")),
        "confirmacao_senha": str(form_raw.get("confirmacao_senha", "")),
        "encerrar_sessao": encerrar,
    }

    try:
        entrada = svc.AlterarSenhaEntrada(**bruto)
        svc.alterar_senha(db, entrada)
    except ValidationError as exc:
        erros = extrair_erros_pydantic(exc)
        if "_geral" in erros and "confirmacao_senha" not in erros:
            erros["confirmacao_senha"] = erros.pop("_geral")
        return resposta_erro_formulario(
            request,
            "config/_seguranca.html",
            {"form_senha": {"encerrar_sessao": encerrar}, "erros_senha": erros},
            mensagem_toast="Revise os campos da alteração de senha.",
        )
    except RegraNegocioError as exc:
        erros = {exc.campo or "_geral": exc.mensagem}
        return resposta_erro_formulario(
            request,
            "config/_seguranca.html",
            {"form_senha": {"encerrar_sessao": encerrar}, "erros_senha": erros},
            mensagem_toast=exc.mensagem,
        )

    if entrada.encerrar_sessao:
        request.session.clear()
        if eh_htmx(request):
            return Response(status_code=200, headers={"HX-Redirect": "/login"})
        return RedirectResponse(url="/login", status_code=303)

    resp = render(
        request,
        "config/_seguranca.html",
        {"form_senha": {"encerrar_sessao": False}, "erros_senha": {}},
    )
    return toast(resp, "Senha de acesso alterada com sucesso.")


@router.post("/backup")
def backup_manual(request: Request, db: Session = Depends(get_db)) -> Response:
    """Gera snapshot consistente manual na pasta backups/ e atualiza a listagem."""
    db_path, backups_dir = _resolver_caminhos(request, db)
    try:
        criado = svc.fazer_backup_manual(db_path, backups_dir)
    except RegraNegocioError as exc:
        resp = render(request, "config/_backups.html", _contexto_dados(request, db), status=422)
        return toast(resp, exc.mensagem, tipo="erro")

    resp = render(request, "config/_backups.html", _contexto_dados(request, db))
    return toast(resp, f"Backup manual criado: {criado['nome']}")


@router.get("/baixar-banco")
def baixar_banco(request: Request, db: Session = Depends(get_db)) -> Response:
    """Gera snapshot consistente temporário para download e remove o temporário ao concluir."""
    db_path, _ = _resolver_caminhos(request, db)
    arquivo, nome_arquivo = svc.criar_copia_download(db_path)
    return FileResponse(
        path=str(arquivo),
        filename=nome_arquivo,
        media_type="application/x-sqlite3",
        background=BackgroundTask(svc.limpar_copia_temporaria, arquivo),
    )
