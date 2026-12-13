from __future__ import annotations

import base64
import os
from typing import Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.errors import MasterKeyUnavailableError, SecretDecryptionError

_VAULT_VERSION = 1
_NONCE_LEN = 12
_TAG_LEN = 16


class MasterKeyStore(Protocol):
    def get_master_key(self) -> bytes:
        """Return the local 32-byte master key, creating it on first use."""


class KeyringMasterKeyStore:
    """Stores the master key in the OS credential manager (Windows Credential Locker)."""

    def __init__(self, service: str, username: str) -> None:
        self._service = service
        self._username = username

    def get_master_key(self) -> bytes:
        import keyring
        from keyring.errors import KeyringError

        try:
            stored = keyring.get_password(self._service, self._username)
            if stored:
                key = base64.b64decode(stored)
                if len(key) != 32:
                    raise MasterKeyUnavailableError(
                        "系统凭据管理器中的 TechAtlas 主密钥格式异常。"
                    )
                return key
            key = os.urandom(32)
            keyring.set_password(
                self._service,
                self._username,
                base64.b64encode(key).decode("ascii"),
            )
            return key
        except MasterKeyUnavailableError:
            raise
        except (KeyringError, OSError, ValueError) as exc:
            raise MasterKeyUnavailableError(
                "无法访问系统凭据管理器，API 密钥不会被保存。"
            ) from exc


class InMemoryMasterKeyStore:
    """Test/dev-only key store; never used by the production app."""

    def __init__(self, key: bytes | None = None) -> None:
        self._key = key or os.urandom(32)

    def get_master_key(self) -> bytes:
        return self._key


class SecretVault:
    """AES-256-GCM encryption for provider API keys.

    The ciphertext binds the provider id as AAD, so a ciphertext copied to a
    different provider row cannot be decrypted successfully.
    """

    def __init__(self, master_key_store: MasterKeyStore) -> None:
        self._master_key_store = master_key_store

    def encrypt(self, provider_id: str, plaintext: str) -> bytes:
        return self.encrypt_scoped("llm-provider", provider_id, plaintext)

    def decrypt(self, provider_id: str, blob: bytes | None) -> str:
        return self.decrypt_scoped("llm-provider", provider_id, blob)

    def encrypt_scoped(
        self, scope: str, object_id: str, plaintext: str
    ) -> bytes:
        key = self._master_key_store.get_master_key()
        if len(key) != 32:
            raise MasterKeyUnavailableError("主密钥长度必须为 32 字节。")
        nonce = os.urandom(_NONCE_LEN)
        ciphertext = AESGCM(key).encrypt(
            nonce,
            plaintext.encode("utf-8"),
            self._aad(scope, object_id),
        )
        return bytes([_VAULT_VERSION]) + nonce + ciphertext

    def decrypt_scoped(
        self, scope: str, object_id: str, blob: bytes | None
    ) -> str:
        if not blob:
            raise SecretDecryptionError("未保存 API 密钥。")
        raw = bytes(blob)
        if len(raw) < 1 + _NONCE_LEN + _TAG_LEN:
            raise SecretDecryptionError("密钥密文格式无效。")
        if raw[0] != _VAULT_VERSION:
            raise SecretDecryptionError("不支持的密钥密文版本。")
        key = self._master_key_store.get_master_key()
        if len(key) != 32:
            raise MasterKeyUnavailableError("主密钥长度必须为 32 字节。")
        nonce = raw[1 : 1 + _NONCE_LEN]
        ciphertext = raw[1 + _NONCE_LEN :]
        try:
            plaintext = AESGCM(key).decrypt(
                nonce,
                ciphertext,
                self._aad(scope, object_id),
            )
        except InvalidTag as exc:
            raise SecretDecryptionError(
                "密钥无法解密；本机主密钥可能已变化，请重新保存 API 密钥。"
            ) from exc
        return plaintext.decode("utf-8")

    @staticmethod
    def hint(plaintext: str) -> str:
        stripped = plaintext.strip()
        if len(stripped) <= 4:
            return "••••"
        return f"••••{stripped[-4:]}"

    @staticmethod
    def _aad(scope: str, object_id: str) -> bytes:
        return f"techatlas:{scope}:{object_id}".encode("utf-8")
