"""Testes dos services de Clientes, Vendedores, Fornecedores, Contas, Cartões e Categorias."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.enums import FormaPagamento, StatusParcela, StatusVenda, TipoDespesa
from app.erros import RegraNegocioError
from app.models import CustoFixo, Despesa, Parcela, Venda
from app.services import cartoes as svc_cartoes
from app.services import categorias as svc_categorias
from app.services import clientes as svc_clientes
from app.services import contas as svc_contas
from app.services import fornecedores as svc_fornecedores
from app.services import vendedores as svc_vendedores
from app.util.datas import competencia, hoje

CPF_VALIDO = "52998224725"


def _lancar_venda(
    db: Session,
    *,
    numero: int,
    data_venda: str,
    total_cent: int,
    cliente_id: int | None = None,
    vendedor_id: int | None = None,
    paga: bool = True,
) -> Venda:
    venda = Venda(
        numero=numero,
        data_venda=data_venda,
        cliente_id=cliente_id,
        vendedor_id=vendedor_id,
        subtotal_cent=total_cent,
        desconto_cent=0,
        frete_cent=0,
        total_cent=total_cent,
        forma_pagamento=FormaPagamento.PIX.value,
        status=StatusVenda.ATIVA.value,
    )
    db.add(venda)
    db.flush()
    db.add(
        Parcela(
            venda_id=venda.id,
            numero=1,
            total_parcelas=1,
            valor_cent=total_cent,
            vencimento=data_venda[:10],
            forma_pagamento=FormaPagamento.PIX.value,
            status=StatusParcela.PAGO.value if paga else StatusParcela.PENDENTE.value,
            pago_em=data_venda[:10] if paga else None,
        )
    )
    db.commit()
    return venda


def test_clientes_validacao_busca_sem_acentos_agregados_e_fk(db: Session) -> None:
    # CPF inválido rejeitado
    with pytest.raises(ValidationError):
        svc_clientes.ClienteEntrada(nome="João", cpf="111.111.111-11")

    c1 = svc_clientes.criar(
        db,
        svc_clientes.ClienteEntrada(
            nome="João da Conceição",
            telefone="(11) 98765-4321",
            cpf="529.982.247-25",
            cep="01310-100",
            cidade="São Paulo",
            estado="sp",
        ),
    )
    assert c1.telefone == "11987654321"
    assert c1.cpf == CPF_VALIDO
    assert c1.estado == "SP"

    # Aviso de possível duplicado (não bloqueia)
    dups = svc_clientes.buscar_possiveis_duplicados(db, telefone="(11) 98765-4321")
    assert [d.id for d in dups] == [c1.id]

    # Vendas para validar agregados SQL e detalhe
    _lancar_venda(db, numero=201, data_venda="2026-10-01 10:00:00", total_cent=10000, cliente_id=c1.id)
    _lancar_venda(db, numero=202, data_venda="2026-10-11 10:00:00", total_cent=20000, cliente_id=c1.id)

    # Busca ignora acentos: "joao" encontra "João da Conceição"
    itens, total = svc_clientes.listar(db, svc_clientes.ClientesFiltro(q="joao"))
    assert total == 1
    assert itens[0]["qtd_pedidos"] == 2
    assert itens[0]["total_gasto_cent"] == 30000
    assert itens[0]["ultima_compra"] == "2026-10-11 10:00:00"

    # Detalhe com ticket médio e frequência
    det = svc_clientes.obter_detalhe(db, c1.id)
    assert det["ticket_medio_cent"] == 15000
    assert det["frequencia"] == "A cada 10 dias"

    # Múltiplas compras no mesmo dia não devem reduzir artificialmente o intervalo médio
    assert svc_clientes._calcular_frequencia([]) == "Sem compras"
    assert svc_clientes._calcular_frequencia(["2026-10-01"]) == "1 compra"
    assert svc_clientes._calcular_frequencia(["2026-10-01", "2026-10-01"]) == "2 compras (mesmo dia)"
    assert svc_clientes._calcular_frequencia(["2026-10-01", "2026-10-01", "2026-10-02"]) == "A cada 1 dia"
    assert (
        svc_clientes._calcular_frequencia(
            ["2025-02-23", "2025-02-23", "2025-02-23", "2025-03-24"]
        )
        == "A cada 29 dias"
    )
    assert (
        svc_clientes._calcular_frequencia(
            ["2023-03-19", "2023-03-19", "2023-09-04", "2023-09-04"]
        )
        == "A cada 169 dias"
    )

    # Excluir bloqueado por vendas com mensagem amigável
    with pytest.raises(RegraNegocioError, match="Este cliente tem 2 vendas. Não é possível excluir."):
        svc_clientes.excluir(db, c1.id)


def test_vendedores_mes_atual_desativar_e_fk(db: Session) -> None:
    v = svc_vendedores.criar(
        db,
        svc_vendedores.VendedorEntrada(nome="Érica Vendas", percentual_comissao="31,25"),  # type: ignore[arg-type]
    )
    assert v.percentual_comissao == 31.25

    with pytest.raises(RegraNegocioError, match="Já existe um vendedor"):
        svc_vendedores.criar(db, svc_vendedores.VendedorEntrada(nome="érica vendas"))

    comp_atual = competencia(hoje())
    _lancar_venda(
        db, numero=301, data_venda=f"{comp_atual}-05 12:00:00", total_cent=15000, vendedor_id=v.id
    )
    _lancar_venda(
        db, numero=302, data_venda="2025-01-05 12:00:00", total_cent=99000, vendedor_id=v.id
    )

    itens, total = svc_vendedores.listar(db, svc_vendedores.VendedoresFiltro(q="erica"))
    assert total == 1
    assert itens[0]["vendas_mes_qtd"] == 1
    assert itens[0]["vendas_mes_cent"] == 15000

    with pytest.raises(RegraNegocioError, match="2 vendas"):
        svc_vendedores.excluir(db, v.id)

    svc_vendedores.alternar_ativo(db, v.id)
    assert svc_vendedores.obter(db, v.id).ativo == 0


def test_fornecedores_agregados_despesas_e_bloqueios(db: Session) -> None:
    f_desp = svc_fornecedores.criar(db, svc_fornecedores.FornecedorEntrada(nome="Essência Única"))
    f_fixo = svc_fornecedores.criar(db, svc_fornecedores.FornecedorEntrada(nome="Aluguel Sala"))
    f_livre = svc_fornecedores.criar(db, svc_fornecedores.FornecedorEntrada(nome="Fornecedor Livre"))

    db.add(
        Despesa(
            tipo=TipoDespesa.UNICA.value,
            data_compra="2026-11-01",
            fornecedor_id=f_desp.id,
            descricao="Compra essências",
            valor_cent=45000,
            forma_pagamento=FormaPagamento.PIX.value,
        )
    )
    db.add(
        CustoFixo(
            fornecedor_id=f_fixo.id,
            descricao="Aluguel",
            valor_cent=120000,
            dia_vencimento=5,
            forma_pagamento=FormaPagamento.BOLETO.value,
            inicio="2026-01",
        )
    )
    db.commit()

    itens, total = svc_fornecedores.listar(db, svc_fornecedores.FornecedoresFiltro(q="essencia"))
    assert total == 1
    assert itens[0]["qtd_despesas"] == 1
    assert itens[0]["total_comprado_cent"] == 45000

    with pytest.raises(RegraNegocioError, match="1 despesa"):
        svc_fornecedores.excluir(db, f_desp.id)
    with pytest.raises(RegraNegocioError, match="1 custo fixo"):
        svc_fornecedores.excluir(db, f_fixo.id)

    svc_fornecedores.excluir(db, f_livre.id)


def test_contas_cartoes_e_categorias_crud_e_vinculos(db: Session) -> None:
    conta = svc_contas.criar(
        db,
        svc_contas.ContaBancariaEntrada(
            nome="Nubank PJ",
            banco="Nubank",
            titular="La Vie",
            saldo_inicial_cent="-150,25",  # type: ignore[arg-type]
            saldo_inicial_em="2026-01-01",
        ),
    )
    assert conta.saldo_inicial_cent == -15025

    cartao = svc_cartoes.criar(
        db,
        svc_cartoes.CartaoCreditoEntrada(
            nome="Nubank Black",
            banco="Nubank",
            dia_fechamento=28,
            dia_vencimento=5,
            conta_pagamento_id=conta.id,
        ),
    )
    assert cartao.dia_fechamento == 28
    assert cartao.conta_pagamento_id == conta.id

    # Conta vinculada a cartão não pode ser excluída
    with pytest.raises(RegraNegocioError, match="vínculo"):
        svc_contas.excluir(db, conta.id)

    # Dia inválido no cartão
    with pytest.raises(ValidationError):
        svc_cartoes.CartaoCreditoEntrada(nome="Inválido", dia_fechamento=35)

    cat = svc_categorias.criar(db, svc_categorias.CategoriaDespesaEntrada(nome="Embalagens Especiais"))
    with pytest.raises(RegraNegocioError, match="Já existe uma categoria"):
        svc_categorias.criar(db, svc_categorias.CategoriaDespesaEntrada(nome="embalagens especiais"))

    svc_categorias.alternar_ativo(db, cat.id)
    assert svc_categorias.obter(db, cat.id).ativo == 0
    svc_categorias.excluir(db, cat.id)
