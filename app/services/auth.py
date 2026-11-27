"""Serviço de autenticação: hash scrypt, bootstrap de config e controle de tentativas."""

from __future__ import annotations

import hashlib
import hmac
import math
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.db import transacao
from app.erros import RegraNegocioError
from app.models import Config

SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
SALT_BYTES = 16

SENHA_INICIAL = "lavie123"
MAX_TENTATIVAS_LOGIN = 5
BLOQUEIO_LOGIN_SEGUNDOS = 30


@dataclass
class _EstadoTentativas:
    falhas: int = 0
    bloqueado_ate: float = 0.0


_tentativas_login: dict[str, _EstadoTentativas] = {}


def gerar_hash_senha(senha: str) -> str:
    """Gera hash seguro com hashlib.scrypt e salt aleatório.

    Formato salvo: 'scrypt$<n>$<r>$<p>$<salt_hex>$<hash_hex>'.
    """
    if not senha:
        raise ValueError("A senha não pode ser vazia.")
    salt = secrets.token_bytes(SALT_BYTES)
    derivado = hashlib.scrypt(
        senha.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_DKLEN,
    )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${derivado.hex()}"


gerar_hash = gerar_hash_senha


def verificar_senha(senha: str, senha_hash: str) -> bool:
    """Verifica uma senha em texto puro contra um hash gerado por gerar_hash_senha()."""
    if not senha or not senha_hash:
        return False
    partes = senha_hash.split("$")
    if len(partes) != 6 or partes[0] != "scrypt":
        return False
    try:
        n = int(partes[1])
        r = int(partes[2])
        p = int(partes[3])
        salt = bytes.fromhex(partes[4])
        esperado = bytes.fromhex(partes[5])
    except ValueError:
        return False

    calculado = hashlib.scrypt(
        senha.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        dklen=len(esperado),
    )
    return hmac.compare_digest(calculado, esperado)


def garantir_config_auth(db: Session) -> str:
    """Garante que config.secret_key e config.senha_hash existam no banco.

    Retorna a secret_key ativa.
    """
    cfg_secret = db.get(Config, "secret_key")
    cfg_senha = db.get(Config, "senha_hash")

    alterou = False
    if cfg_secret is None or not cfg_secret.valor.strip():
        nova_chave = secrets.token_hex(32)
        if cfg_secret is None:
            cfg_secret = Config(chave="secret_key", valor=nova_chave)
            db.add(cfg_secret)
        else:
            cfg_secret.valor = nova_chave
        alterou = True

    if cfg_senha is None or not cfg_senha.valor.strip():
        novo_hash = gerar_hash_senha(SENHA_INICIAL)
        if cfg_senha is None:
            cfg_senha = Config(chave="senha_hash", valor=novo_hash)
            db.add(cfg_senha)
        else:
            cfg_senha.valor = novo_hash
        alterou = True

    if alterou:
        with transacao(db):
            pass

    return cfg_secret.valor


def segundos_bloqueio(
    chave_cliente: str = "local",
    agora_fn: Callable[[], float] = time.monotonic,
) -> int:
    """Retorna quantos segundos restam de bloqueio (0 se não bloqueado)."""
    estado = _tentativas_login.get(chave_cliente)
    if estado is None:
        return 0
    restante = estado.bloqueado_ate - agora_fn()
    if restante <= 0:
        estado.bloqueado_ate = 0.0
        return 0
    return math.ceil(restante)


def limpar_tentativas_login(chave_cliente: str | None = None) -> None:
    """Limpa o registro de tentativas de login (de um cliente ou de todos)."""
    if chave_cliente is None:
        _tentativas_login.clear()
    else:
        _tentativas_login.pop(chave_cliente, None)


def autenticar_senha(
    db: Session,
    senha: str,
    chave_cliente: str = "local",
    agora_fn: Callable[[], float] = time.monotonic,
) -> None:
    """Valida a senha do sistema aplicando bloqueio de 30s após 5 erros seguidos."""
    restantes = segundos_bloqueio(chave_cliente, agora_fn=agora_fn)
    if restantes > 0:
        raise RegraNegocioError(
            f"Muitas tentativas incorretas. Aguarde {restantes}s para tentar novamente.",
            campo="senha",
        )

    cfg_senha = db.get(Config, "senha_hash")
    if cfg_senha is None or not cfg_senha.valor.strip():
        garantir_config_auth(db)
        cfg_senha = db.get(Config, "senha_hash")

    assert cfg_senha is not None
    if verificar_senha(senha, cfg_senha.valor):
        limpar_tentativas_login(chave_cliente)
        return

    estado = _tentativas_login.setdefault(chave_cliente, _EstadoTentativas())
    estado.falhas += 1
    if estado.falhas >= MAX_TENTATIVAS_LOGIN:
        estado.falhas = 0
        estado.bloqueado_ate = agora_fn() + BLOQUEIO_LOGIN_SEGUNDOS
        raise RegraNegocioError(
            f"Senha incorreta. Muitas tentativas seguidas — aguarde {BLOQUEIO_LOGIN_SEGUNDOS}s.",
            campo="senha",
        )

    restam = MAX_TENTATIVAS_LOGIN - estado.falhas
    raise RegraNegocioError(
        f"Senha incorreta. Você tem mais {restam} {'tentativa' if restam == 1 else 'tentativas'}.",
        campo="senha",
    )
