"""Turning credentials into a Caller.

Two kinds of bearer token are accepted, by both MCP and the HTTP API:
- personal API tokens (pm_...), created in the dashboard or with
  `portable-mem token create`, each bound to a user and an agent;
- OAuth access tokens (JWTs) issued by an OIDC provider, which is how MCP
  clients that only speak OAuth connect.

The dashboard signs in through the same provider (see api.py), then uses a
session cookie instead of a bearer token.
"""

import logging
import time
from urllib.parse import urlencode, urlparse

import httpx
import jwt
from mcp.server.auth.provider import AccessToken

from models import LOCAL_USER, Caller, User
from ports import AccountStore
from tokens import API_TOKEN_PREFIX

log = logging.getLogger(__name__)

READ = "memory:read"
WRITE = "memory:write"
# Asymmetric algorithms only: with HS256 the "public" key is the secret, and
# "none" means unsigned. Accepting either would let anyone mint tokens.
ALGORITHMS = {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "EdDSA"}
METADATA_TTL = 3600


class OIDCProvider:
    """The bits of an OpenID Connect provider we need: discovery, its signing
    keys, verifying its JWTs, and exchanging a login code for tokens."""

    def __init__(self, issuer: str, http: httpx.Client | None = None):
        self.issuer = issuer
        self.http = http or httpx.Client(timeout=10)
        self._metadata: dict | None = None
        self._metadata_at = 0.0
        self._keys: dict[str, jwt.PyJWK] = {}

    def metadata(self) -> dict:
        if self._metadata is None or time.time() - self._metadata_at > METADATA_TTL:
            res = self.http.get(f"{self.issuer.rstrip('/')}/.well-known/openid-configuration")
            res.raise_for_status()
            metadata = res.json()
            # The document must describe the issuer we were configured with;
            # otherwise any server could hand us someone else's keys.
            if metadata.get("issuer") != self.issuer:
                raise ValueError(f"discovery issuer {metadata.get('issuer')!r} != configured {self.issuer!r}")
            self._metadata, self._metadata_at = metadata, time.time()
        return self._metadata

    def _key(self, kid: str | None) -> jwt.PyJWK:
        if kid not in self._keys:
            # Providers rotate keys; an unknown kid means refetch once, not fail.
            res = self.http.get(self.metadata()["jwks_uri"])
            res.raise_for_status()
            self._keys = {k.get("kid"): jwt.PyJWK(k) for k in res.json()["keys"] if k.get("use", "sig") == "sig"}
        if kid not in self._keys:
            raise jwt.InvalidTokenError(f"unknown signing key {kid!r}")
        return self._keys[kid]

    def verify(self, token: str, audience: str, nonce: str | None = None) -> dict:
        header = jwt.get_unverified_header(token)
        if header.get("alg") not in ALGORITHMS:
            raise jwt.InvalidAlgorithmError(f"algorithm {header.get('alg')!r} not allowed")
        claims = jwt.decode(
            token,
            self._key(header.get("kid")),
            algorithms=[header["alg"]],
            audience=audience,
            issuer=self.issuer,
            leeway=30,
            options={"require": ["exp", "iss", "sub", "aud"]},
        )
        if nonce is not None and claims.get("nonce") != nonce:
            raise jwt.InvalidTokenError("nonce mismatch")
        return claims

    def authorize_url(self, client_id: str, redirect_uri: str, state: str, nonce: str, code_challenge: str) -> str:
        params = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": "openid email profile",
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        return f"{self.metadata()['authorization_endpoint']}?{urlencode(params)}"

    def exchange_code(self, code: str, redirect_uri: str, client_id: str, client_secret: str, code_verifier: str) -> dict:
        res = self.http.post(
            self.metadata()["token_endpoint"],
            data={"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri, "code_verifier": code_verifier},
            auth=(client_id, client_secret),
        )
        res.raise_for_status()
        return res.json()


def agent_for_client(client_id: str) -> str | None:
    """A client whose id is an https URL (a client ID metadata document) is
    identified by its domain, which only its owner can serve: `claude.ai`
    really is Claude. Opaque ids from dynamic registration prove nothing."""
    parsed = urlparse(client_id)
    return parsed.hostname if parsed.scheme == "https" and parsed.hostname else None


def can_write(scopes: list[str]) -> bool:
    # Tokens that use our scopes are held to them; tokens from providers that
    # don't issue them (many only grant openid/profile) get full access.
    if any(s.startswith("memory:") for s in scopes):
        return WRITE in scopes
    return True


class NotAdmitted(PermissionError):
    pass


def admit(accounts: AccountStore, claims: dict, allowed_domains: tuple[str, ...] = ()) -> User:
    """The account for a verified OIDC identity. An identity seen before is let
    in; a new one may create an account only with a verified email in an
    allowed domain, when domains are configured. Otherwise anyone who can sign
    in at the issuer (any Google account, say) would get an account.
    Removing someone is the identity provider's job: it stops issuing them tokens."""
    if user := accounts.find_identity(claims["iss"], claims["sub"]):
        return user
    if allowed_domains:
        email = str(claims.get("email") or "").lower()
        # Some providers (Cognito) send the boolean as a string.
        verified = claims.get("email_verified") in (True, "true")
        if not verified or email.rpartition("@")[2] not in allowed_domains:
            raise NotAdmitted(f"{email or 'this account'} is not allowed on this server")
    return accounts.user_for_identity(claims["iss"], claims["sub"], claims.get("email"), claims.get("name"))


class TokenVerifier:
    """Implements the MCP SDK's TokenVerifier protocol, so the SDK checks every
    request to /mcp with it; the dashboard API calls `verify` directly."""

    def __init__(
        self,
        accounts: AccountStore,
        oidc: OIDCProvider | None = None,
        audience: str | None = None,
        allowed_domains: tuple[str, ...] = (),
    ):
        self.accounts = accounts
        self.oidc = oidc
        self.audience = audience
        self.allowed_domains = allowed_domains

    async def verify_token(self, token: str) -> AccessToken | None:
        return self.verify(token)

    def verify(self, token: str) -> AccessToken | None:
        if token.startswith(API_TOKEN_PREFIX):
            record = self.accounts.verify_api_token(token)
            if record is None:
                return None
            return AccessToken(
                token=token,
                client_id=record.id,
                scopes=[READ] if record.read_only else [READ, WRITE],
                subject=record.user_id,
                claims={"agent": record.agent},
            )
        if self.oidc is None:
            return None
        try:
            claims = self.oidc.verify(token, self.audience)
            # Access tokens often carry no email; such a user signs in to the
            # dashboard once (ID token, with email) before connecting agents.
            user = admit(self.accounts, claims, self.allowed_domains)
        except Exception as e:
            log.info("rejected access token: %s", e)
            return None
        client_id = str(claims.get("client_id") or claims.get("azp") or "unknown")
        scopes = claims["scope"].split() if isinstance(claims.get("scope"), str) else list(claims.get("scp") or [])
        return AccessToken(
            token=token,
            client_id=client_id,
            scopes=scopes,
            expires_at=claims.get("exp"),
            subject=user.id,
            claims={"agent": agent_for_client(client_id), "iss": claims["iss"]},
        )


def caller_for(
    token: AccessToken | None, *, client_name: str | None, session_id: str | None, local_agent: str | None = None
) -> Caller:
    """No token means local mode (stdio, or HTTP with auth off): everything
    belongs to the local user and the agent comes from config, then from the
    client's self-reported name. With a token, the agent bound to the token
    wins; the self-reported name is only a fallback label."""
    if token is None:
        return Caller(LOCAL_USER, local_agent or client_name or "unknown", session_id)
    if not token.subject:
        raise PermissionError("verified token has no subject")
    agent = (token.claims or {}).get("agent") or client_name or token.client_id
    return Caller(token.subject, agent, session_id, can_write=can_write(token.scopes))
