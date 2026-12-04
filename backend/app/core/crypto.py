"""Encryption for secrets stored in the database (Google refresh tokens) and short-lived signed OAuth state."""
import base64
import hashlib
import json
import logging
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _fernet() -> Fernet:
    key = settings.token_encryption_key.strip()
    if not key:
        if settings.is_production:
            raise RuntimeError("Set TOKEN_ENCRYPTION_KEY before running in production (see core/config.py).")
        logger.warning("TOKEN_ENCRYPTION_KEY is not set: using a development key derived from READER_SECRET.")
        key = base64.urlsafe_b64encode(hashlib.sha256(("dev-tokens:" + settings.reader_secret).encode()).digest()).decode()
    return Fernet(key.encode())


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise ValueError("A stored secret could not be decrypted (was TOKEN_ENCRYPTION_KEY changed?).") from exc


def sign_state(data: dict) -> str:
    """OAuth `state`: encrypted and tamper-proof. It expires when it is read (see read_state)."""
    return _fernet().encrypt(json.dumps(data).encode()).decode()


def read_state(token: str, max_age_seconds: int = 600) -> dict | None:
    try:
        return json.loads(_fernet().decrypt(token.encode(), ttl=max_age_seconds))
    except (InvalidToken, ValueError):
        return None