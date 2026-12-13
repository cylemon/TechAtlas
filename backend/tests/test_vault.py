from __future__ import annotations

import pytest

from app.errors import SecretDecryptionError
from app.providers.vault import InMemoryMasterKeyStore, SecretVault


def test_encrypt_decrypt_roundtrip_and_hint() -> None:
    vault = SecretVault(InMemoryMasterKeyStore(b"k" * 32))
    secret = "sk-test-1234567890abcd"
    blob = vault.encrypt("deepseek", secret)

    assert secret.encode() not in blob
    assert vault.decrypt("deepseek", blob) == secret
    assert vault.hint(secret) == "••••abcd"
    assert vault.hint(secret) != secret


def test_ciphertext_is_bound_to_provider_id() -> None:
    vault = SecretVault(InMemoryMasterKeyStore(b"k" * 32))
    blob = vault.encrypt("deepseek", "sk-test-1234567890abcd")
    with pytest.raises(SecretDecryptionError):
        vault.decrypt("kimi", blob)


def test_tampered_ciphertext_is_rejected() -> None:
    vault = SecretVault(InMemoryMasterKeyStore(b"k" * 32))
    blob = bytearray(vault.encrypt("deepseek", "sk-test-1234567890abcd"))
    blob[-1] ^= 0x01
    with pytest.raises(SecretDecryptionError):
        vault.decrypt("deepseek", bytes(blob))
