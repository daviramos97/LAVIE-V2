"""Testes das rotas HTTP/HTMX dos Cadastros, rolagem infinita, 422 e autocomplete."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

_HEADERS_HTMX = {"HX-Request": "true"}


def test_rotas_listas_e_parciais_htmx(client_autenticado: TestClient) -> None:
    rotas = (
        "/produtos",
        "/estoque",
        "/clientes",
        "/vendedores",
        "/fornecedores",
        "/financeiro/contas",
        "/financeiro/cartoes",
        "/financeiro/categorias",
    )
    for rota in rotas:
        r_full = client_autenticado.get(rota)
        assert r_full.status_code == 200, rota
        assert "<!DOCTYPE html>" in r_full.text

        r_htmx = client_autenticado.get(rota, headers=_HEADERS_HTMX)
        assert r_htmx.status_code == 200, rota
        assert "<!DOCTYPE html>" not in r_htmx.text

    r_atalho = client_autenticado.get("/cadastros/financeiros", follow_redirects=False)
    assert r_atalho.status_code == 303
    assert r_atalho.headers["location"] == "/financeiro/contas"


def test_produtos_rotas_criar_422_rolagem_reajuste_e_busca(client_autenticado: TestClient) -> None:
    # Formulário inválido -> 422
    r_inv = client_autenticado.post("/produtos", data={"codigo": "", "nome": ""})
    assert r_inv.status_code == 422
    assert "Código é obrigatório" in r_inv.text

    # Cria 55 produtos para testar rolagem infinita (limite 50)
    for i in range(1, 56):
        r_ok = client_autenticado.post(
            "/produtos",
            data={
                "codigo": f"SKU-{i:03d}",
                "nome": f"Fragrância Especial {i:02d} 50ML",
                "genero": "FEMININO",
                "custo_cent": "20,00",
                "preco_cent": "100,00",
                "estoque_inicial": "5",
                "estoque_minimo": "3",
                "ativo": "1",
            },
        )
        assert r_ok.status_code == 200
        hx = json.loads(r_ok.headers["HX-Trigger"])
        assert hx["fecharModal"] is True
        assert hx["atualizarLista"] is True

    # Lista inicial tem gatilho de rolagem para offset=50
    r_lista = client_autenticado.get("/produtos")
    assert "/produtos/linhas?" in r_lista.text
    assert "offset=50" in r_lista.text

    # Próxima página retorna os 5 restantes sem novo sentinela
    r_pag2 = client_autenticado.get("/produtos/linhas?offset=50")
    assert r_pag2.status_code == 200
    assert "SKU-055" in r_pag2.text
    assert "offset=100" not in r_pag2.text

    # Reajuste em massa: prévia e aplicação
    r_previa = client_autenticado.post(
        "/produtos/reajuste/previa",
        data={"termo": "50ml", "apenas_ativos": "1", "tipo": "PERCENTUAL", "alvo": "PRECO", "valor": "10"},
    )
    assert r_previa.status_code == 200
    assert "R$ 110,00" in r_previa.text

    r_aplicar = client_autenticado.post(
        "/produtos/reajuste/aplicar",
        data={"termo": "50ml", "apenas_ativos": "1", "tipo": "PERCENTUAL", "alvo": "PRECO", "valor": "10"},
    )
    assert r_aplicar.status_code == 200

    # Autocomplete compartilhado (máx. 10, ignora acentos)
    r_busca = client_autenticado.get("/busca/produtos?q=fragrancia")
    assert r_busca.status_code == 200
    assert r_busca.text.count("data-autocomplete-opcao") == 10


def test_estoque_rotas_entrada_multilinha_e_ajuste_422(client_autenticado: TestClient) -> None:
    r_p = client_autenticado.post(
        "/produtos",
        data={
            "codigo": "EST-01",
            "nome": "Colônia Teste",
            "genero": "UNISSEX",
            "custo_cent": "10,00",
            "preco_cent": "50,00",
            "estoque_inicial": "0",
            "ativo": "1",
        },
    )
    assert r_p.status_code == 200

    # Descobre o ID pelo autocomplete
    r_auto = client_autenticado.get("/busca/produtos?q=EST-01")
    assert 'data-id="1"' in r_auto.text

    # Entrada com 2 linhas
    r_ent = client_autenticado.post(
        "/estoque/entrada",
        data={
            "produto_id": ["1", "1"],
            "produto_texto": ["Colônia Teste", "Colônia Teste"],
            "quantidade": ["10", "5"],
            "observacao": ["Lote 1", "Lote 2"],
        },
    )
    assert r_ent.status_code == 200

    # Ajuste sem observação retorna 422
    r_aj_inv = client_autenticado.post(
        "/estoque/ajuste",
        data={"produto_id": "1", "quantidade": "-2", "observacao": ""},
    )
    assert r_aj_inv.status_code == 422
    assert "Observação é obrigatório" in r_aj_inv.text

    # Ajuste válido
    r_aj_ok = client_autenticado.post(
        "/estoque/ajuste",
        data={"produto_id": "1", "quantidade": "-2", "observacao": "Amostra"},
    )
    assert r_aj_ok.status_code == 200

    assert client_autenticado.get("/estoque").status_code == 200
    r_est = client_autenticado.get("/estoque/linhas")
    assert "Lote 1" in r_est.text
    assert "Amostra" in r_est.text


def test_clientes_vendedores_fornecedores_e_autocomplete(client_autenticado: TestClient) -> None:
    # Cliente com CPF inválido -> 422
    r_cli_inv = client_autenticado.post(
        "/clientes",
        data={"nome": "João Teste", "cpf": "123.456.789-00"},
    )
    assert r_cli_inv.status_code == 422
    assert "CPF inválido" in r_cli_inv.text

    # Cliente válido
    r_cli_ok = client_autenticado.post(
        "/clientes",
        data={"nome": "João da Silva", "telefone": "(11) 99999-8888", "cpf": "529.982.247-25"},
    )
    assert r_cli_ok.status_code == 200

    # Verifica aviso de duplicado
    r_dup = client_autenticado.get("/clientes/verificar-duplicado?telefone=11999998888")
    assert r_dup.status_code == 200
    assert "Possível duplicado" in r_dup.text

    # Autocomplete de cliente sem acento
    r_b_cli = client_autenticado.get("/busca/clientes?q=joao")
    assert "João da Silva" in r_b_cli.text

    # Vendedor e Fornecedor + autocomplete
    assert (
        client_autenticado.post(
            "/vendedores", data={"nome": "Ângela", "percentual_comissao": "30", "ativo": "1"}
        ).status_code
        == 200
    )
    assert "Ângela" in client_autenticado.get("/busca/vendedores?q=angela").text

    assert (
        client_autenticado.post(
            "/fornecedores", data={"nome": "Vidraçaria São José", "ativo": "1"}
        ).status_code
        == 200
    )
    r_b_forn = client_autenticado.get("/busca/fornecedores?q=sao%20jose&permitir_criar=1")
    assert "Vidraçaria São José" in r_b_forn.text
    assert 'Criar "sao jose"' in r_b_forn.text

    # Contas, cartões e categorias
    assert (
        client_autenticado.post(
            "/financeiro/contas",
            data={"nome": "Caixa Principal", "saldo_inicial_cent": "500,00", "ativo": "1"},
        ).status_code
        == 200
    )
    assert (
        client_autenticado.post(
            "/financeiro/cartoes",
            data={"nome": "Cartão Loja", "dia_fechamento": "25", "dia_vencimento": "5", "ativo": "1"},
        ).status_code
        == 200
    )
    assert (
        client_autenticado.post(
            "/financeiro/categorias",
            data={"nome": "Frascos Especiais", "ativo": "1"},
        ).status_code
        == 200
    )
    # Categoria duplicada -> 422
    assert (
        client_autenticado.post(
            "/financeiro/categorias",
            data={"nome": "frascos especiais", "ativo": "1"},
        ).status_code
        == 422
    )
