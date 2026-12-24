"""Password hashing, opaque tokens and encryption of secrets at rest."""

import hashlib
import secrets
from functools import lru_cache

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet, InvalidToken

from .config import get_settings

_hasher = PasswordHasher()
# Verified against when the account does not exist, so that response time does not reveal which emails do.
_DUMMY = _hasher.hash(secrets.token_urlsafe(16))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, hashed: str | None) -> bool:
    try:
        _hasher.verify(hashed or _DUMMY, password)
        return hashed is not None
    except (VerificationError, InvalidHashError):
        return False


def new_token(prefix: str = "") -> str:
    return prefix + secrets.token_urlsafe(32)


def new_pairing_key() -> str:
    """Easy to read aloud and type: no 0/O/1/I/L. 80 bits of entropy."""
    alphabet = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
    raw = "".join(secrets.choice(alphabet) for _ in range(16))
    return "-".join(raw[i : i + 4] for i in range(0, 16, 4))


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@lru_cache
def _fernet() -> Fernet:
    s = get_settings()
    key = s.secret_key
    if not key:  # development only: production refuses to start without a key
        path = s.data_dir / "dev-secret.key"
        if not path.exists():
            path.write_bytes(Fernet.generate_key())
            path.chmod(0o600)
        key = path.read_text().strip()
    return Fernet(key)


def encrypt(value: str | bytes) -> str:
    data = value.encode() if isinstance(value, str) else value
    return _fernet().encrypt(data).decode()


def decrypt_bytes(value: str) -> bytes:
    try:
        return _fernet().decrypt(value.encode())
    except InvalidToken as e:
        raise RuntimeError("Stored secret cannot be decrypted: was PEHRIO_SECRET_KEY changed?") from e


def decrypt(value: str) -> str:
    return decrypt_bytes(value).decode()
