"""Testes da rota /saude e utilitários web básicos."""

from __future__ import annotations

import json

from fastapi import Response
from fastapi.testclient import TestClient

from app.web import templates, toast


def test_saude_retorna_200(client: TestClient) -> None:
    resp = client.get("/saude")
    assert resp.status_code == 200

    dados = resp.json()
    assert dados["ok"] is True
    assert dados["versao_schema"] >= 1
    assert dados["banco"].endswith("lavie_teste.db")
    assert isinstance(dados["modo"], str)


def test_filtros_jinja_registrados() -> None:
    for filtro in ("brl", "data", "data_hora", "pedido", "rotulo"):
        assert filtro in templates.env.filters


def test_toast_header_hx_trigger() -> None:
    resposta = Response()
    toast(resposta, "Salvo com sucesso!", tipo="sucesso")
    payload = json.loads(resposta.headers["HX-Trigger"])
    assert payload["mostrarToast"] == {"mensagem": "Salvo com sucesso!", "tipo": "sucesso"}
