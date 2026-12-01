"""Testes de persistência do último filtro selecionado no Dashboard."""

from __future__ import annotations

import json
import re

from fastapi.testclient import TestClient

from app.routes.dashboard import COOKIE_FILTROS_DASHBOARD
from app.services.auth import SENHA_INICIAL

_RE_JSON_GRAFICOS = re.compile(
    r'<script id="dashboard-graficos-dados" type="application/json">(.*?)</script>',
    re.DOTALL,
)


def _extrair_payload(html: str) -> dict[str, object]:
    m = _RE_JSON_GRAFICOS.search(html)
    assert m is not None
    return json.loads(m.group(1))


def test_dashboard_persiste_ultimo_filtro_entre_telas_e_sessoes(
    client_autenticado: TestClient,
) -> None:
    # 1. Sem cookie, abre no padrão (mês atual / competência / vendas)
    r_inicial = client_autenticado.get("/")
    assert r_inicial.status_code == 200
    payload_ini = _extrair_payload(r_inicial.text)
    assert payload_ini["regime"] == "competencia"
    assert payload_ini["aba"] == "vendas"
    assert len(payload_ini["rotulos"]) <= 31

    # 2. Seleciona "Ano atual" + "Caixa" + aba "Resultado" via HTMX
    r_ano = client_autenticado.get(
        "/dashboard/conteudo?preset=ano_atual&regime=caixa&aba=resultado",
        headers={"HX-Request": "true"},
    )
    assert r_ano.status_code == 200
    assert COOKIE_FILTROS_DASHBOARD in client_autenticado.cookies

    # 3. Sai do dashboard para outra tela e volta para "/" sem query params
    assert client_autenticado.get("/pedidos").status_code == 200
    r_volta = client_autenticado.get("/")
    assert r_volta.status_code == 200
    payload_volta = _extrair_payload(r_volta.text)
    assert payload_volta["regime"] == "caixa"
    assert payload_volta["aba"] == "resultado"
    assert len(payload_volta["rotulos"]) == 12

    # 4. Sai do sistema e faz login novamente: preferência continua salva
    assert client_autenticado.get("/sair", follow_redirects=False).status_code == 303
    assert (
        client_autenticado.post(
            "/login", data={"senha": SENHA_INICIAL}, follow_redirects=False
        ).status_code
        == 303
    )
    r_pos_login = client_autenticado.get("/")
    assert r_pos_login.status_code == 200
    payload_pos = _extrair_payload(r_pos_login.text)
    assert payload_pos["regime"] == "caixa"
    assert payload_pos["aba"] == "resultado"
    assert len(payload_pos["rotulos"]) == 12

    # 5. Período personalizado salva início e fim e restaura ao voltar
    r_custom = client_autenticado.get(
        "/dashboard/conteudo?preset=personalizado&inicio=2026-01-15&fim=2026-06-30"
        "&regime=competencia&aba=vendas",
        headers={"HX-Request": "true"},
    )
    assert r_custom.status_code == 200
    r_volta_custom = client_autenticado.get("/")
    assert r_volta_custom.status_code == 200
    assert "15/01/2026 a 30/06/2026" in r_volta_custom.text
    assert "mostrarCustom: true" in r_volta_custom.text

    # 6. Voltar explicitamente para "Mês atual" sobrescreve o cookie
    r_mes = client_autenticado.get(
        "/dashboard/conteudo?preset=mes_atual&regime=competencia&aba=vendas",
        headers={"HX-Request": "true"},
    )
    assert r_mes.status_code == 200
    r_volta_mes = client_autenticado.get("/")
    assert r_volta_mes.status_code == 200
    payload_mes = _extrair_payload(r_volta_mes.text)
    assert payload_mes["regime"] == "competencia"
    assert payload_mes["aba"] == "vendas"
    assert len(payload_mes["rotulos"]) <= 31

    # 7. Cookie corrompido/inválido cai com segurança nos padrões
    client_autenticado.cookies.set(
        COOKIE_FILTROS_DASHBOARD, "preset=invalido&regime=foo&aba=bar"
    )
    r_corrompido = client_autenticado.get("/")
    assert r_corrompido.status_code == 200
    payload_corr = _extrair_payload(r_corrompido.text)
    assert payload_corr["regime"] == "competencia"
    assert payload_corr["aba"] == "vendas"


def test_dashboard_url_explicita_atualiza_filtro_salvo(
    client_autenticado: TestClient,
) -> None:
    r_pag = client_autenticado.get("/?preset=ano_atual&regime=competencia&aba=despesas")
    assert r_pag.status_code == 200

    r_volta = client_autenticado.get("/")
    assert r_volta.status_code == 200
    payload = _extrair_payload(r_volta.text)
    assert payload["regime"] == "competencia"
    assert payload["aba"] == "despesas"
    assert len(payload["rotulos"]) == 12
