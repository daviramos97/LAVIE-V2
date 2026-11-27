"""Serviço de autenticação — hashing e verificação de senha com scrypt."""

from __future__ import annotations

import hashlib
import hmac
import secrets

SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
SALT_BYTES = 16

SENHA_INICIAL = "lavie123"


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
