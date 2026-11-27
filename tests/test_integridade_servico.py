"""Testes do serviço, CLI e tela de Integridade do Banco (/sistema/integridade)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.services.integridade import ler_logs_recentes, verificar_integridade
from scripts import verificar_integridade as cli_integridade


def _inserir_produto_e_venda_base(caminho: Path) -> tuple[int, int, int]:
    """Insere produto, fornecedor, venda válida e despesa válida via SQL direto."""
    conn = sqlite3.connect(caminho)
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        cur = conn.execute(
            "INSERT INTO produtos (codigo, nome, custo_cent, preco_cent) VALUES ('P1', 'Perfume 1', 2000, 5000)"
        )
        prod_id = int(cur.lastrowid)
        conn.execute(
            "INSERT INTO movimentos_estoque (produto_id, quantidade, motivo) VALUES (?, 5, 'SALDO_INICIAL')",
            (prod_id,),
        )
        cur_f = conn.execute("INSERT INTO fornecedores (nome) VALUES ('Fornecedor Teste')")
        forn_id = int(cur_f.lastrowid)

        cur_v = conn.execute(
            "INSERT INTO vendas (numero, data_venda, subtotal_cent, desconto_cent, frete_cent, total_cent, forma_pagamento) "
            "VALUES (1, '2026-11-20 10:00:00', 5000, 0, 0, 5000, 'PIX')"
        )
        venda_id = int(cur_v.lastrowid)
        conn.execute(
            "INSERT INTO parcelas (venda_id, numero, total_parcelas, valor_cent, vencimento, forma_pagamento, status, pago_em) "
            "VALUES (?, 1, 1, 5000, '2026-11-20', 'PIX', 'PAGO', '2026-11-20')",
            (venda_id,),
        )
        conn.execute("UPDATE config SET valor = '2' WHERE chave = 'proximo_numero_pedido'")

        cur_d = conn.execute(
            "INSERT INTO despesas (tipo, data_compra, fornecedor_id, valor_cent, forma_pagamento) "
            "VALUES ('UNICA', '2026-11-20', ?, 1500, 'PIX')",
            (forn_id,),
        )
        desp_id = int(cur_d.lastrowid)
        conn.execute(
            "INSERT INTO parcelas (despesa_id, numero, total_parcelas, valor_cent, vencimento, forma_pagamento, status) "
            "VALUES (?, 1, 1, 1500, '2026-11-25', 'PIX', 'PENDENTE')",
            (desp_id,),
        )
        conn.commit()
        return prod_id, venda_id, desp_id
    finally:
        conn.close()


def _item(rel, codigo: str):
    return next(v for v in rel.verificacoes if v.codigo == codigo)


def test_integridade_banco_saudavel_e_cli_exit_0(db_path: Path) -> None:
    _inserir_produto_e_venda_base(db_path)
    rel = verificar_integridade(db_path)

    assert rel.ok is True
    assert rel.total_falhas == 0
    assert len(rel.verificacoes) == 7
    assert rel.versao_schema >= 2
    assert rel.tamanho_bytes > 0
    cont_mapa = {c["tabela"]: c["quantidade"] for c in rel.contagens}
    assert cont_mapa["produtos"] == 1
    assert cont_mapa["vendas"] == 1
    assert cont_mapa["despesas"] == 1

    assert cli_integridade.main(["--banco", str(db_path)]) == 0


def test_integridade_detecta_todas_as_violacoes_e_cli_exit_1(db_path: Path) -> None:
    prod_id, venda_id, desp_id = _inserir_produto_e_venda_base(db_path)

    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys=OFF")
    try:
        # 1. Divergência de cache de estoque
        conn.execute("UPDATE produtos SET estoque = 99 WHERE id = ?", (prod_id,))
        # 2. Soma de parcelas da venda diferente do total
        conn.execute("UPDATE parcelas SET valor_cent = 4000 WHERE venda_id = ?", (venda_id,))
        # 3. Despesa sem parcela
        conn.execute("DELETE FROM parcelas WHERE despesa_id = ?", (desp_id,))
        # 4. Parcela CANCELADO em venda ATIVA
        conn.execute(
            "INSERT INTO parcelas (venda_id, numero, total_parcelas, valor_cent, vencimento, forma_pagamento, status) "
            "VALUES (?, 2, 2, 1000, '2026-12-20', 'PIX', 'CANCELADO')",
            (venda_id,),
        )
        # 5. proximo_numero_pedido <= MAX(vendas.numero)
        conn.execute("UPDATE config SET valor = '1' WHERE chave = 'proximo_numero_pedido'")
        # 6. FK órfã (venda apontando para cliente inexistente)
        conn.execute("UPDATE vendas SET cliente_id = 999999 WHERE id = ?", (venda_id,))
        conn.commit()
    finally:
        conn.close()

    rel = verificar_integridade(db_path)
    assert rel.ok is False
    assert _item(rel, "integrity_check").ok is True
    assert _item(rel, "foreign_key_check").ok is False
    assert _item(rel, "estoque_produtos").ok is False
    assert _item(rel, "parcelas_despesas").ok is False
    assert _item(rel, "consistencia_cancelamento").ok is False
    assert _item(rel, "proximo_numero_pedido").ok is False

    # Soma de parcelas da venda (4000+1000=5000); vamos testar também divergência explícita
    conn2 = sqlite3.connect(db_path)
    try:
        conn2.execute("UPDATE parcelas SET valor_cent = 3000 WHERE venda_id = ? AND numero = 1", (venda_id,))
        conn2.commit()
    finally:
        conn2.close()

    rel2 = verificar_integridade(db_path)
    assert _item(rel2, "parcelas_vendas").ok is False
    assert cli_integridade.main(["--banco", str(db_path)]) == 1
    assert cli_integridade.main(["--banco", str(db_path.parent / "inexistente.db")]) == 1


def test_ler_logs_recentes_limita_50_linhas(tmp_path: Path) -> None:
    inexistente = ler_logs_recentes(tmp_path / "sem.log", linhas=50)
    assert inexistente["existe"] is False

    arq = tmp_path / "lavie.log"
    arq.write_text("\n".join(f"Linha {i}" for i in range(1, 81)), encoding="utf-8")
    res = ler_logs_recentes(arq, linhas=50)
    assert res["existe"] is True
    assert res["quantidade"] == 50
    assert res["linhas"][0] == "Linha 31"
    assert res["linhas"][-1] == "Linha 80"


def test_rota_sistema_integridade_completa_e_htmx(
    client_autenticado: TestClient,
    tmp_path: Path,
) -> None:
    log_teste = tmp_path / "lavie_teste.log"
    log_teste.write_text("2026-11-27 03:00:00 [INFO] app.main: Teste log\n", encoding="utf-8")
    app.state.log_path = log_teste
    try:
        resp = client_autenticado.get("/sistema/integridade")
        assert resp.status_code == 200
        assert "Banco de dados 100% íntegro" in resp.text
        assert "Teste log" in resp.text
        assert "Em construção" not in resp.text

        resp_htmx = client_autenticado.get(
            "/sistema/integridade?executar=1",
            headers={"HX-Request": "true"},
        )
        assert resp_htmx.status_code == 200
        assert "<!DOCTYPE html>" not in resp_htmx.text
        payload = json.loads(resp_htmx.headers["HX-Trigger"])
        assert payload["mostrarToast"]["tipo"] == "sucesso"
    finally:
        if hasattr(app.state, "log_path"):
            delattr(app.state, "log_path")
