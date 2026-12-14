import base64
import binascii
import hashlib
import hmac
import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from app.core.config import settings
from app.core.exceptions import UnauthorizedException

_HASH_ALGORITHM = "pbkdf2_sha256"
_PBKDF2_ITERATIONS = 600_000
_SALT_BYTES = 16
_ACCESS_PURPOSE = "access"  # noqa: S105
_PASSWORD_RESET_PURPOSE = "password_reset"  # noqa: S105
_PASSWORD_RESET_EXPIRE_MINUTES = 15
_OAUTH_STATE_PURPOSE = "oauth_state"  # noqa: S105
_OAUTH_STATE_EXPIRE_MINUTES = 10
_OAUTH_EXCHANGE_PURPOSE = "oauth_exchange"  # noqa: S105
_OAUTH_EXCHANGE_EXPIRE_SECONDS = 60


def hash_password(password: str) -> str:
    """Hash a plaintext password using PBKDF2-HMAC-SHA256 with a random salt."""
    salt_hex = secrets.token_hex(_SALT_BYTES)
    salt_bytes = bytes.fromhex(salt_hex)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt_bytes,
        _PBKDF2_ITERATIONS,
    )
    return f"{_HASH_ALGORITHM}${_PBKDF2_ITERATIONS}${salt_hex}${digest.hex()}"


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored PBKDF2-HMAC-SHA256 hash."""
    try:
        algorithm, iterations_str, salt_hex, expected_hash_hex = password_hash.split("$")
        if algorithm != _HASH_ALGORITHM:
            return False
        iterations = int(iterations_str)
        if iterations <= 0:
            return False
        salt_bytes = bytes.fromhex(salt_hex)
        expected_hash = bytes.fromhex(expected_hash_hex)
    except (ValueError, TypeError):
        return False

    computed_hash = hashlib.pbkdf2_hmac(
        "sha256",
        plain_password.encode("utf-8"),
        salt_bytes,
        iterations,
    )
    return hmac.compare_digest(computed_hash, expected_hash)


def password_hash_fingerprint(password_hash: str) -> str:
    """Return a short non-reversible fingerprint of the current password hash."""
    return hashlib.sha256(password_hash.encode("utf-8")).hexdigest()[:16]


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode((segment + padding).encode("ascii"))


def _create_jwt(
    subject: str | int,
    extra_claims: dict[str, Any] | None = None,
    expires_delta: timedelta | None = None,
) -> str:
    if settings.JWT_ALGORITHM != "HS256":
        raise ValueError(f"Unsupported JWT algorithm: {settings.JWT_ALGORITHM}")

    now = datetime.now(UTC)
    delta = (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    expire = now + delta

    header = {"alg": settings.JWT_ALGORITHM, "typ": "JWT"}
    payload: dict[str, Any] = {
        **(extra_claims or {}),
        "sub": str(subject),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }

    encoded_header = _b64url_encode(
        json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    encoded_payload = _b64url_encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")
    signature = hmac.new(
        settings.JWT_SECRET_KEY.encode("utf-8"),
        signing_input,
        hashlib.sha256,
    ).digest()
    return f"{encoded_header}.{encoded_payload}.{_b64url_encode(signature)}"


def create_access_token(
    subject: str | int,
    extra_claims: dict[str, Any] | None = None,
    expires_delta: timedelta | None = None,
) -> str:
    """Create an HMAC-SHA256 signed JWT access token."""
    claims = {**(extra_claims or {}), "purpose": _ACCESS_PURPOSE}
    return _create_jwt(subject=subject, extra_claims=claims, expires_delta=expires_delta)


def create_password_reset_token(
    user_id: int,
    email: str,
    password_hash: str,
    expires_delta: timedelta | None = None,
) -> str:
    """Create a short-lived HMAC-SHA256 JWT dedicated to one-time password reset."""
    delta = (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=_PASSWORD_RESET_EXPIRE_MINUTES)
    )
    return _create_jwt(
        subject=user_id,
        extra_claims={
            "email": email.strip().lower(),
            "purpose": _PASSWORD_RESET_PURPOSE,
            "pwd_fp": password_hash_fingerprint(password_hash),
        },
        expires_delta=delta,
    )


def _decode_jwt(token: str, invalid_token_msg: str) -> dict[str, Any]:
    if not token or not isinstance(token, str):
        raise UnauthorizedException(invalid_token_msg)

    parts = token.split(".")
    if len(parts) != 3:
        raise UnauthorizedException(invalid_token_msg)

    encoded_header, encoded_payload, encoded_sig = parts
    try:
        header = json.loads(_b64url_decode(encoded_header).decode("utf-8"))
        payload = json.loads(_b64url_decode(encoded_payload).decode("utf-8"))
        provided_sig = _b64url_decode(encoded_sig)
    except (UnicodeDecodeError, UnicodeEncodeError, binascii.Error, json.JSONDecodeError) as exc:
        raise UnauthorizedException(invalid_token_msg) from exc

    if not isinstance(header, dict) or not isinstance(payload, dict):
        raise UnauthorizedException(invalid_token_msg)

    if header.get("alg") != settings.JWT_ALGORITHM or settings.JWT_ALGORITHM != "HS256":
        raise UnauthorizedException(invalid_token_msg)

    signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")
    expected_sig = hmac.new(
        settings.JWT_SECRET_KEY.encode("utf-8"),
        signing_input,
        hashlib.sha256,
    ).digest()

    if not hmac.compare_digest(expected_sig, provided_sig):
        raise UnauthorizedException(invalid_token_msg)

    exp = payload.get("exp")
    if isinstance(exp, bool) or not isinstance(exp, (int, float)):
        raise UnauthorizedException(invalid_token_msg)

    if datetime.now(UTC).timestamp() >= exp:
        raise UnauthorizedException(invalid_token_msg)

    sub = payload.get("sub")
    if sub is None or not str(sub).strip():
        raise UnauthorizedException(invalid_token_msg)

    return payload


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and validate an HMAC-SHA256 JWT access token."""
    invalid_token_msg = "Invalid or expired authentication token"  # noqa: S105
    payload = _decode_jwt(token, invalid_token_msg)
    if payload.get("purpose") != _ACCESS_PURPOSE:
        raise UnauthorizedException(invalid_token_msg)
    return payload


