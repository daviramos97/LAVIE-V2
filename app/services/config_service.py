"""Serviço de Configurações do sistema: parâmetros gerais, senha e backups."""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import transacao
from app.erros import RegraNegocioError
from app.models import Config
from app.services._validacao import (
    converter_inteiro,
    converter_percentual,
    limpar_obrigatorio,
)
from app.services.auth import (
    garantir_config_auth,
    gerar_hash_senha,
    limpar_tentativas_login,
    verificar_senha,
)
from app.sync import gerar_snapshot_consistente
from app.util.datas import FUSO_BRASILIA, formatar_pedido

logger = logging.getLogger(__name__)

EMPRESA_NOME_PADRAO = "La Vie en Parfum"
COMISSAO_PADRAO = 31.25
ESTOQUE_MINIMO_PADRAO = 5
MIN_TAMANHO_SENHA = 4


class ConfigGeralEntrada(BaseModel):
    """Parâmetros gerais editáveis em Configurações."""

    empresa_nome: str
    comissao_padrao: float = COMISSAO_PADRAO
    estoque_minimo_padrao: int = ESTOQUE_MINIMO_PADRAO

    @field_validator("empresa_nome", mode="before")
    @classmethod
    def _val_empresa(cls, v: Any) -> str:
        texto = limpar_obrigatorio(v, "Nome da empresa")
        if len(texto) > 120:
            raise ValueError("Nome da empresa deve ter no máximo 120 caracteres.")
        return texto

    @field_validator("comissao_padrao", mode="before")
    @classmethod
    def _val_comissao(cls, v: Any) -> float:
        return converter_percentual(v, minimo=0.0, maximo=100.0)

    @field_validator("estoque_minimo_padrao", mode="before")
    @classmethod
    def _val_estoque_min(cls, v: Any) -> int:
        numero = converter_inteiro(
            v,
            padrao=None,
            minimo=0,
            maximo=100_000,
            nome_campo="Estoque mínimo padrão",
        )
        if numero is None:
            raise ValueError("Informe o estoque mínimo padrão.")
        return numero


class AlterarSenhaEntrada(BaseModel):
    """Entrada para troca da senha de acesso do sistema."""

    senha_atual: str
    nova_senha: str
    confirmacao_senha: str
    encerrar_sessao: bool = False

    @field_validator("senha_atual", mode="before")
    @classmethod
    def _val_atual(cls, v: Any) -> str:
        texto = "" if v is None else str(v)
        if not texto:
            raise ValueError("Informe a senha atual.")
        return texto

    @field_validator("nova_senha", mode="before")
    @classmethod
    def _val_nova(cls, v: Any) -> str:
        texto = "" if v is None else str(v)
        if len(texto) < MIN_TAMANHO_SENHA:
            raise ValueError(f"A nova senha deve ter pelo menos {MIN_TAMANHO_SENHA} caracteres.")
        return texto

    @field_validator("confirmacao_senha", mode="before")
    @classmethod
    def _val_conf(cls, v: Any) -> str:
        texto = "" if v is None else str(v)
        if not texto:
            raise ValueError("Confirme a nova senha.")
        return texto

    @model_validator(mode="after")
    def _validar_confirmacao(self) -> AlterarSenhaEntrada:
        if self.nova_senha != self.confirmacao_senha:
            raise ValueError("A confirmação não confere com a nova senha.")
        return self


def _ler_mapa_config(db: Session, chaves: tuple[str, ...]) -> dict[str, str]:
    linhas = db.execute(select(Config).where(Config.chave.in_(chaves))).scalars().all()
    return {c.chave: c.valor for c in linhas}


def _gravar_chave(db: Session, chave: str, valor: str) -> None:
    registro = db.get(Config, chave)
    if registro is None:
        db.add(Config(chave=chave, valor=valor))
    else:
        registro.valor = valor


def _formatar_percentual_br(valor: float) -> str:
    return f"{valor:g}".replace(".", ",")


def estoque_minimo_padrao(db: Session) -> int:
    """Retorna o estoque mínimo padrão configurado no banco."""
    cfg = db.get(Config, "estoque_minimo_padrao")
    if cfg is None:
        return ESTOQUE_MINIMO_PADRAO
    try:
        return max(0, int(cfg.valor))
    except ValueError:
        return ESTOQUE_MINIMO_PADRAO


