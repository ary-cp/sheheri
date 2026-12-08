"""
Sheheri · DM at-rest encryption (Task 6)

Fernet symmetric encryption. The server holds the key, so this protects against
DB compromise (someone dumps the table) but NOT app-server compromise.

Key handling:
  * Production: set ENCRYPTION_KEY in .env to a Fernet key
    (`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`)
  * Dev fallback: if ENCRYPTION_KEY is missing we generate an ephemeral key once
    per process and log a loud warning. This keeps `pytest` and `uvicorn --reload`
    working without forcing every contributor to set up secrets, but it means
    messages do NOT survive a server restart in that mode.

Schema:
  * `direct_messages.encrypted_content` (TEXT, nullable) holds the Fernet token.
  * `direct_messages.content` retained for legacy plaintext rows. New writes
    store a placeholder ("[encrypted]") there to keep the NOT-NULL constraint
    happy without leaking message content.
"""

from __future__ import annotations

import logging
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from ..config import get_settings


logger = logging.getLogger(__name__)


PLACEHOLDER = "[encrypted]"


def stored_ciphertext_placeholder() -> str:
    """Value written to legacy `content` column when storing ciphertext."""
    return PLACEHOLDER


@lru_cache(maxsize=1)
def _get_fernet() -> Fernet:
    settings = get_settings()
    key = settings.encryption_key
    if not key:
        ephemeral = Fernet.generate_key()
        logger.warning(
            "ENCRYPTION_KEY not set — using ephemeral in-memory key. "
            "DMs encrypted now will be unreadable after this process restarts. "
            "Set ENCRYPTION_KEY in .env for any persistent environment.",
        )
        return Fernet(ephemeral)
    try:
        return Fernet(key.encode() if isinstance(key, str) else key)
    except (ValueError, TypeError) as exc:
        raise RuntimeError(
            "ENCRYPTION_KEY is not a valid Fernet key. Generate one with "
            "Fernet.generate_key() and re-set the env var.",
        ) from exc


def encrypt_message(plaintext: str) -> str:
    """Encrypt a UTF-8 string and return the Fernet token as a str."""
    if plaintext is None:
        plaintext = ""
    token = _get_fernet().encrypt(plaintext.encode("utf-8"))
    return token.decode("utf-8")


def decrypt_message(ciphertext: str) -> str:
    """Decrypt a Fernet token back to a UTF-8 string. Raises on bad token."""
    if not ciphertext:
        return ""
    try:
        return _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        # Reraise so callers can decide how to display this (e.g. the messages
        # router shows "[message unavailable]" rather than blowing up the page).
        raise
