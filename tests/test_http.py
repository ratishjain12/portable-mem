"""The hosted service end to end: MCP over Streamable HTTP with real bearer
tokens, and dashboard sign-in, against a real uvicorn server."""

import asyncio
import base64
import hashlib
import socket
import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from adapters.store.sqlite import SqliteStore
from adapters.vector.sqlite_vec import SqliteVecIndex
from api import create_app
from app import create_http_app
from auth import TokenVerifier
from client import call, connect_http
from config import Settings
from fake_oidc import ISSUER, FakeIssuer
from memory import MemoryService
from models import LOCAL_USER, NewMemory
from test_auth import mail

PUBLIC = "http://127.0.0.1"
CSRF = {"x-pm-csrf": "1"}


@pytest.fixture
def service(fake_embedder, tmp_path):
    return MemoryService(SqliteStore(tmp_path / "m.db"), fake_embedder, SqliteVecIndex(tmp_path / "m.db"))


@contextmanager
def serve(app):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(5)


def mcp(url, token, tool, **args):
    async def go():
        async with connect_http(f"{url}/mcp", token) as session:
            # Caught inside the session: escaping its task group would wrap
            # the error in an ExceptionGroup.
            try:
                return await call(session, tool, **args)
            except RuntimeError as e:
                return e

    result = asyncio.run(go())
    if isinstance(result, Exception):
        raise result
    return result


# --- MCP over HTTP, token mode ---


@pytest.fixture
def token_server(service):
    with serve(create_http_app(service, Settings(auth="token"))) as url:
        yield url


