"""Testes do motor de sincronização Google Drive, trava e SyncManager (Parte 10)."""

from __future__ import annotations

import os
import sqlite3
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db import criar_engine, transacao
from app.enums import FormaPagamento, TipoDespesa
from app.migrar import aplicar_migracoes
from app.models import Despesa, Fornecedor, Produto, Venda
from app.sync import (
    EstadoSync,
    StatusInicio,
    SyncManager,
    adquirir_trava,
    baixar_do_drive,
    enviar_para_drive,
    gerar_snapshot_consistente,
    ler_sync_seq,
    ler_trava,
    liberar_trava,
    resolver_conflito,
    rotacionar_backups_diarios,
    verificar_trava,
)
from app.util.datas import FUSO_BRASILIA


def _abrir_sessao(caminho: Path) -> tuple[Session, object]:
    eng = criar_engine(caminho)
    Sessao = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    return Sessao(), eng


def test_gerar_snapshot_consistente_wal_para_delete(tmp_path: Path) -> None:
    origem = tmp_path / "origem_wal.db"
    aplicar_migracoes(origem)

    sessao, eng = _abrir_sessao(origem)
    try:
        with transacao(sessao):
            sessao.add(Produto(codigo="SNAP-01", nome="Perfume WAL", preco_cent=12000))
        # Mantém conexão WAL ativa enquanto gera o snapshot
        destino = tmp_path / "drive" / "lavie.db"
        gerar_snapshot_consistente(origem, destino)
    finally:
        sessao.close()
        eng.dispose()

    assert destino.is_file()
    assert not Path(f"{destino}-wal").exists()
    assert not Path(f"{destino}-shm").exists()

    conn = sqlite3.connect(destino)
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].upper() == "DELETE"
        assert conn.execute("PRAGMA quick_check").fetchall() == [("ok",)]
        assert conn.execute("SELECT nome FROM produtos WHERE codigo = 'SNAP-01'").fetchone() == ("Perfume WAL",)
    finally:
        conn.close()


def test_fluxo_completo_dois_pcs_venda_e_despesa(tmp_path: Path) -> None:
    drive_dir = tmp_path / "drive"
    drive_dir.mkdir()
    pc_a = tmp_path / "pc_a" / "lavie.db"
    pc_b = tmp_path / "pc_b" / "lavie.db"

    # Base inicial no Drive com sync_seq = 1
    aplicar_migracoes(pc_a)
    envio_base = enviar_para_drive(pc_a, drive_dir, maquina="PC-A")
    assert envio_base["ok"] is True
    assert envio_base["sync_seq"] == 1
    assert ler_sync_seq(drive_dir / "lavie.db") == 1

    # PC B faz primeiro download (sync_seq 1)
    res_b0 = baixar_do_drive(drive_dir, pc_b)
    assert res_b0 == StatusInicio.BAIXADO
    assert ler_sync_seq(pc_b) == 1
    assert baixar_do_drive(drive_dir, pc_b) == StatusInicio.ATUALIZADO

    # PC A registra uma venda e envia (sync_seq 1 -> 2)
    sa, eng_a = _abrir_sessao(pc_a)
    try:
        with transacao(sa):
            sa.add(
                Venda(
                    numero=501,
                    data_venda="2026-11-27 10:00:00",
                    subtotal_cent=15000,
                    desconto_cent=0,
                    frete_cent=0,
                    total_cent=15000,
                    forma_pagamento=FormaPagamento.PIX.value,
                )
            )
    finally:
        sa.close()
        eng_a.dispose()

    envio_a = enviar_para_drive(pc_a, drive_dir, maquina="PC-A")
    assert envio_a["ok"] is True
    assert envio_a["sync_seq"] == 2

    # PC B baixa (criando backup local) e enxerga a venda 501
    res_b1 = baixar_do_drive(drive_dir, pc_b)
    assert res_b1 == StatusInicio.BAIXADO
    assert res_b1.backup_local is not None and res_b1.backup_local.is_file()
    sb, eng_b = _abrir_sessao(pc_b)
    try:
        venda_b = sb.scalar(select(Venda).where(Venda.numero == 501))
        assert venda_b is not None and venda_b.total_cent == 15000

        # PC B cria fornecedor + despesa e envia (sync_seq 2 -> 3)
        with transacao(sb):
            forn = Fornecedor(nome="Fornecedor Sync B")
            sb.add(forn)
            sb.flush()
            sb.add(
                Despesa(
                    tipo=TipoDespesa.UNICA.value,
                    data_compra="2026-11-27",
                    fornecedor_id=forn.id,
                    descricao="Compra de frascos PC-B",
                    valor_cent=8900,
                    forma_pagamento=FormaPagamento.PIX.value,
                )
            )
    finally:
        sb.close()
        eng_b.dispose()

    envio_b = enviar_para_drive(pc_b, drive_dir, maquina="PC-B")
    assert envio_b["ok"] is True
    assert envio_b["sync_seq"] == 3

    # PC A baixa e enxerga a despesa criada no PC B
    res_a1 = baixar_do_drive(drive_dir, pc_a)
    assert res_a1 == StatusInicio.BAIXADO
    sa2, eng_a2 = _abrir_sessao(pc_a)
    try:
        desp = sa2.scalar(select(Despesa).where(Despesa.descricao == "Compra de frascos PC-B"))
        assert desp is not None and desp.valor_cent == 8900
    finally:
        sa2.close()
        eng_a2.dispose()


