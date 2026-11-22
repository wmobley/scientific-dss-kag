"""Encrypted storage of users' Tapis refresh tokens (Subside pattern), for jobs that outlive a browser sign-in.

- The key is `DSS_TOKEN_KEY`, a pod secret. It is never read from, or stored in, the database; the database holds ciphertext only.
- Encryption goes through the `Encryptor` interface. The shipped implementation is Fernet from the `cryptography` package, imported
  lazily. That package is not yet an approved dependency: without it `vault_available()` is False and storing a token raises
  VaultError. Nothing here falls back to storing plaintext.
- Tokens, keys and ciphertext never appear in exceptions or logs.
"""
import os
from typing import Protocol

KEY_ENV = "DSS_TOKEN_KEY"
MAX_TOKEN_CHARS = 8192


class VaultError(RuntimeError):
    """The vault cannot store or read a token. The message never contains key or token material."""


class Encryptor(Protocol):
    def encrypt(self, plaintext: bytes) -> bytes: ...

    def decrypt(self, ciphertext: bytes) -> bytes: ...


def vault_available():
    """True when the `cryptography` package can be imported."""
    try:
        from cryptography.fernet import Fernet  # noqa: F401
    except ImportError:
        return False
    return True


class FernetEncryptor:
    """Fernet (authenticated symmetric encryption). `key` is a urlsafe base64 32-byte key, as `Fernet.generate_key()` makes."""

    def __init__(self, key):
        try:
            from cryptography.fernet import Fernet
        except ImportError:
            raise VaultError("the token vault is unavailable: the cryptography package is not installed") from None
        try:
            self._fernet = Fernet(key.encode() if isinstance(key, str) else key)
        except (ValueError, TypeError):
            raise VaultError(f"{KEY_ENV} is not a valid Fernet key") from None

    def encrypt(self, plaintext):
        return self._fernet.encrypt(plaintext)

    def decrypt(self, ciphertext):
        from cryptography.fernet import InvalidToken
        try:
            return self._fernet.decrypt(ciphertext)
        except InvalidToken:
            raise VaultError("the stored token could not be decrypted (wrong key or damaged value)") from None


def encryptor_from_env(environ=None):
    """A FernetEncryptor keyed from DSS_TOKEN_KEY, or VaultError saying what is missing."""
    environ = os.environ if environ is None else environ
    if not vault_available():
        raise VaultError("the token vault is unavailable: the cryptography package is not installed")
    key = (environ.get(KEY_ENV) or "").strip()
    if not key:
        raise VaultError(f"{KEY_ENV} is not set")
    return FernetEncryptor(key)


def store_refresh_token(store, username, refresh_token, encryptor=None):
    """Encrypt `refresh_token` and keep the ciphertext for `username`. The store never sees the plaintext."""
    if not isinstance(refresh_token, str) or not refresh_token or len(refresh_token) > MAX_TOKEN_CHARS or any(c.isspace() for c in refresh_token):
        raise VaultError("invalid token")
    encryptor = encryptor or encryptor_from_env()
    store.put_user_token(username, encryptor.encrypt(refresh_token.encode()))
    store.audit(None, username, "token.store", {})


def load_refresh_token(store, username, encryptor=None):
    """The user's refresh token, or None when none is stored."""
    ciphertext = store.user_token(username)
    if ciphertext is None:
        return None
    encryptor = encryptor or encryptor_from_env()
    return encryptor.decrypt(bytes(ciphertext)).decode()


def delete_refresh_token(store, username):
    store.delete_user_token(username)
    store.audit(None, username, "token.delete", {})
