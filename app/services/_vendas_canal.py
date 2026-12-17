"""Gestão de canal de venda, pedido externo e despesa automática de taxa de plataforma."""

from __future__ import annotations

from datetime import date

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db import transacao
from app.enums import CanalVenda, StatusDespesa, StatusParcela, StatusVenda, TipoDespesa, rotulo
from app.erros import RegraNegocioError
from app.models import CategoriaDespesa, Despesa, Fornecedor, Parcela, Venda
from app.services._validacao import limpar_texto
from app.services._vendas_aux import carregar_venda_completa, validar_conta
from app.util.datas import agora, formatar_pedido, hoje
from app.util.dinheiro import brl
from app.util.texto import normalizar

NOME_CATEGORIA_TAXA = "Taxas de Site / Gateway"

_FORNECEDOR_POR_CANAL: dict[str, str] = {
    CanalVenda.SITE.value: "Nuvemshop",
    CanalVenda.MARKETPLACE.value: "Marketplace",
}
_FORNECEDOR_TAXA_PADRAO = "Gateway de Pagamento"


def normalizar_canal(valor: str | CanalVenda | None) -> CanalVenda:
    if isinstance(valor, CanalVenda):
        return valor
    txt = str(valor or CanalVenda.PRESENCIAL.value).strip().upper()
    try:
        return CanalVenda(txt)
    except ValueError as exc:
        raise RegraNegocioError(f"Canal de venda inválido: {valor!r}.", campo="canal") from exc


def _normalizar_data_iso(valor: str | date | None) -> str:
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return hoje().isoformat()
    if isinstance(valor, date):
        return valor.isoformat()
    txt = str(valor).strip()[:10]
    try:
        return date.fromisoformat(txt).isoformat()
    except ValueError as exc:
        raise RegraNegocioError("Data informada é inválida.", campo="pago_em") from exc


def _garantir_categoria_taxa(db: Session) -> CategoriaDespesa:
    cat = db.execute(
        select(CategoriaDespesa).where(func.norm(CategoriaDespesa.nome) == normalizar(NOME_CATEGORIA_TAXA))
    ).scalar_one_or_none()
    if cat is not None:
        return cat
    cat = CategoriaDespesa(nome=NOME_CATEGORIA_TAXA, ativo=1)
    db.add(cat)
    db.flush()
    return cat


def _garantir_fornecedor_taxa(db: Session, canal: str) -> Fornecedor:
    nome = _FORNECEDOR_POR_CANAL.get(canal, _FORNECEDOR_TAXA_PADRAO)
    forn = db.execute(
        select(Fornecedor).where(func.norm(Fornecedor.nome) == normalizar(nome))
    ).scalar_one_or_none()
    if forn is not None:
        return forn
    forn = Fornecedor(nome=nome, tipo_contato="Plataforma / Gateway", ativo=1)
    db.add(forn)
    db.flush()
    return forn


def _montar_descricao_taxa(venda: Venda) -> str:
    canal_rot = rotulo(venda.canal, CanalVenda)
    cod_ped = formatar_pedido(venda.numero)
    if venda.pedido_externo:
        return f"Taxa {canal_rot} {venda.pedido_externo} ({cod_ped})"
    return f"Taxa {canal_rot} ({cod_ped})"


def remover_despesa_taxa(db: Session, venda: Venda) -> None:
    """Remove a despesa de taxa vinculada à venda (usado ao zerar taxa, cancelar ou excluir)."""
    if venda.taxa_despesa_id is None:
        return
    desp_id = venda.taxa_despesa_id
    venda.taxa_despesa_id = None
    db.flush()
    db.execute(delete(Despesa).where(Despesa.id == desp_id))
    db.flush()