def test_conflito_local_mais_novo_nao_sobrescreve_e_salva_descartada(tmp_path: Path) -> None:
    drive_dir = tmp_path / "drive"
    drive_dir.mkdir()
    local_db = tmp_path / "local" / "lavie.db"
    aplicar_migracoes(local_db)

    enviar_para_drive(local_db, drive_dir, maquina="PC-CASA")
    assert ler_sync_seq(drive_dir / "lavie.db") == 1

    # Simula trabalho local mais novo (sync_seq = 4) que não chegou ao Drive
    conn = sqlite3.connect(local_db)
    try:
        conn.execute("UPDATE config SET valor = '4' WHERE chave = 'sync_seq'")
        conn.execute(
            "INSERT INTO config (chave, valor) VALUES ('sync_ultima_maquina', 'PC-LOJA') "
            "ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor"
        )
        conn.execute(
            "INSERT INTO produtos (codigo, nome, preco_cent) VALUES ('CONF-1', 'So Local', 9900)"
        )
        conn.commit()
    finally:
        conn.close()

    res = baixar_do_drive(drive_dir, local_db)
    assert res == StatusInicio.CONFLITO_LOCAL_MAIS_NOVO
    assert res.local.sync_seq == 4
    assert res.local.sync_ultima_maquina == "PC-LOJA"
    assert res.drive.sync_seq == 1
    assert res.drive.sync_ultima_maquina == "PC-CASA"
    assert res.local.modificado_em and res.drive.modificado_em

    # Confirma que local NÃO foi sobrescrito
    assert ler_sync_seq(local_db) == 4

    # Resolve mantendo local: Drive antigo salvo em backups/conflito_drive_*.db
    bkp_drive = resolver_conflito(drive_dir, local_db, manter="local")
    assert bkp_drive is not None and bkp_drive.is_file()
    assert bkp_drive.name.startswith("conflito_drive_")
    assert ler_sync_seq(drive_dir / "lavie.db") == 5

    # Cria novo conflito e resolve baixando do Drive
    conn2 = sqlite3.connect(local_db)
    try:
        conn2.execute("UPDATE config SET valor = '9' WHERE chave = 'sync_seq'")
        conn2.commit()
    finally:
        conn2.close()

    assert baixar_do_drive(drive_dir, local_db) == StatusInicio.CONFLITO_LOCAL_MAIS_NOVO
    bkp_local = resolver_conflito(drive_dir, local_db, manter="drive")
    assert bkp_local is not None and bkp_local.is_file()
    assert bkp_local.name.startswith("conflito_local_")
    assert ler_sync_seq(local_db) == 5


def test_rotacao_backups_diarios_mantem_30_e_preserva_conflitos(tmp_path: Path) -> None:
    drive_dir = tmp_path / "drive"
    backups_dir = drive_dir / "backups"
    backups_dir.mkdir(parents=True)
    local_db = tmp_path / "local" / "lavie.db"
    aplicar_migracoes(local_db)

    base_dia = date(2026, 10, 1)
    for i in range(34):
        dia = (base_dia + timedelta(days=i)).isoformat()
        (backups_dir / f"lavie_{dia}.db").write_bytes(b"fake")
    conflito_arq = backups_dir / "conflito_local_20261010_120000.db"
    conflito_arq.write_bytes(b"conflito")

    res = enviar_para_drive(local_db, drive_dir, data_hoje=date(2026, 11, 27))
    assert res["ok"] is True

    diarios = sorted(p.name for p in backups_dir.glob("lavie_*.db"))
    assert len(diarios) == 30
    assert "lavie_2026-11-27.db" in diarios
    assert "lavie_2026-10-01.db" not in diarios
    assert conflito_arq.exists()
    assert rotacionar_backups_diarios(backups_dir) == []


