"""OS-keyring backed secret storage for provider API keys.

Keys live in the platform keyring (Linux Secret Service via ``secretstorage``,
macOS Keychain, Windows Credential Manager) under service
``bhai-ai-desktop`` with username = provider id. Secret values are NEVER
logged, returned by the API, or written to SQLite/settings.
"""
from __future__ import annotations

try:  # keyring is a hard Phase 3 dependency; degrade gracefully if absent
    import keyring
    try:
        from keyring.errors import PasswordDeleteError as _NotFoundError
    except ImportError:  # pragma: no cover - older keyring naming
        from keyring.errors import PasswordNotFound as _NotFoundError  # type: ignore[attr-defined]
except Exception:  # pragma: no cover - broken/missing install
    keyring = None  # type: ignore[assignment]
    _NotFoundError = ()  # type: ignore[assignment,misc]

SERVICE = "bhai-ai-desktop"


class SecretStoreUnavailable(RuntimeError):
    """The OS keyring backend is unavailable (no Secret Service, locked, ...)."""


def _require_keyring() -> None:
    if keyring is None:
        raise SecretStoreUnavailable(
            "The 'keyring' package is not installed, so API keys cannot be "
            "stored in the OS keyring. Install the backend dependencies "
            "(keyring/secretstorage) and try again.")


def _unavailable(action: str, exc: Exception) -> SecretStoreUnavailable:
    # Never include the secret value in the message — only the error class/detail
    # from the backend, which does not echo credentials.
    return SecretStoreUnavailable(
        f"OS keyring unavailable while trying to {action} an API key: {exc}")


def set_secret(provider_id: str, value: str) -> None:
    _require_keyring()
    if not provider_id:
        raise ValueError("provider_id is required")
    try:
        keyring.set_password(SERVICE, provider_id, value)
    except Exception as exc:
        raise _unavailable("store", exc) from exc


def get_secret(provider_id: str) -> str | None:
    _require_keyring()
    if not provider_id:
        raise ValueError("provider_id is required")
    try:
        return keyring.get_password(SERVICE, provider_id)
    except Exception as exc:
        raise _unavailable("read", exc) from exc


def delete_secret(provider_id: str) -> None:
    """Delete a stored secret. Deleting a missing secret is a no-op."""
    _require_keyring()
    if not provider_id:
        raise ValueError("provider_id is required")
    try:
        keyring.delete_password(SERVICE, provider_id)
    except _NotFoundError:  # type: ignore[misc]
        return
    except KeyError:
        return
    except Exception as exc:
        raise _unavailable("delete", exc) from exc


def has_secret(provider_id: str) -> bool:
    value = get_secret(provider_id)
    return bool(value)
