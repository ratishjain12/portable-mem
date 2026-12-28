import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from adapters.store.sqlite import SqliteStore
from auth import NotAdmitted, TokenVerifier, admit, agent_for_client, caller_for, can_write
from fake_oidc import ISSUER, FakeIssuer
from models import LOCAL_USER

AUD = "https://mem.test/mcp"


@pytest.fixture
def issuer():
    return FakeIssuer()


@pytest.fixture
def store():
    return SqliteStore(":memory:")


def test_verifies_a_valid_token(issuer):
    claims = issuer.provider().verify(issuer.token(sub="u1"), AUD)
    assert (claims["iss"], claims["sub"]) == (ISSUER, "u1")


@pytest.mark.parametrize(
    "make, why",
    [
        (lambda i: i.token(aud="https://other.test/mcp"), "issued for another server"),
        (lambda i: i.token(exp_in=-120), "expired"),
        (lambda i: i.token(key=rsa.generate_private_key(public_exponent=65537, key_size=2048)), "forged signature"),
        (lambda i: jwt.encode({"iss": ISSUER, "sub": "u", "aud": AUD, "exp": int(time.time()) + 60}, "s" * 32, algorithm="HS256"), "symmetric alg"),
        (lambda i: jwt.encode({"iss": ISSUER, "sub": "u", "aud": AUD, "exp": int(time.time()) + 60}, None, algorithm="none"), "unsigned"),
        (lambda i: jwt.encode({"iss": "https://evil.test", "sub": "u", "aud": AUD, "exp": int(time.time()) + 60}, i.key, algorithm="RS256", headers={"kid": i.kid}), "wrong issuer"),
    ],
)
def test_rejects_bad_tokens(issuer, make, why):
    with pytest.raises(jwt.InvalidTokenError):
        issuer.provider().verify(make(issuer), AUD)


def test_key_rotation_refetches_keys_once(issuer):
    provider = issuer.provider()
    provider.verify(issuer.token(), AUD)
    provider.verify(issuer.token(), AUD)
    assert issuer.jwks_requests == 1

    issuer.rotate("key-2")
    provider.verify(issuer.token(), AUD)
    assert issuer.jwks_requests == 2


def test_nonce_must_match(issuer):
    token = issuer.token(aud="dashboard", nonce="n1")
    assert issuer.provider().verify(token, "dashboard", nonce="n1")
    with pytest.raises(jwt.InvalidTokenError):
        issuer.provider().verify(token, "dashboard", nonce="n2")


def test_api_token_becomes_caller_with_bound_agent(store):
    secret, record = store.create_api_token(LOCAL_USER, "bot", "grok-bot", read_only=True)
    token = TokenVerifier(store).verify(secret)

    caller = caller_for(token, client_name="something-else", session_id="s1")
    assert (caller.user_id, caller.agent, caller.session_id, caller.can_write) == (LOCAL_USER, "grok-bot", "s1", False)
    assert TokenVerifier(store).verify("pm_unknown") is None


def test_oauth_token_creates_user_and_names_the_client(store, issuer):
    verifier = TokenVerifier(store, issuer.provider(), AUD)
    token = verifier.verify(issuer.token(sub="g-123", email="a@x.com", client_id="https://claude.ai/oauth/client.json"))

    caller = caller_for(token, client_name="claude-code", session_id=None)
    assert caller.user_id.startswith("usr_") and caller.user_id == store.user_for_identity(ISSUER, "g-123", None, None).id
    assert caller.agent == "claude.ai"  # verified by domain beats the self-reported name

    dcr = verifier.verify(issuer.token(sub="g-123", azp="opaque-id-42"))
    assert caller_for(dcr, client_name="Cursor", session_id=None).agent == "Cursor"
    assert verifier.verify(issuer.token(aud="https://other.test")) is None


def mail(user, domain):
    return f"{user}@{domain}"


def test_allowed_domains_gate_new_accounts_only(store):
    domains = ("acme.com",)
    ok = admit(store, {"iss": ISSUER, "sub": "a", "email": mail("bob", "acme.com"), "email_verified": True}, domains)
    assert ok.email == mail("bob", "acme.com")

    for claims in [
        {"email": mail("bob", "acme.com"), "email_verified": False},  # unverified
        {"email": mail("eve", "gmail.com"), "email_verified": True},  # other domain
        {"email": "eve@notacme.com", "email_verified": True},  # suffix isn't the domain
        {},  # access tokens often carry no email
    ]:
        with pytest.raises(NotAdmitted):
            admit(store, {"iss": ISSUER, "sub": "new", **claims}, domains)

    # Already admitted: later tokens without an email still get in.
    assert admit(store, {"iss": ISSUER, "sub": "a"}, domains).id == ok.id
    assert admit(store, {"iss": ISSUER, "sub": "anyone"}).id.startswith("usr_")  # no domains: open


def test_verifier_refuses_unadmitted_identity(store, issuer):
    verifier = TokenVerifier(store, issuer.provider(), AUD, ("acme.com",))
    assert verifier.verify(issuer.token(sub="x", email=mail("eve", "gmail.com"), email_verified=True)) is None
    assert verifier.verify(issuer.token(sub="y", email=mail("amy", "acme.com"), email_verified=True)).subject.startswith("usr_")


def test_no_token_is_local_mode():
    assert caller_for(None, client_name="cursor", session_id=None, local_agent="claude-code").agent == "claude-code"
    assert caller_for(None, client_name="cursor", session_id=None).agent == "cursor"
    assert caller_for(None, client_name=None, session_id=None).user_id == LOCAL_USER


def test_helpers():
    assert agent_for_client("https://claude.ai/x.json") == "claude.ai"
    assert agent_for_client("http://claude.ai/x.json") is None
    assert agent_for_client("abc123") is None
    assert can_write(["memory:read", "memory:write"]) and not can_write(["memory:read"])
    assert can_write(["openid", "profile"])


def test_oidc_settings_validation():
    from config import load_settings

    env = {
        "PORTABLE_MEM_AUTH": "oidc", "PORTABLE_MEM_PUBLIC_URL": "https://mem.acme.com/", "PORTABLE_MEM_OIDC_ISSUER": ISSUER,
        "PORTABLE_MEM_OIDC_CLIENT_ID": "c", "PORTABLE_MEM_OIDC_CLIENT_SECRET": "s", "PORTABLE_MEM_SESSION_SECRET": "x",
        "PORTABLE_MEM_ALLOWED_EMAIL_DOMAINS": " Acme.com, @acme.io ,",
    }
    settings = load_settings(env)
    assert settings.allowed_email_domains == ("acme.com", "acme.io")
    assert settings.oidc_audience == "https://mem.acme.com/mcp"
    assert load_settings({**env, "PORTABLE_MEM_PUBLIC_URL": "http://localhost:8765"}).public_url
    with pytest.raises(ValueError, match="https"):
        load_settings({**env, "PORTABLE_MEM_PUBLIC_URL": "http://mem.acme.com"})
