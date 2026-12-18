"""Environment-backed staff authentication with PBKDF2 password hashing."""

from __future__ import annotations

import getpass
import hashlib
import hmac
import os
import secrets
from typing import Final


PBKDF2_ITERATIONS: Final = 210_000
_ALGORITHM: Final = "pbkdf2_sha256"


def hash_password(
    password: str,
    *,
    salt: bytes | None = None,
    iterations: int = PBKDF2_ITERATIONS,
) -> str:
    """Return a salted PBKDF2 hash suitable for `STAFF_PASSWORD_HASH`."""
    if not password:
        raise ValueError("Password must not be empty.")
    salt_bytes = salt if salt is not None else secrets.token_bytes(16)
    derived = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt_bytes,
        iterations,
    )
    return f"{_ALGORITHM}${iterations}${salt_bytes.hex()}${derived.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    """Verify a password against an encoded hash without leaking timing."""
    try:
        algorithm, iterations_text, salt_hex, hash_hex = encoded.split("$")
        if algorithm != _ALGORITHM:
            return False
        iterations = int(iterations_text)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except (ValueError, AttributeError):
        return False

    derived = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
    )
    return hmac.compare_digest(derived, expected)


def credentials_configured() -> bool:
    """Return whether both staff environment settings are present."""
    return bool(
        os.getenv("STAFF_USERNAME", "").strip()
        and os.getenv("STAFF_PASSWORD_HASH", "").strip()
    )


def authenticate(username: str, password: str) -> bool:
    """Authenticate against `STAFF_USERNAME` and `STAFF_PASSWORD_HASH`."""
    expected_username = os.getenv("STAFF_USERNAME", "").strip()
    expected_hash = os.getenv("STAFF_PASSWORD_HASH", "").strip()
    if not expected_username or not expected_hash:
        return False
    username_ok = hmac.compare_digest(username.strip(), expected_username)
    password_ok = verify_password(password, expected_hash)
    return username_ok and password_ok


def main() -> None:
    """Print a hash for `STAFF_PASSWORD_HASH` after a hidden prompt."""
    first = getpass.getpass("New staff password: ")
    second = getpass.getpass("Repeat staff password: ")
    if first != second:
        raise SystemExit("Passwords do not match.")
    print(hash_password(first))


if __name__ == "__main__":
    main()