def test_mcp_requires_a_token(token_server):
    res = httpx.post(f"{token_server}/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert res.status_code == 401
    assert res.headers["www-authenticate"].startswith("Bearer")

    bad = httpx.post(f"{token_server}/mcp", headers={"Authorization": "Bearer pm_forged"}, json={})
    assert bad.status_code == 401


def test_token_decides_user_and_agent(token_server, service):
    store = service.store
    alice = store.create_user("alice@example.com")
    bob = store.create_user("bob@example.com")
    alice_token, _ = store.create_api_token(alice.id, "bot", "grok-bot")
    bob_token, _ = store.create_api_token(bob.id, "laptop", "cursor")

    memory_id = mcp(token_server, alice_token, "remember", content="Alice deploys with GitHub Actions")["id"]

    [memory] = mcp(token_server, alice_token, "recall", query="how does alice deploy?")
    # The client calls itself "mcp" in the handshake; the token says grok-bot.
    assert (memory["id"], memory["agent"]) == (memory_id, "grok-bot")
    assert mcp(token_server, bob_token, "recall", query="how does alice deploy?") == []
    assert mcp(token_server, bob_token, "forget", memory_id=memory_id) == {"deleted": False}
    assert service.get(memory_id, alice.id) is not None


def test_read_only_token_cannot_write(token_server, service):
    token, _ = service.store.create_api_token(LOCAL_USER, "reader", "dashboard-bot", read_only=True)

    with pytest.raises(RuntimeError, match="read-only"):
        mcp(token_server, token, "remember", content="should not be saved")
    assert mcp(token_server, token, "list_memories") == []


def test_same_server_serves_the_api_with_bearer_tokens(token_server, service):
    token, _ = service.store.create_api_token(LOCAL_USER, "script", "cli")
    service.remember(NewMemory("User prefers pnpm"))

    res = httpx.get(f"{token_server}/api/overview", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200 and res.json()["total"] == 1
    assert httpx.get(f"{token_server}/api/overview").status_code == 401


# --- MCP over HTTP, OAuth mode ---


@pytest.fixture
def issuer():
    return FakeIssuer()


def oidc_settings(public=PUBLIC):
    return Settings(
        auth="oidc", public_url=public, oidc_issuer=ISSUER, oidc_client_id="dashboard-client",
        oidc_client_secret="client-secret", oidc_audience=f"{public}/mcp", session_secret="x" * 32,
    )


def test_oauth_discovery_and_tokens(service, issuer):
    app = create_http_app(service, oidc_settings(), oidc=issuer.provider())
    with serve(app) as url:
        # Step 1 of the flow: a 401 that points at the resource metadata...
        res = httpx.post(f"{url}/mcp", json={})
        assert res.status_code == 401
        assert "resource_metadata=" in res.headers["www-authenticate"]
        # ...which names the authorization server.
        meta = httpx.get(f"{url}/.well-known/oauth-protected-resource/mcp").json()
        assert meta["resource"] == f"{PUBLIC}/mcp"
        assert meta["authorization_servers"] == [ISSUER]

        token = issuer.token(sub="google|123", aud=f"{PUBLIC}/mcp", client_id="https://claude.ai/oauth/mcp.json")
        memory_id = mcp(url, token, "remember", content="Signed in through OAuth")["id"]

        user = service.store.user_for_identity(ISSUER, "google|123", None, None)
        memory = service.get(memory_id, user.id)
        assert memory.agent == "claude.ai"
        assert service.get(memory_id, LOCAL_USER) is None

        wrong_audience = issuer.token(sub="google|123", aud="https://elsewhere.test/mcp")
        assert httpx.post(f"{url}/mcp", headers={"Authorization": f"Bearer {wrong_audience}"}, json={}).status_code == 401


# --- dashboard sign-in ---


def token_client(service):
    settings = Settings(auth="token")
    return TestClient(create_app(service, settings, TokenVerifier(service.store)), follow_redirects=False)


def test_dashboard_requires_sign_in(service):
    client = token_client(service)
    assert client.get("/auth/config").json() == {"auth": "token", "methods": ["token"]}
    assert client.get("/api/overview").status_code == 401
    assert client.get("/api/me").status_code == 401


def test_token_sign_in_session_and_logout(service):
    client = token_client(service)
    token, _ = service.store.create_api_token(LOCAL_USER, "me", "dashboard")
    memory = service.remember(NewMemory("User lives in Pune"))

    assert client.post("/auth/token-login", json={"token": token}).status_code == 403  # no CSRF header
    assert client.post("/auth/token-login", json={"token": "pm_wrong"}, headers=CSRF).status_code == 401
    res = client.post("/auth/token-login", json={"token": token}, headers=CSRF)
    assert res.status_code == 204
    cookie = res.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie

    assert client.get("/api/me").json()["user"]["id"] == LOCAL_USER
    assert client.delete(f"/api/memories/{memory.id}").status_code == 403  # cookie alone can't write
    assert client.delete(f"/api/memories/{memory.id}", headers=CSRF).status_code == 204

    assert client.post("/auth/logout", headers=CSRF).status_code == 204
    assert client.get("/api/me").status_code == 401


def test_read_only_token_cannot_sign_in(service):
    token, _ = service.store.create_api_token(LOCAL_USER, "bot", "grok-bot", read_only=True)
    assert token_client(service).post("/auth/token-login", json={"token": token}, headers=CSRF).status_code == 401


def test_sessions_are_confined_to_their_user(service):
    alice = service.store.create_user("alice@example.com")
    bob_token, _ = service.store.create_api_token(service.store.create_user("bob@example.com").id, "b", "dashboard")
    alices = service.remember(NewMemory("Alice's secret", user_id=alice.id))

    client = token_client(service)
    client.post("/auth/token-login", json={"token": bob_token}, headers=CSRF)

    assert client.get("/api/overview").json()["total"] == 0
    assert client.get(f"/api/memories/{alices.id}").status_code == 404
    assert client.delete(f"/api/memories/{alices.id}", headers=CSRF).status_code == 404
    assert service.get(alices.id, alice.id) is not None


def test_token_management(service):
    client = token_client(service)
    login, _ = service.store.create_api_token(LOCAL_USER, "me", "dashboard")
    client.post("/auth/token-login", json={"token": login}, headers=CSRF)

    created = client.post("/api/tokens", json={"name": "Grok bot", "agent": "grok-bot", "read_only": True}, headers=CSRF)
    assert created.status_code == 201
    body = created.json()
    assert body["token"].startswith("pm_") and body["record"]["read_only"]
    assert "hash" not in body["record"]

    ids = {t["id"] for t in client.get("/api/tokens").json()}
    assert body["record"]["id"] in ids
    assert client.delete(f"/api/tokens/{body['record']['id']}", headers=CSRF).status_code == 204
    assert service.store.verify_api_token(body["token"]) is None


def test_local_mode_needs_no_sign_in(service):
    client = TestClient(create_app(service))
    assert client.get("/auth/config").json() == {"auth": "none", "methods": []}
    assert client.get("/api/me").json()["user"]["id"] == LOCAL_USER


def test_oidc_sign_in_flow(service, issuer):
    settings = oidc_settings("http://testserver")
    oidc = issuer.provider()
    client = TestClient(create_app(service, settings, TokenVerifier(service.store, oidc, settings.oidc_audience), oidc), follow_redirects=False)

    start = client.get("/auth/login")
    assert start.status_code == 307
    location = urlparse(start.headers["location"])
    params = {k: v[0] for k, v in parse_qs(location.query).items()}
    assert f"{location.scheme}://{location.netloc}{location.path}" == f"{ISSUER}/authorize"
    assert (params["client_id"], params["redirect_uri"]) == ("dashboard-client", "http://testserver/auth/callback")
    assert params["code_challenge_method"] == "S256"

    # A forged callback (state from somewhere else) is refused.
    assert client.get("/auth/callback", params={"code": "c", "state": "forged"}).status_code == 400

    issuer.next_id_token = issuer.token(sub="github|42", aud="dashboard-client", nonce=params["nonce"], email="me@example.com")
    done = client.get("/auth/callback", params={"code": "the-code", "state": params["state"]})
    assert done.status_code == 303 and done.headers["location"] == "/"

    # PKCE: the verifier sent to the token endpoint hashes to the challenge sent to /authorize.
    sent = issuer.token_requests[-1]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(sent["code_verifier"].encode()).digest()).rstrip(b"=").decode()
    assert (sent["code"], challenge) == ("the-code", params["code_challenge"])

    me = client.get("/api/me").json()
    assert me["user"]["email"] == "me@example.com" and me["auth"] == "oidc"


def test_oidc_callback_refuses_disallowed_domain(service, issuer):
    settings = replace(oidc_settings("http://testserver"), allowed_email_domains=("acme.com",))
    oidc = issuer.provider()
    client = TestClient(create_app(service, settings, TokenVerifier(service.store, oidc), oidc), follow_redirects=False)
    params = {k: v[0] for k, v in parse_qs(urlparse(client.get("/auth/login").headers["location"]).query).items()}

    issuer.next_id_token = issuer.token(
        sub="google|7", aud="dashboard-client", nonce=params["nonce"], email=mail("eve", "gmail.com"), email_verified=True
    )
    res = client.get("/auth/callback", params={"code": "c", "state": params["state"]})
    assert res.status_code == 403 and mail("eve", "gmail.com") in res.json()["detail"]
    assert service.store.find_identity(ISSUER, "google|7") is None


def test_healthz_and_refuses_open_network_bind(service):
    with serve(create_http_app(service, Settings(auth="token"))) as url:
        assert httpx.get(f"{url}/healthz").json() == {"status": "ok"}
    with pytest.raises(ValueError, match="PORTABLE_MEM_AUTH=none"):
        create_http_app(service, Settings(), bind_host="0.0.0.0")


def test_oidc_callback_rejects_wrong_nonce(service, issuer):
    settings = oidc_settings("http://testserver")
    oidc = issuer.provider()
    client = TestClient(create_app(service, settings, TokenVerifier(service.store, oidc), oidc), follow_redirects=False)
    params = {k: v[0] for k, v in parse_qs(urlparse(client.get("/auth/login").headers["location"]).query).items()}

    issuer.next_id_token = issuer.token(sub="github|42", aud="dashboard-client", nonce="replayed")
    assert client.get("/auth/callback", params={"code": "c", "state": params["state"]}).status_code == 400
    assert client.get("/api/me").status_code == 401
