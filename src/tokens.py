"""Random credentials and their storage form, shared by the stores and auth."""

import base64
import hashlib
import hmac
import json
import secrets
import time

API_TOKEN_PREFIX = "pm_"


def new_token(prefix: str = "") -> str:
    return prefix + secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    # Tokens are 256 random bits, so a fast hash is enough: there is nothing to
    # brute-force, unlike a password. A database leak exposes no usable token.
    return hashlib.sha256(token.encode()).hexdigest()


def sign(data: dict, secret: str, ttl: int) -> str:
    """A tamper-proof, expiring value for a cookie (used for the OIDC login
    state, which must survive the round trip to the identity provider)."""
    body = base64.urlsafe_b64encode(json.dumps({**data, "exp": int(time.time()) + ttl}).encode()).decode()
    mac = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{mac}"


def unsign(value: str, secret: str) -> dict | None:
    body, _, mac = value.rpartition(".")
    expected = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    if not body or not hmac.compare_digest(mac, expected):
        return None
    data = json.loads(base64.urlsafe_b64decode(body))
    return data if data.get("exp", 0) > time.time() else None