def test_trava_detecta_outro_pc_ignora_expirada_e_valida_dono(tmp_path: Path) -> None:
    drive_dir = tmp_path / "drive"
    drive_dir.mkdir()

    adquirir_trava(drive_dir, maquina="PC-OUTRO", usuario="Maria", pid=4321)
    dados = ler_trava(drive_dir)
    assert dados is not None and dados["maquina"] == "PC-OUTRO"

    agora_ref = datetime.strptime(dados["heartbeat_em"], "%Y-%m-%d %H:%M:%S").replace(
        tzinfo=FUSO_BRASILIA
    )
    st_ativo = verificar_trava(drive_dir, maquina_atual="PC-MEU", agora_dt=agora_ref + timedelta(minutes=2))
    assert st_ativo.ativa is True
    assert st_ativo.maquina == "PC-OUTRO"
    assert st_ativo.minutos_desde_heartbeat == 2

    st_expirado = verificar_trava(
        drive_dir,
        maquina_atual="PC-MEU",
        agora_dt=agora_ref + timedelta(minutes=6),
    )
    assert st_expirado.ativa is False

    assert liberar_trava(drive_dir, maquina="PC-MEU") is False
    assert (drive_dir / "lavie.lock").is_file()
    assert liberar_trava(drive_dir, maquina="PC-OUTRO") is True
    assert not (drive_dir / "lavie.lock").exists()

    adquirir_trava(drive_dir, maquina="PC-MEU", usuario="Davi", pid=os.getpid())
    st_vivo = verificar_trava(drive_dir, maquina_atual="PC-MEU", pid_atual=os.getpid() + 1)
    assert st_vivo.ativa is True and st_vivo.mesma_maquina is True
    st_mesmo_pid = verificar_trava(drive_dir, maquina_atual="PC-MEU", pid_atual=os.getpid())
    assert st_mesmo_pid.ativa is False

    adquirir_trava(drive_dir, maquina="PC-MEU", usuario="Davi", pid=99999999)
    st_morto = verificar_trava(drive_dir, maquina_atual="PC-MEU", pid_atual=os.getpid())
    assert st_morto.ativa is False


def test_drive_indisponivel_e_sync_manager_debounce_encerrar(tmp_path: Path) -> None:
    local_db = tmp_path / "trabalho" / "lavie.db"
    aplicar_migracoes(local_db)
    drive_offline = tmp_path / "drive_nao_montado"

    res_off = enviar_para_drive(local_db, drive_offline, maquina="PC-A")
    assert res_off["ok"] is False
    assert res_off["estado"] == EstadoSync.PENDENTE_ENVIO.value

    drive_ok = tmp_path / "drive_ok"
    drive_ok.mkdir()
    mgr = SyncManager(local_db, drive_ok, debounce_segundos=0.15, heartbeat_segundos=5.0, maquina="PC-A")
    mgr.iniciar()
    try:
        sessao, eng = _abrir_sessao(local_db)
        try:
            with transacao(sessao):
                sessao.add(Produto(codigo="AUTO-1", nome="Auto Sync", preco_cent=5000))
        finally:
            sessao.close()
            eng.dispose()

        limite = time.monotonic() + 4.0
        while time.monotonic() < limite and ler_sync_seq(drive_ok / "lavie.db") < 1:
            time.sleep(0.05)

        assert ler_sync_seq(drive_ok / "lavie.db") == 1
        assert mgr.obter_status()["estado"] == EstadoSync.SINCRONIZADO.value
        assert (drive_ok / "lavie.lock").is_file()

        mgr.marcar_sujo()
        res_fim = mgr.encerrar()
        assert res_fim is not None and res_fim["ok"] is True
        assert ler_sync_seq(drive_ok / "lavie.db") == 2
        assert not (drive_ok / "lavie.lock").exists()
    finally:
        mgr.encerrar()
