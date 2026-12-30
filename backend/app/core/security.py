"""Cryptographic primitives: Argon2id password hashing, opaque tokens, and CSRF helpers."""

from __future__ import annotations

import hashlib
import hmac
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

# Recommended Argon2id parameters balancing security and ARM64/MSME factory CPU/RAM budget.
_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=65536,  # 64 MiB
    parallelism=2,
    hash_len=32,
    salt_len=16,
)

# Precomputed dummy hash to equalize verification timing when user email does not exist.
_DUMMY_PASSWORD_HASH = _hasher.hash("traceroot-timing-equalization-placeholder")


def normalize_email(email: str) -> str:
    """Canonical lowercase trimmed email address."""
    return email.strip().lower()


def hash_password(plain_password: str) -> str:
    """Hash a password with Argon2id."""
    return _hasher.hash(plain_password)


def verify_password(plain_password: str, stored_hash: str | None) -> bool:
    """Verify a password against an Argon2id hash with constant-time dummy fallback."""
    target = stored_hash or _DUMMY_PASSWORD_HASH
    try:
        matched = _hasher.verify(target, plain_password)
        return bool(stored_hash is not None and matched)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_password_rehash(stored_hash: str) -> bool:
    """Check whether a stored Argon2id hash should be upgraded."""
    try:
        return _hasher.check_needs_rehash(stored_hash)
    except InvalidHashError:
        return True


def generate_opaque_token(num_bytes: int = 32) -> str:
    """Generate a cryptographically secure URL-safe opaque token."""
    return secrets.token_urlsafe(num_bytes)


def hash_token(raw_token: str) -> str:
    """Compute SHA-256 hex digest for storing opaque session/CSRF/invite tokens."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def verify_token_hash(raw_token: str, expected_sha256: str) -> bool:
    """Constant-time verification of a raw token against its stored SHA-256 hash."""
    return hmac.compare_digest(hash_token(raw_token), expected_sha256)


def hash_scope_key(prefix: str, value: str) -> str:
    """Build a privacy-preserving hashed lookup key for login rate limiting."""
    digest = hashlib.sha256(value.strip().lower().encode("utf-8")).hexdigest()
    return f"{prefix}:{digest}"