def obter_configuracoes(db: Session) -> dict[str, Any]:
    """Carrega os parâmetros gerais e o próximo número de pedido (somente leitura)."""
    chaves = (
        "empresa_nome",
        "comissao_padrao",
        "estoque_minimo_padrao",
        "proximo_numero_pedido",
    )
    mapa = _ler_mapa_config(db, chaves)

    empresa_nome = (mapa.get("empresa_nome") or EMPRESA_NOME_PADRAO).strip() or EMPRESA_NOME_PADRAO
    try:
        comissao = float(str(mapa.get("comissao_padrao", COMISSAO_PADRAO)).replace(",", "."))
    except ValueError:
        comissao = COMISSAO_PADRAO

    try:
        estoque_min = max(0, int(mapa.get("estoque_minimo_padrao", ESTOQUE_MINIMO_PADRAO)))
    except ValueError:
        estoque_min = ESTOQUE_MINIMO_PADRAO

    try:
        proximo_num = max(1, int(mapa.get("proximo_numero_pedido", "1")))
    except ValueError:
        proximo_num = 1

    return {
        "empresa_nome": empresa_nome,
        "comissao_padrao": comissao,
        "comissao_padrao_fmt": _formatar_percentual_br(comissao),
        "estoque_minimo_padrao": estoque_min,
        "proximo_numero_pedido": proximo_num,
        "proximo_pedido_fmt": formatar_pedido(proximo_num),
    }


def atualizar_configuracoes_gerais(
    db: Session,
    dados: ConfigGeralEntrada,
) -> dict[str, Any]:
    """Salva nome da empresa, comissão padrão e estoque mínimo padrão em uma transação."""
    with transacao(db):
        _gravar_chave(db, "empresa_nome", dados.empresa_nome)
        _gravar_chave(db, "comissao_padrao", f"{dados.comissao_padrao:g}")
        _gravar_chave(db, "estoque_minimo_padrao", str(dados.estoque_minimo_padrao))
    return obter_configuracoes(db)


def alterar_senha(db: Session, dados: AlterarSenhaEntrada) -> None:
    """Valida a senha atual, gera novo hash scrypt e atualiza config.senha_hash."""
    cfg_senha = db.get(Config, "senha_hash")
    if cfg_senha is None or not cfg_senha.valor.strip():
        garantir_config_auth(db)
        cfg_senha = db.get(Config, "senha_hash")

    assert cfg_senha is not None
    if not verificar_senha(dados.senha_atual, cfg_senha.valor):
        raise RegraNegocioError("Senha atual incorreta.", campo="senha_atual")

    novo_hash = gerar_hash_senha(dados.nova_senha)
    with transacao(db):
        _gravar_chave(db, "senha_hash", novo_hash)

    limpar_tentativas_login()


def formatar_tamanho(num_bytes: int) -> str:
    """Formata tamanho de arquivo em bytes/KB/MB/GB no padrão PT-BR."""
    if num_bytes < 0:
        return "0 B"
    if num_bytes < 1024:
        return f"{num_bytes} B"
    kb = num_bytes / 1024
    if kb < 1024:
        return f"{kb:.1f} KB".replace(".", ",")
    mb = kb / 1024
    if mb < 1024:
        return f"{mb:.2f} MB".replace(".", ",")
    gb = mb / 1024
    return f"{gb:.2f} GB".replace(".", ",")


def listar_backups(backups_dir: Path, limite: int = 20) -> list[dict[str, Any]]:
    """Lista os backups .db mais recentes na pasta informada (ordenados por data desc)."""
    pasta = Path(backups_dir)
    if not pasta.is_dir():
        return []

    itens: list[tuple[float, dict[str, Any]]] = []
    for arquivo in pasta.iterdir():
        if not arquivo.is_file() or arquivo.suffix.lower() != ".db":
            continue
        try:
            st = arquivo.stat()
        except OSError:
            continue
        dt_mod = datetime.fromtimestamp(st.st_mtime, tz=FUSO_BRASILIA)
        itens.append(
            (
                st.st_mtime,
                {
                    "nome": arquivo.name,
                    "caminho": str(arquivo.resolve()),
                    "modificado_em": dt_mod.strftime("%Y-%m-%d %H:%M:%S"),
                    "tamanho_bytes": st.st_size,
                    "tamanho_fmt": formatar_tamanho(st.st_size),
                },
            )
        )

    itens.sort(key=lambda par: (par[0], par[1]["nome"]), reverse=True)
    return [item for _, item in itens[:limite]]


