"""Testes da migração do banco legado (v1 -> v2) e do serviço de autenticação."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from app.services.auth import SENHA_INICIAL, gerar_hash_senha, verificar_senha
from scripts.migrar_legado import main, migrar_banco

SCHEMA_LEGADO = """
CREATE TABLE produtos (
    id INTEGER PRIMARY KEY, codigo VARCHAR, nome_fragrancia VARCHAR, genero VARCHAR,
    custo_producao FLOAT, preco_venda FLOAT, quantidade_estoque INTEGER, inspiracao VARCHAR,
    ncm VARCHAR, cest VARCHAR, origem VARCHAR, csosn VARCHAR, pis_cofins_cst VARCHAR,
    cfop_padrao_interno VARCHAR, cfop_padrao_externo VARCHAR
);
CREATE TABLE historico_estoque (
    id INTEGER PRIMARY KEY, produto_id INTEGER, quantidade_adicionada INTEGER, data_hora DATETIME
);
CREATE TABLE clientes (
    id INTEGER PRIMARY KEY, nome VARCHAR, telefone VARCHAR, cep VARCHAR, data_nascimento VARCHAR,
    cpf VARCHAR, bairro VARCHAR, estado VARCHAR, endereco VARCHAR, data_cadastro DATETIME
);
CREATE TABLE fornecedores (
    id INTEGER PRIMARY KEY, nome VARCHAR, telefone VARCHAR, endereco VARCHAR,
    tipo_contato VARCHAR, observacoes VARCHAR
);
CREATE TABLE vendedores (
    id INTEGER PRIMARY KEY, nome VARCHAR, percentual_comissao FLOAT, cidade VARCHAR,
    telefone VARCHAR, cep VARCHAR, data_nascimento VARCHAR, cpf VARCHAR,
    bairro VARCHAR, estado VARCHAR, endereco VARCHAR, ativo BOOLEAN DEFAULT 1
);
CREATE TABLE contas_bancarias (
    id INTEGER PRIMARY KEY, titular VARCHAR NOT NULL, banco VARCHAR NOT NULL, chave_pix VARCHAR
);
CREATE TABLE cartoes_credito (
    id INTEGER PRIMARY KEY, titular VARCHAR NOT NULL, banco VARCHAR NOT NULL
);
CREATE TABLE custos_fixos (
    id INTEGER PRIMARY KEY, nome VARCHAR, valor FLOAT, dia_vencimento INTEGER,
    categoria VARCHAR, ativo BOOLEAN
);
CREATE TABLE despesas (
    id INTEGER PRIMARY KEY, fornecedor VARCHAR, valor FLOAT, forma_pagamento VARCHAR,
    data_compra DATETIME, data_pagamento DATETIME, descricao VARCHAR, categoria VARCHAR,
    status_pagamento VARCHAR, descricao_cartao VARCHAR, tipo_despesa VARCHAR,
    conta_id INTEGER, cartao_id INTEGER, parcela_atual INTEGER DEFAULT 1, total_parcelas INTEGER DEFAULT 1
);
CREATE TABLE vendas (
    id INTEGER PRIMARY KEY, numero_pedido VARCHAR, data_venda DATETIME,
    cliente_id INTEGER, cliente_nome_avulso VARCHAR, vendedor VARCHAR, valor_total FLOAT,
    forma_pagamento VARCHAR, status_pagamento VARCHAR, status_entrega VARCHAR,
    data_pagamento_real DATETIME, parcelas INTEGER, percentual_comissao FLOAT DEFAULT 31.25,
    comissao_processada BOOLEAN DEFAULT 0, valor_frete FLOAT DEFAULT 0.0, observacoes TEXT
);
CREATE TABLE venda_itens (
    id INTEGER PRIMARY KEY, venda_id INTEGER, produto_id INTEGER, quantidade INTEGER,
    preco_unitario FLOAT, desconto FLOAT, subtotal FLOAT
);
CREATE TABLE lancamentos_financeiros (
    id INTEGER PRIMARY KEY, tipo VARCHAR, descricao VARCHAR, valor FLOAT,
    data_vencimento DATETIME, data_pagamento DATETIME, status VARCHAR,
    referencia_venda_id INTEGER, referencia_despesa_id INTEGER
);
"""


@pytest.fixture()
def legado_db(tmp_path: Path) -> Path:
    """Cria um mini banco legado sintético cobrindo todas as peculiaridades conhecidas."""
    caminho = tmp_path / "legado.db"
    conn = sqlite3.connect(caminho)
    conn.executescript(SCHEMA_LEGADO)

    # Contas e cartões
    conn.execute("INSERT INTO contas_bancarias VALUES (1, 'Davi', 'Nubank', 'pix@lavie')")
    conn.execute("INSERT INTO cartoes_credito VALUES (1, 'Larissa', 'ITAÚ')")

    # Vendedores
    conn.executemany(
        "INSERT INTO vendedores VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (1, "  Raphael Barbeiro ", 30.0, "SG", "(21) 99999-0001", None, None, "111.222.333-44", None, "RJ", None, 1),
            (2, "Fernando", 31.25, "SG", None, None, None, None, None, None, None, 0),
            (3, "Davi Ramos", 0.0, "SG", None, None, None, None, None, None, None, 1),
        ],
    )

    # Fornecedores
    conn.execute("INSERT INTO fornecedores VALUES (1, 'NY Perfumes', '21999999999', 'Rua A', 'WhatsApp', NULL)")

    # Clientes (datas: válida BR, válida ISO, inválida)
    conn.executemany(
        "INSERT INTO clientes VALUES (?,?,?,?,?,?,?,?,?,?)",
        [
            (1, "Maria Silva", "(21) 98888-7777", "24400-000", "15/03/1990", "123.456.789-01", "Centro", "RJ", "Rua 1", "2024-01-10 12:30:45.123456"),
            (2, "João Souza", "21977776666", None, "1985-08-20", None, None, None, None, "2024-02-05 09:00:00"),
            (3, "Ana Invalida", None, None, "31/02/1999", None, None, None, None, "2024-03-01 10:00:00"),
        ],
    )

    # Produtos (códigos duplicados BLS25 x2, HIST x2, estoque negativo, gêneros)
    conn.executemany(
        "INSERT INTO produtos VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (1, "BLS25", "BLUE SKY 25ML", "Masculino", 15.5, 50.0, 10, "Insp A", "33030010", None, "0", "102", None, "5102", "6102"),
            (2, "BLS25", "BLACK SPEED 25ML", "Feminino", 16.0, 55.0, -2, None, None, None, None, None, None, None, None),
            (3, "HIST", "PERFUME ANTIGO 1", "Não informado", 10.0, 40.0, 5, None, None, None, None, None, None, None, None),
            (4, "HIST", "PERFUME ANTIGO 2", None, 12.0, 45.0, 0, None, None, None, None, None, None, None, None),
        ],
    )

    # Histórico de estoque (com zero ignorado, entrada, saída, não batendo com o saldo final)
    conn.executemany(
        "INSERT INTO historico_estoque VALUES (?,?,?,?)",
        [
            (1, 1, 8, "2025-01-01 10:00:00.555555"),
            (2, 1, -3, "2025-01-02 11:00:00"),
            (3, 1, 0, "2025-01-03 12:00:00"),
            (4, 2, -1, "2025-01-04 12:00:00"),
        ],
    )

    # Custos fixos
    conn.execute("INSERT INTO custos_fixos VALUES (1, 'MEI', 90.0, 10, 'Fixa', 1)")

    # Vendas cobrindo todas as peculiaridades
    conn.executemany(
        "INSERT INTO vendas VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            # 1: normal paga com desconto geral (subtotal 100 + frete 10 - total 95 => desc 15), comissao processada COM despesa
            (1, "PED-0010", "2025-04-10 14:20:30.999999", 1, None, "Raphael Barbeiro", 95.0, "Pix", "Pago", "Entregue", "2025-04-11 08:00:00", 1, 30.0, 1, 10.0, "Obs 1"),
            # 2: arredondamento (+0.10 acima de subtotal + frete => soma no frete), vendedor 'nan' com comissao_processada=1
            (2, "PED-0011", "2025-04-12 10:00:00", 2, None, "nan", 50.10, "", "Pago", "A entregar", None, 1, 31.25, 1, 0.0, None),
            # 3: cancelada (parcelas viram CANCELADO, pago_em NULL)
            (3, "PED-0012", "2025-05-01 16:00:00", None, "Balcão", "Fernando", 55.0, "Cartão", "Cancelado", "A entregar", None, 1, 31.25, 0, 0.0, None),
            # 4: parcelada parcial (2 lançamentos: 1 pago, 1 pendente), não-PED (HIST-0001 -> renumerado após 12 => 13)
            (4, "HIST-0001", "2025-06-05 09:00:00", 3, None, "Fernando", 80.0, "Parcelado", "Parcial", "A entregar", None, 2, 31.25, 1, 0.0, None),
            # 5: Shopee, comissao 0%, processada sem despesa vinculada
            (5, "PED-0005", "2024-11-20 18:00:00", 1, None, "Davi Ramos", 40.0, "Shopee", "Pendente", "A entregar", None, 1, 0.0, 1, 0.0, None),
        ],
    )

    conn.executemany(
        "INSERT INTO venda_itens VALUES (?,?,?,?,?,?,?)",
        [
            (1, 1, 1, 2, 50.0, 0.0, 100.0),
            (2, 2, 1, 1, 50.0, 0.0, 50.0),
            (3, 3, 2, 1, 55.0, 0.0, 55.0),
            (4, 4, 3, 2, 40.0, 0.0, 80.0),
            (5, 5, 3, 1, 40.0, 0.0, 40.0),
        ],
    )

    conn.executemany(
        "INSERT INTO lancamentos_financeiros VALUES (?,?,?,?,?,?,?,?,?)",
        [
            # Venda 1 (pago sem data_pagamento -> cai para data_pagamento_real da venda)
            (1, "Receita", "Venda 1", 95.0, "2025-04-10 00:00:00", None, "Pago", 1, None),
            # Venda 2 (pago com data_pagamento)
            (2, "Receita", "Venda 2", 50.10, "2025-04-12 00:00:00", "2025-04-12 10:05:00", "Pago", 2, None),
            # Venda 3 (cancelada)
            (3, "Receita", "Venda 3", 55.0, "2025-05-01 00:00:00", None, "Cancelado", 3, None),
            # Venda 4 (parcial: 2 parcelas)
            (4, "Receita", "Venda 4 1/2", 40.0, "2025-06-05 00:00:00", "2025-06-06 00:00:00", "Pago", 4, None),
            (5, "Receita", "Venda 4 2/2", 40.0, "2025-07-05 00:00:00", None, "Pendente", 4, None),
            # Venda 5 (pendente)
            (6, "Receita", "Venda 5", 40.0, "2024-11-25 00:00:00", None, "Pendente", 5, None),
        ],
    )

    # Despesas cobrindo todas as peculiaridades
    conn.executemany(
        "INSERT INTO despesas VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            # 1: fornecedor unificado ("Ny perfumes" -> "NY Perfumes"), categoria "Insumoms" -> "Insumos", parcelada com total_parcelas=1 mas 3 lançamentos
            (1, "Ny perfumes", 300.0, "Cartão Crédito", "2025-04-01 10:00:00", "2025-05-01 00:00:00", "Compra frascos", "Insumoms", "Pendente", None, "Parcelada", None, 1, 1, 1),
            # 2: comissão vinculada à venda 1 (Raphael 04/2025), valor histórico 21.875 -> 2188 centavos
            (2, "Raphael (Comissão)", 21.875, "PIX", "2025-04-30 23:59:59", "2025-04-30 23:59:59", "Comissão Raphael - 04/2025", "Comissões", "Pago", None, "Despesa única", 1, None, 1, 1),
            # 3: sem lançamento financeiro (cria 1 parcela), fornecedor novo criado automaticamente
            (3, "Fornecedor Novo X", 45.0, "Dinheiro", "2025-05-10 08:00:00", "2025-05-10 08:00:00", "Avulsa", "Outros", "Pago", None, "Despesa única", None, None, 1, 1),
            # 4 e 5: custo fixo MEI com competência duplicada (2025-05)
            (4, "MEI", 90.0, "Pix", "2025-05-01 09:00:00", "2025-05-10 00:00:00", "[Custo Fixo] Ref. 05/2025", "Fixa", "Pago", None, "Fixa (Mensal)", 1, None, 1, 1),
            (5, "MEI", 90.0, "Pix", "2025-05-02 09:00:00", "2025-05-10 00:00:00", "[Custo Fixo] Ref. 05/2025", "Fixa", "Pendente", None, "Fixa (Mensal)", None, None, 1, 1),
        ],
    )

    conn.executemany(
        "INSERT INTO lancamentos_financeiros VALUES (?,?,?,?,?,?,?,?,?)",
        [
            # Despesa 1: 3 parcelas (total_parcelas=1 na linha da despesa, mas 3 lançamentos)
            (10, "Despesa", "D1 1/3", 100.0, "2025-05-01 00:00:00", "2025-05-01 00:00:00", "Pago", None, 1),
            (11, "Despesa", "D1 2/3", 100.0, "2025-06-01 00:00:00", None, "Pendente", None, 1),
            (12, "Despesa", "D1 3/3", 100.0, "2025-07-01 00:00:00", None, "Pendente", None, 1),
            # Despesa 2: 21.875
            (13, "Despesa", "D2", 21.875, "2025-04-30 00:00:00", "2025-04-30 00:00:00", "Pago", None, 2),
            # Despesa 3: propositalmente SEM lançamento
            # Despesa 4 e 5
            (14, "Despesa", "D4", 90.0, "2025-05-10 00:00:00", "2025-05-10 00:00:00", "Pago", None, 4),
            (15, "Despesa", "D5", 90.0, "2025-05-10 00:00:00", None, "Pendente", None, 5),
        ],
    )

    conn.commit()
    conn.close()
    return caminho


def test_auth_scrypt_hash_e_verificacao() -> None:
    h1 = gerar_hash_senha(SENHA_INICIAL)
    h2 = gerar_hash_senha(SENHA_INICIAL)
    assert h1.startswith("scrypt$")
    assert h1 != h2  # salt aleatório
    assert verificar_senha(SENHA_INICIAL, h1) is True
    assert verificar_senha("errada", h1) is False
    assert verificar_senha("", h1) is False
    assert verificar_senha(SENHA_INICIAL, "invalido") is False


def test_migracao_completa_todas_peculiaridades(legado_db: Path, tmp_path: Path) -> None:
    destino = tmp_path / "saida" / "lavie.db"
    mapa_path = tmp_path / "mapa.json"
    mapa_path.write_text(
        json.dumps(
            {
                "fornecedores_unificar": {"Ny perfumes": "NY Perfumes"},
                "vendedores_nome": {"nan": None},
                "categorias_unificar": {"Insumoms": "Insumos"},
                "produtos_codigo": {"4": "HIST-CUSTOM"},
            }
        ),
        encoding="utf-8",
    )

    mtime_antes = legado_db.stat().st_mtime_ns
    verif, reg, relatorio = migrar_banco(legado_db, destino, caminho_mapa=mapa_path)

    assert verif.criticas_ok is True
    assert verif.falhas_criticas == []
    assert destino.exists()
    assert relatorio.exists()
    assert legado_db.stat().st_mtime_ns == mtime_antes

    conn = sqlite3.connect(destino)
    conn.row_factory = sqlite3.Row
    try:
        # Config: senha_hash válida + proximo_numero_pedido = 14 (HIST-0001 virou 13) + sync_seq=0
        cfg = dict(conn.execute("SELECT chave, valor FROM config").fetchall())
        assert cfg["proximo_numero_pedido"] == "14"
        assert cfg["sync_seq"] == "0"
        assert verificar_senha(SENHA_INICIAL, cfg["senha_hash"]) is True

        # Categorias: "Insumoms" unificada em "Insumos"
        cats = [r[0] for r in conn.execute("SELECT nome FROM categorias_despesa")]
        assert "Insumoms" not in cats
        assert "Insumos" in cats

        # Fornecedores: "Ny perfumes" não duplicou; "Fornecedor Novo X" e "MEI" criados; "Raphael (Comissão)" não criado
        forns = [r[0] for r in conn.execute("SELECT nome FROM fornecedores")]
        assert "NY Perfumes" in forns
        assert "Ny perfumes" not in forns
        assert "Fornecedor Novo X" in forns
        assert "MEI" in forns
        assert not any("Comissão" in f for f in forns)

        # Clientes: telefone/CPF só dígitos, datas BR/ISO convertidas e inválida movida para observacoes
        c1 = conn.execute("SELECT * FROM clientes WHERE id = 1").fetchone()
        assert c1["telefone"] == "21988887777"
        assert c1["cpf"] == "12345678901"
        assert c1["data_nascimento"] == "1990-03-15"
        assert c1["criado_em"] == "2024-01-10 12:30:45"

        c3 = conn.execute("SELECT * FROM clientes WHERE id = 3").fetchone()
        assert c3["data_nascimento"] is None
        assert "Nascimento (legado): 31/02/1999" in (c3["observacoes"] or "")

        # Contas e cartões
        assert conn.execute("SELECT nome FROM contas_bancarias WHERE id = 1").fetchone()[0] == "Nubank - Davi"
        cartao = conn.execute("SELECT * FROM cartoes_credito WHERE id = 1").fetchone()
        assert cartao["nome"] == "ITAÚ - Larissa"
        assert cartao["dia_fechamento"] is None and cartao["dia_vencimento"] is None

        # Produtos: códigos deduplicados + override mapa + estoque exato via triggers (incl. negativo)
        prods = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM produtos")}
        assert prods[1]["codigo"] == "BLS25" and prods[1]["estoque"] == 10 and prods[1]["cfop_interno"] == "5102"
        assert prods[2]["codigo"] == "BLS25-2" and prods[2]["estoque"] == -2 and prods[2]["genero"] == "FEMININO"
        assert prods[3]["codigo"] == "HIST" and prods[3]["estoque"] == 5 and prods[3]["genero"] == "NAO_INFORMADO"
        assert prods[4]["codigo"] == "HIST-CUSTOM" and prods[4]["estoque"] == 0
        # Zero no historico_estoque foi ignorado
        assert conn.execute("SELECT COUNT(*) FROM movimentos_estoque WHERE quantidade = 0").fetchone()[0] == 0

        # Vendas: desconto geral, frete ajustado (+10 cent), cancelada, renumerada, 'nan' -> NULL
        v1 = conn.execute("SELECT * FROM vendas WHERE id = 1").fetchone()
        assert v1["subtotal_cent"] == 10000 and v1["desconto_cent"] == 1500 and v1["frete_cent"] == 1000 and v1["total_cent"] == 9500
        assert v1["data_venda"] == "2025-04-10 14:20:30"
        assert v1["forma_pagamento"] == "PIX" and v1["status_entrega"] == "ENTREGUE" and v1["entregue_em"] == v1["data_venda"]

        # Parcela venda 1 pegou data_pagamento_real da venda (2025-04-11)
        p1 = conn.execute("SELECT * FROM parcelas WHERE venda_id = 1").fetchone()
        assert p1["status"] == "PAGO" and p1["pago_em"] == "2025-04-11"

        v2 = conn.execute("SELECT * FROM vendas WHERE id = 2").fetchone()
        assert v2["vendedor_id"] is None and v2["frete_cent"] == 10 and v2["desconto_cent"] == 0 and v2["forma_pagamento"] == "OUTROS"

        v3 = conn.execute("SELECT * FROM vendas WHERE id = 3").fetchone()
        assert v3["status"] == "CANCELADA" and v3["cancelada_em"] == v3["data_venda"]
        p3 = conn.execute("SELECT * FROM parcelas WHERE venda_id = 3").fetchone()
        assert p3["status"] == "CANCELADO" and p3["pago_em"] is None

        v4 = conn.execute("SELECT * FROM vendas WHERE id = 4").fetchone()
        assert v4["numero"] == 13 and v4["forma_pagamento"] == "A_PRAZO"
        assert conn.execute("SELECT status_pagamento FROM vw_situacao_venda WHERE venda_id = 4").fetchone()[0] == "PARCIAL"

        # Despesas: parcelada com 3 lançamentos, comissão 21.875->2188, sem lançamento cria 1 parcela, custo fixo duplicado
        assert conn.execute("SELECT COUNT(*) FROM parcelas WHERE despesa_id = 1").fetchone()[0] == 3
        assert conn.execute("SELECT status_pagamento FROM vw_situacao_despesa WHERE despesa_id = 1").fetchone()[0] == "PARCIAL"
        d2 = conn.execute("SELECT * FROM despesas WHERE id = 2").fetchone()
        assert d2["tipo"] == "COMISSAO" and d2["valor_cent"] == 2188 and d2["vendedor_id"] == 1 and d2["fornecedor_id"] is None and d2["competencia"] == "2025-04"
        assert conn.execute("SELECT COUNT(*) FROM parcelas WHERE despesa_id = 3").fetchone()[0] == 1
        d4 = conn.execute("SELECT * FROM despesas WHERE id = 4").fetchone()
        d5 = conn.execute("SELECT * FROM despesas WHERE id = 5").fetchone()
        assert d4["custo_fixo_id"] == 1 and d5["custo_fixo_id"] is None
        assert len(reg.custos_fixos_duplicados) == 1

        # Fechamentos de comissão: venda 1 ligada à despesa 2 (valor histórico 2188), venda 4 sem despesa (31.25% de 8000 = 2500)
        f_raph = conn.execute("SELECT * FROM fechamentos_comissao WHERE vendedor_id = 1 AND competencia = '2025-04'").fetchone()
        assert f_raph["despesa_id"] == 2 and f_raph["valor_cent"] == 2188
        assert conn.execute("SELECT fechamento_comissao_id FROM vendas WHERE id = 1").fetchone()[0] == f_raph["id"]

        f_fern = conn.execute("SELECT * FROM fechamentos_comissao WHERE vendedor_id = 2 AND competencia = '2025-06'").fetchone()
        assert f_fern["despesa_id"] is None and f_fern["valor_cent"] == 2500
        assert f_fern["observacao"] == "Legado — sem despesa vinculada"

        # Status divergente detectado (despesa 1 era Pendente no legado mas 1/3 parcela paga -> PARCIAL)
        assert any(d["despesa_id"] == 1 and d["derivado"] == "PARCIAL" for d in verif.divergencias_status_despesas)
    finally:
        conn.close()


def test_cli_exige_forcar_cria_bak_e_reexecucao_identica(legado_db: Path, tmp_path: Path) -> None:
    destino = tmp_path / "lavie.db"
    mapa = tmp_path / "mapa_auto.json"

    assert main(["--origem", str(legado_db), "--destino", str(destino), "--mapa", str(mapa)]) == 0
    assert mapa.exists()  # criado automaticamente

    # Sem --forcar deve falhar
    assert main(["--origem", str(legado_db), "--destino", str(destino), "--mapa", str(mapa)]) != 0

    def snapshot_dados(caminho: Path) -> dict[str, list[tuple]]:
        conn = sqlite3.connect(caminho)
        try:
            tabelas = [
                "categorias_despesa", "produtos", "clientes", "vendedores", "fornecedores",
                "contas_bancarias", "cartoes_credito", "custos_fixos", "despesas",
                "fechamentos_comissao", "vendas", "venda_itens", "parcelas",
            ]
            snap: dict[str, list[tuple]] = {}
            for tab in tabelas:
                cols = [r[1] for r in conn.execute(f"PRAGMA table_info({tab})") if r[1] != "criado_em"]
                snap[tab] = conn.execute(f"SELECT {', '.join(cols)} FROM {tab} ORDER BY id").fetchall()
            return snap
        finally:
            conn.close()

    snap1 = snapshot_dados(destino)

    # Com --forcar sobrescreve criando .bak e produz dados idênticos
    assert main(["--origem", str(legado_db), "--destino", str(destino), "--mapa", str(mapa), "--forcar"]) == 0
    assert Path(f"{destino}.bak").exists()
    assert snapshot_dados(destino) == snap1


def test_falha_critica_aborta_e_nao_cria_destino(legado_db: Path, tmp_path: Path) -> None:
    destino = tmp_path / "nao_deve_existir.db"
    mapa = tmp_path / "mapa.json"

    def corromper_parcela(conn: sqlite3.Connection) -> None:
        conn.execute("UPDATE parcelas SET valor_cent = valor_cent + 100 WHERE venda_id = 1")

    verif, _, relatorio = migrar_banco(
        legado_db, destino, caminho_mapa=mapa, hook_pos_carga=corromper_parcela
    )
    assert verif.criticas_ok is False
    assert verif.falhas_criticas
    assert not destino.exists()
    assert relatorio.exists()
