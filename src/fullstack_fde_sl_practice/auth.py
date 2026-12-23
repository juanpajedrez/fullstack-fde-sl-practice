"""Signed, expiring tokens tied to an ID in approvers.csv.

This stands in for company single sign-on. The token proves who the caller is;
whether that person may decide on a given quote is checked in DecisionService.
"""

import hashlib
import hmac
import time

MIN_SECRET_LENGTH = 32


class AuthError(Exception):
    pass


def check_secret(secret: str) -> None:
    if len(secret) < MIN_SECRET_LENGTH:
        raise AuthError(f"AUTH_SECRET must be set to at least {MIN_SECRET_LENGTH} characters")


def _sign(secret: str, payload: str) -> str:
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def issue_token(secret: str, user_id: str, ttl_seconds: int = 8 * 3600) -> str:
    check_secret(secret)
    payload = f"{user_id}.{int(time.time()) + ttl_seconds}"
    return f"{payload}.{_sign(secret, payload)}"


def verify_token(secret: str, token: str) -> str:
    """Return the user ID, or raise AuthError."""
    payload, _, signature = token.rpartition(".")
    if not hmac.compare_digest(_sign(secret, payload).encode(), signature.encode()):
        raise AuthError("invalid token")
    user_id, _, expires = payload.rpartition(".")
    if int(expires) < time.time():
        raise AuthError("token has expired")
    return user_id
