"""Authentication and credential tests for the staff console."""

from __future__ import annotations

from typing import Any

from copilot.auth import authenticate, credentials_configured, hash_password, verify_password


def test_auth_password_hash_and_verify() -> None:
    encoded = hash_password("correct horse battery staple")

    assert encoded.startswith("pbkdf2_sha256$")
    assert "correct horse battery staple" not in encoded
    assert verify_password("correct horse battery staple", encoded) is True
    assert verify_password("wrong password", encoded) is False
    assert verify_password("correct horse battery staple", "not-a-hash") is False


def test_auth_hashes_use_unique_salts() -> None:
    assert hash_password("same") != hash_password("same")


def test_auth_authenticate_uses_environment_credentials(monkeypatch: Any) -> None:
    encoded = hash_password("s3cret")
    monkeypatch.setenv("STAFF_USERNAME", "staff")
    monkeypatch.setenv("STAFF_PASSWORD_HASH", encoded)

    assert credentials_configured() is True
    assert authenticate("staff", "s3cret") is True
    assert authenticate("staff", "wrong") is False
    assert authenticate("other", "s3cret") is False


def test_auth_missing_credentials_denies_login(monkeypatch: Any) -> None:
    monkeypatch.delenv("STAFF_USERNAME", raising=False)
    monkeypatch.delenv("STAFF_PASSWORD_HASH", raising=False)

    assert credentials_configured() is False
    assert authenticate("staff", "anything") is False


def test_auth_invalid_configured_hash_denies_login(monkeypatch: Any) -> None:
    monkeypatch.setenv("STAFF_USERNAME", "staff")
    monkeypatch.setenv("STAFF_PASSWORD_HASH", "broken")

    assert authenticate("staff", "anything") is False