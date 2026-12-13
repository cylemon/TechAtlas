from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Domain/API error that can be serialized into the unified envelope."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 400,
        code: int = 40000,
        data: Any = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.data = data


class NotFoundError(AppError):
    def __init__(
        self,
        message: str,
        *,
        code: int = 40400,
        data: Any = None,
    ) -> None:
        super().__init__(
            message, status_code=404, code=code, data=data
        )


class ConflictError(AppError):
    def __init__(
        self,
        message: str,
        *,
        code: int = 40900,
        data: Any = None,
    ) -> None:
        super().__init__(
            message, status_code=409, code=code, data=data
        )


class ValidationError(AppError):
    def __init__(
        self,
        message: str,
        *,
        code: int = 42200,
        data: Any = None,
    ) -> None:
        super().__init__(
            message, status_code=422, code=code, data=data
        )


class ProviderConnectionError(AppError):
    def __init__(self, message: str, *, code: int = 50200) -> None:
        super().__init__(message, status_code=502, code=code)


class ProviderCallError(AppError):
    """A chat/tool-calling request to a provider failed."""

    def __init__(self, message: str, *, code: int = 50201) -> None:
        super().__init__(message, status_code=502, code=code)


class MasterKeyUnavailableError(Exception):
    """The OS credential store could not provide the local master key."""


class SecretDecryptionError(Exception):
    """The stored ciphertext cannot be decrypted with the current master key."""