def obter_info_dados(
    db_path: Path,
    backups_dir: Path,
    *,
    modo: str,
    drive_dir: Path | None = None,
) -> dict[str, Any]:
    """Agrega informações de armazenamento do banco atual, Drive e backups disponíveis."""
    caminho_db = Path(db_path).resolve()
    tamanho_bytes = caminho_db.stat().st_size if caminho_db.is_file() else 0
    pasta_backups = Path(backups_dir).resolve()
    return {
        "modo": modo,
        "db_path": str(caminho_db),
        "db_tamanho_bytes": tamanho_bytes,
        "db_tamanho_fmt": formatar_tamanho(tamanho_bytes),
        "drive_dir": str(Path(drive_dir)) if drive_dir else "",
        "pasta_backups": str(pasta_backups),
        "backups": listar_backups(pasta_backups),
    }


def fazer_backup_manual(db_path: Path, backups_dir: Path) -> dict[str, Any]:
    """Cria um snapshot consistente manual na pasta backups/ usando sqlite3.backup()."""
    origem = Path(db_path)
    if not origem.is_file():
        raise RegraNegocioError("Arquivo do banco de dados não encontrado para backup.")

    pasta = Path(backups_dir)
    pasta.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(FUSO_BRASILIA).strftime("%Y-%m-%d_%H%M%S")
    destino = pasta / f"lavie_manual_{ts}.db"
    contador = 1
    while destino.exists():
        destino = pasta / f"lavie_manual_{ts}_{contador}.db"
        contador += 1

    tmp = pasta / f".{destino.name}.tmp"
    try:
        gerar_snapshot_consistente(origem, tmp)
        os.replace(tmp, destino)
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        logger.exception("Falha ao criar backup manual em %s", destino)
        raise RegraNegocioError(f"Não foi possível criar o backup manual: {exc}") from exc

    st = destino.stat()
    dt_mod = datetime.fromtimestamp(st.st_mtime, tz=FUSO_BRASILIA)
    return {
        "nome": destino.name,
        "caminho": str(destino.resolve()),
        "modificado_em": dt_mod.strftime("%Y-%m-%d %H:%M:%S"),
        "tamanho_bytes": st.st_size,
        "tamanho_fmt": formatar_tamanho(st.st_size),
    }


def criar_copia_download(db_path: Path) -> tuple[Path, str]:
    """Gera snapshot consistente temporário para download seguro pelo navegador."""
    origem = Path(db_path)
    if not origem.is_file():
        raise RegraNegocioError("Arquivo do banco de dados não encontrado para download.")

    ts = datetime.now(FUSO_BRASILIA).strftime("%Y-%m-%d_%H%M%S")
    nome_arquivo = f"lavie_copia_{ts}.db"
    pasta_tmp = Path(tempfile.mkdtemp(prefix="lavie_download_"))
    destino = pasta_tmp / nome_arquivo
    try:
        gerar_snapshot_consistente(origem, destino)
    except Exception as exc:
        shutil.rmtree(pasta_tmp, ignore_errors=True)
        logger.exception("Falha ao gerar cópia para download de %s", origem)
        raise RegraNegocioError(f"Não foi possível gerar a cópia do banco: {exc}") from exc
    return destino, nome_arquivo


def limpar_copia_temporaria(arquivo: Path) -> None:
    """Remove o arquivo temporário e sua pasta após envio da FileResponse."""
    try:
        pasta = Path(arquivo).parent
        if pasta.is_dir() and pasta.name.startswith("lavie_download_"):
            shutil.rmtree(pasta, ignore_errors=True)
        elif Path(arquivo).exists():
            Path(arquivo).unlink(missing_ok=True)
    except OSError:
        logger.warning("Não foi possível limpar cópia temporária: %s", arquivo)
