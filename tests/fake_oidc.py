"""A fake OpenID Connect provider: real RS256 signatures, discovery and JWKS,
served through httpx.MockTransport so no network is involved."""

import json
import time
from urllib.parse import parse_qs

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from auth import OIDCProvider

ISSUER = "https://idp.test"


class FakeIssuer:
    def __init__(self, kid: str = "key-1"):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = kid
        self.jwks_requests = 0
        self.token_requests: list[dict] = []
        self.next_id_token: str | None = None

    def rotate(self, kid: str) -> None:
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = kid

    def token(self, sub: str = "user-1", aud: str = "https://mem.test/mcp", exp_in: int = 300, key=None, **claims) -> str:
        now = int(time.time())
        payload = {"iss": ISSUER, "sub": sub, "aud": aud, "iat": now, "exp": now + exp_in, **claims}
        return jwt.encode(payload, key or self.key, algorithm="RS256", headers={"kid": self.kid})

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/.well-known/openid-configuration":
            return httpx.Response(200, json={
                "issuer": ISSUER,
                "authorization_endpoint": f"{ISSUER}/authorize",
                "token_endpoint": f"{ISSUER}/token",
                "jwks_uri": f"{ISSUER}/jwks",
            })
        if path == "/jwks":
            self.jwks_requests += 1
            jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
            return httpx.Response(200, json={"keys": [{**jwk, "kid": self.kid, "use": "sig", "alg": "RS256"}]})
        if path == "/token":
            self.token_requests.append({k: v[0] for k, v in parse_qs(request.content.decode()).items()})
            return httpx.Response(200, json={"access_token": "unused", "id_token": self.next_id_token})
        return httpx.Response(404)

    def provider(self) -> OIDCProvider:
        return OIDCProvider(ISSUER, http=httpx.Client(transport=httpx.MockTransport(self._handle)))