def sincronizar_despesa_taxa(
    db: Session,
    venda: Venda,
    taxa_cent: int,
    *,
    data_pagamento: str | date | None = None,
    conta_id: int | None = None,
) -> Despesa | None:
    """Cria, atualiza ou remove a despesa de taxa vinculada à venda (dentro da transação ativa)."""
    if taxa_cent < 0:
        raise RegraNegocioError("A taxa da plataforma não pode ser negativa.", campo="taxa_cent")
    if taxa_cent > venda.total_cent:
        raise RegraNegocioError(
            f"A taxa ({brl(taxa_cent)}) não pode ser maior que o total do pedido ({brl(venda.total_cent)}).",
            campo="taxa_cent",
        )

    if taxa_cent == 0:
        remover_despesa_taxa(db, venda)
        return None

    data_iso = _normalizar_data_iso(data_pagamento or venda.data_venda[:10])
    conta_ok = validar_conta(db, conta_id)
    cat = _garantir_categoria_taxa(db)
    forn = _garantir_fornecedor_taxa(db, venda.canal)
    descricao = _montar_descricao_taxa(venda)

    desp = db.get(Despesa, venda.taxa_despesa_id) if venda.taxa_despesa_id else None
    if desp is None:
        desp = Despesa(
            tipo=TipoDespesa.UNICA.value,
            data_compra=data_iso,
            fornecedor_id=forn.id,
            categoria_id=cat.id,
            descricao=descricao,
            valor_cent=taxa_cent,
            forma_pagamento=venda.forma_pagamento,
            conta_id=conta_ok,
        )
        db.add(desp)
        db.flush()
        db.add(
            Parcela(
                despesa_id=desp.id,
                numero=1,
                total_parcelas=1,
                valor_cent=taxa_cent,
                vencimento=data_iso,
                forma_pagamento=venda.forma_pagamento,
                status=StatusParcela.PAGO.value,
                pago_em=data_iso,
                conta_id=conta_ok,
            )
        )
        venda.taxa_despesa_id = desp.id
        db.flush()
        return desp

    desp.data_compra = data_iso
    desp.fornecedor_id = forn.id
    desp.categoria_id = cat.id
    desp.descricao = descricao
    desp.valor_cent = taxa_cent
    desp.forma_pagamento = venda.forma_pagamento
    desp.conta_id = conta_ok
    desp.atualizado_em = agora()

    parcelas = list(
        db.execute(select(Parcela).where(Parcela.despesa_id == desp.id).order_by(Parcela.numero)).scalars()
    )
    if len(parcelas) == 1:
        p = parcelas[0]
        p.valor_cent = taxa_cent
        p.vencimento = data_iso
        p.forma_pagamento = venda.forma_pagamento
        p.status = StatusParcela.PAGO.value
        p.pago_em = data_iso
        p.conta_id = conta_ok
    else:
        db.execute(delete(Parcela).where(Parcela.despesa_id == desp.id))
        db.add(
            Parcela(
                despesa_id=desp.id,
                numero=1,
                total_parcelas=1,
                valor_cent=taxa_cent,
                vencimento=data_iso,
                forma_pagamento=venda.forma_pagamento,
                status=StatusParcela.PAGO.value,
                pago_em=data_iso,
                conta_id=conta_ok,
            )
        )
    db.flush()
    return desp


def vincular_canal_e_taxa(
    db: Session,
    venda_id: int,
    *,
    canal: str | CanalVenda,
    pedido_externo: str | None = None,
    taxa_cent: int = 0,
    quitar_pendentes: bool = False,
    pago_em: str | None = None,
    conta_id: int | None = None,
) -> tuple[Venda, int, Despesa | None]:
    """Vincula canal/pedido externo e taxa a uma venda existente, quitando pendentes se solicitado."""
    venda = carregar_venda_completa(db, venda_id)
    if venda.status == StatusVenda.CANCELADA.value:
        raise RegraNegocioError("Não é possível vincular canal ou taxa em uma venda cancelada.")

    canal_ok = normalizar_canal(canal)
    externo_ok = limpar_texto(pedido_externo)
    data_iso = _normalizar_data_iso(pago_em)
    conta_ok = validar_conta(db, conta_id)

    qtd_quitadas = 0
    with transacao(db):
        venda.canal = canal_ok.value
        venda.pedido_externo = externo_ok

        if quitar_pendentes:
            pendentes = [p for p in venda.parcelas if p.status == StatusParcela.PENDENTE.value]
            for parc in pendentes:
                parc.status = StatusParcela.PAGO.value
                parc.pago_em = data_iso
                parc.conta_id = conta_ok
            qtd_quitadas = len(pendentes)

        desp = sincronizar_despesa_taxa(
            db,
            venda,
            int(taxa_cent),
            data_pagamento=data_iso,
            conta_id=conta_ok,
        )
        venda.atualizado_em = agora()
        db.flush()

    db.expire_all()
    db.refresh(venda)
    desp_ref = db.get(Despesa, venda.taxa_despesa_id) if venda.taxa_despesa_id else None
    return venda, qtd_quitadas, desp_ref


def carregar_taxas_vendas(db: Session, vendas: list[Venda]) -> dict[int, int]:
    """Retorna mapa {venda_id: taxa_cent} em uma única consulta (sem N+1)."""
    desp_ids = {v.taxa_despesa_id for v in vendas if v.taxa_despesa_id is not None}
    if not desp_ids:
        return {}
    mapa_desp = {
        row.id: int(row.valor_cent or 0)
        for row in db.execute(
            select(Despesa.id, Despesa.valor_cent).where(
                Despesa.id.in_(desp_ids),
                Despesa.status == StatusDespesa.ATIVA.value,
            )
        ).all()
    }
    return {
        v.id: mapa_desp.get(v.taxa_despesa_id, 0)
        for v in vendas
        if v.taxa_despesa_id is not None
    }
