"""Testes de interface base, navegação do menu, vitrine de componentes e helpers web."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path

from fastapi import Request, Response
from fastapi.testclient import TestClient

import app.config
from app.enums import FormaPagamento, Genero
from app.web import (
    MENU_GRUPOS,
    fechar_modal,
    opcoes_select,
    render,
    resposta_erro_formulario,
)

_PADRAO_URL_EXTERNA = re.compile(r"""(?:src|href)\s*=\s*["']https?://""", re.IGNORECASE)


def _todas_urls_menu() -> list[str]:
    return [item["url"] for grupo in MENU_GRUPOS for item in grupo["itens"]]


def test_todos_itens_menu_abrem_sem_erro_e_sem_cdn(client_autenticado: TestClient) -> None:
    for url in _todas_urls_menu():
        resp = client_autenticado.get(url)
        assert resp.status_code == 200, f"Falha ao abrir {url}"
        assert 'class="lavie-nav-link ativo"' in resp.text, f"Item ativo ausente em {url}"
        assert 'aria-current="page"' in resp.text, f"aria-current ausente em {url}"
        assert "Em construção" not in resp.text, f"Tela ainda em construção em {url}"
        assert not _PADRAO_URL_EXTERNA.search(resp.text), f"URL externa encontrada em {url}"


def test_tela_login_sem_cdn_e_com_logo_e_rastro(client: TestClient) -> None:
    resp = client.get("/login")
    assert resp.status_code == 200
    assert "/static/img/logo.png" in resp.text
    assert "/static/js/login.js" in resp.text
    assert 'id="rastro-canvas"' in resp.text
    assert not _PADRAO_URL_EXTERNA.search(resp.text)


def test_componentes_dev_funciona_e_prod_retorna_404(
    client_autenticado: TestClient,
    monkeypatch,
) -> None:
    resp_dev = client_autenticado.get("/sistema/componentes")
    assert resp_dev.status_code == 200
    for trecho in (
        "badge-status-pago",
        "badge-status-pendente",
        "badge-status-parcial",
        "badge-status-atrasado",
        "badge-status-cancelado",
        "badge-status-entregue",
        "badge-status-a_entregar",
        "campoDinheiro(&#34;",
        "autocompleteCampo({ valorId: &#34;",
        "modal-confirmacao",
        'hx-trigger="revealed"',
    ):
        assert trecho in resp_dev.text, f"Componente ausente: {trecho}"

    settings_prod = replace(app.config.settings, modo="prod")
    monkeypatch.setattr(app.config, "settings", settings_prod)
    resp_prod = client_autenticado.get("/sistema/componentes")
    assert resp_prod.status_code == 404


def test_componentes_interacoes_htmx(client_autenticado: TestClient) -> None:
    # Toast via HX-Trigger
    r_toast = client_autenticado.post("/sistema/componentes/toast/sucesso")
    assert r_toast.status_code == 200
    payload_toast = json.loads(r_toast.headers["HX-Trigger"])
    assert payload_toast["mostrarToast"]["tipo"] == "sucesso"

    # Modal HTMX: erro 422 e sucesso fechando modal
    r_modal_erro = client_autenticado.post("/sistema/componentes/modal-demo", data={"apelido": ""})
    assert r_modal_erro.status_code == 422
    assert "Informe um nome de teste" in r_modal_erro.text

    r_modal_ok = client_autenticado.post("/sistema/componentes/modal-demo", data={"apelido": "Perfume"})
    assert r_modal_ok.status_code == 200
    payload_modal = json.loads(r_modal_ok.headers["HX-Trigger"])
    assert payload_modal["fecharModal"] is True
    assert "mostrarToast" in payload_modal

    # Formulário com campo de dinheiro BR e validação 422
    r_form_erro = client_autenticado.post(
        "/sistema/componentes/formulario",
        data={"nome": "", "valor": "0,00", "forma_pagamento": ""},
    )
    assert r_form_erro.status_code == 422
    assert "Informe o nome do item" in r_form_erro.text

    r_form_ok = client_autenticado.post(
        "/sistema/componentes/formulario",
        data={
            "nome": "Chanel 50ml",
            "valor": "1.234,56",
            "forma_pagamento": FormaPagamento.PIX.value,
            "genero": Genero.FEMININO.value,
        },
    )
    assert r_form_ok.status_code == 200
    assert "123456 centavos" in r_form_ok.text

    # Autocomplete com criação
    r_auto = client_autenticado.get("/sistema/componentes/autocomplete?q=NovoForn&permitir_criar=1")
    assert r_auto.status_code == 200
    assert 'Criar "NovoForn"' in r_auto.text


def test_helpers_web_render_parcial_fechar_modal_e_opcoes() -> None:
    req_normal = Request({"type": "http", "method": "GET", "path": "/", "headers": []})
    req_htmx = Request(
        {"type": "http", "method": "GET", "path": "/", "headers": [(b"hx-request", b"true")]}
    )

    resp_full = render(
        req_normal,
        "componentes/em_construcao.html",
        {"titulo_pagina": "Teste"},
        parcial="sistema/_demo_modal.html",
    )
    resp_part = render(
        req_htmx,
        "componentes/em_construcao.html",
        {"titulo_pagina": "Teste"},
        parcial="sistema/_demo_modal.html",
    )
    assert b"<!DOCTYPE html>" in resp_full.body
    assert b"<!DOCTYPE html>" not in resp_part.body

    resp_422 = resposta_erro_formulario(req_htmx, "sistema/_demo_modal.html", {"erro": "Obrigatório"})
    assert resp_422.status_code == 422

    resp_fechar = fechar_modal(Response(), mensagem="Fechado!", tipo="info")
    dados = json.loads(resp_fechar.headers["HX-Trigger"])
    assert dados["fecharModal"] is True
    assert dados["mostrarToast"] == {"mensagem": "Fechado!", "tipo": "info"}

    opcoes = opcoes_select(Genero)
    assert ("FEMININO", "Feminino") in opcoes


def test_limite_400_linhas_arquivos_projeto() -> None:
    raiz = Path(__file__).resolve().parent.parent
    pastas = (raiz / "app", raiz / "scripts", raiz / "tests")
    extensoes = {".py", ".pyw", ".html", ".css", ".js"}

    violacoes: list[str] = []
    alvos = [raiz / "launcher.pyw"]
    for pasta in pastas:
        alvos.extend(pasta.rglob("*"))

    for arquivo in alvos:
        if not arquivo.is_file() or arquivo.suffix not in extensoes:
            continue
        if "vendor" in arquivo.parts or "__pycache__" in arquivo.parts:
            continue
        linhas = len(arquivo.read_text(encoding="utf-8").splitlines())
        if linhas > 400:
            violacoes.append(f"{arquivo.relative_to(raiz)}: {linhas} linhas")

    assert not violacoes, f"Arquivos acima de 400 linhas: {violacoes}"
