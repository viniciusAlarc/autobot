from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import Settings


def _build_fernet(settings: Settings) -> Fernet:
    """Deriva chave Fernet (32 bytes base64) a partir de VAULT_KEY do .env (ou fallback local em dev)."""
    raw_key = settings.vault_key.strip()
    if not raw_key:
        raw_key = f"autobot-local-dev-vault::{settings.postgres_password}"
    digest = hashlib.sha256(raw_key.encode("utf-8")).digest()
    fernet_key = base64.urlsafe_b64encode(digest)
    return Fernet(fernet_key)


def encrypt_secret(plaintext: str, settings: Settings) -> str:
    """Criptografa um segredo em texto puro para armazenamento no PostgreSQL (G13)."""
    fernet = _build_fernet(settings)
    return fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(ciphertext: str, settings: Settings) -> str:
    """Descriptografa um segredo apenas em memória no momento do uso (nunca expor em prompt/log)."""
    fernet = _build_fernet(settings)
    try:
        return fernet.decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise RuntimeError("Não foi possível descriptografar o segredo do cofre (VAULT_KEY incompatível).") from exc


def build_secret_hint(plaintext: str) -> str:
    """Gera dica mascarada segura para exibição na UI (ex.: 'sk-...9a2f')."""
    stripped = plaintext.strip()
    if len(stripped) <= 8:
        return "****"
    return f"{stripped[:3]}...{stripped[-4:]}"