def decode_password_reset_token(token: str) -> dict[str, Any]:
    """Decode and validate a password-reset JWT, rejecting access tokens."""
    invalid_token_msg = "Invalid or expired password reset token"  # noqa: S105
    payload = _decode_jwt(token, invalid_token_msg)
    if payload.get("purpose") != _PASSWORD_RESET_PURPOSE:
        raise UnauthorizedException(invalid_token_msg)
    email = payload.get("email")
    pwd_fp = payload.get("pwd_fp")
    if (
        not isinstance(email, str)
        or not email.strip()
        or not isinstance(pwd_fp, str)
        or not pwd_fp.strip()
    ):
        raise UnauthorizedException(invalid_token_msg)
    return payload


def create_oauth_state_token(
    *,
    provider: str,
    mode: str,
    type_profil: str,
    frontend_origin: str,
    callback_url: str,
    nonce: str,
    expires_delta: timedelta | None = None,
) -> str:
    """Create a signed HMAC-SHA256 OAuth state JWT binding CSRF, PKCE-less nonce, and origin."""
    delta = (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=_OAUTH_STATE_EXPIRE_MINUTES)
    )
    return _create_jwt(
        subject=provider,
        extra_claims={
            "purpose": _OAUTH_STATE_PURPOSE,
            "provider": provider,
            "mode": mode,
            "type_profil": type_profil,
            "frontend_origin": frontend_origin,
            "callback_url": callback_url,
            "nonce": nonce,
        },
        expires_delta=delta,
    )


def decode_oauth_state_token(token: str) -> dict[str, Any]:
    """Decode and validate an OAuth state JWT."""
    invalid_token_msg = "Invalid or expired OAuth state"  # noqa: S105
    payload = _decode_jwt(token, invalid_token_msg)
    if payload.get("purpose") != _OAUTH_STATE_PURPOSE:
        raise UnauthorizedException(invalid_token_msg)
    for key in ("provider", "mode", "type_profil", "frontend_origin", "callback_url", "nonce"):
        value = payload.get(key)
        if not isinstance(value, str) or not value.strip():
            raise UnauthorizedException(invalid_token_msg)
    return payload


def create_oauth_exchange_code(
    *,
    user_id: int,
    provider: str,
    expires_delta: timedelta | None = None,
) -> str:
    """Create a short-lived one-time JWT exchange code returned to the frontend callback."""
    delta = (
        expires_delta
        if expires_delta is not None
        else timedelta(seconds=_OAUTH_EXCHANGE_EXPIRE_SECONDS)
    )
    return _create_jwt(
        subject=user_id,
        extra_claims={
            "purpose": _OAUTH_EXCHANGE_PURPOSE,
            "provider": provider,
            "jti": secrets.token_urlsafe(16),
        },
        expires_delta=delta,
    )


def decode_oauth_exchange_code(token: str) -> dict[str, Any]:
    """Decode and validate a one-time OAuth exchange code JWT."""
    invalid_token_msg = "Invalid or expired OAuth exchange code"  # noqa: S105
    payload = _decode_jwt(token, invalid_token_msg)
    if payload.get("purpose") != _OAUTH_EXCHANGE_PURPOSE:
        raise UnauthorizedException(invalid_token_msg)
    for key in ("provider", "jti"):
        value = payload.get(key)
        if not isinstance(value, str) or not value.strip():
            raise UnauthorizedException(invalid_token_msg)
    return payload
