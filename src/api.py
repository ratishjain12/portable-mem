"""HTTP API for the dashboard: a view over the same MemoryService the MCP
server uses, plus sign-in and token management.

Auth depends on PORTABLE_MEM_AUTH:
- none:  local mode, everything is the local user's; no sign-in.
- token: sign in by pasting a personal API token (self-hosting without an
         identity provider); scripts can send it as a bearer token.
- oidc:  sign in through the OIDC provider (Google, GitHub... are configured
         there); API tokens keep working for scripts.

The browser holds only an opaque session cookie (HttpOnly, so page scripts
can't read it); tokens never reach JavaScript.
"""

import base64
import hashlib
import hmac
from dataclasses import asdict
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from auth import NotAdmitted, OIDCProvider, TokenVerifier, admit, caller_for
from config import Settings
from memory import MemoryService
from models import KINDS, LOCAL_USER, Caller, Filter, NewActivity
from tokens import API_TOKEN_PREFIX, new_token, sign, unsign

DASHBOARD_AGENT = "dashboard"
WEB_DIST = Path(__file__).resolve().parent.parent / "web" / "dist"
SESSION_COOKIE = "pm_session"
LOGIN_COOKIE = "pm_login"
# Cookie-authenticated writes must carry this header. A cross-site form or
# fetch can't add a custom header without a CORS preflight, which this API
# never grants, so a malicious page can't make your browser delete memories.
CSRF_HEADER = "x-pm-csrf"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

Kind = Literal["episodic", "semantic", "procedural"]


class MemoryOut(BaseModel):
    id: str
    content: str
    kind: Kind
    scope: str
    agent: str | None
    created_at: str
    score: float | None = None


class MemoryPage(BaseModel):
    items: list[MemoryOut]
    next_cursor: str | None


class KindCounts(BaseModel):
    episodic: int
    semantic: int
    procedural: int


class Project(BaseModel):
    scope: str
    total: int
    kinds: KindCounts
    agents: list[str]
    first_at: str
    last_at: str


class Integration(BaseModel):
    agent: str
    memories: int
    kinds: KindCounts
    scopes: list[str]
    tools: dict[str, int]
    first_seen: str
    last_seen: str


class ActivityOut(BaseModel):
    id: int
    at: str
    agent: str
    tool: str
    scope: str | None
    detail: str | None
    results: int | None


class ActivityPage(BaseModel):
    items: list[ActivityOut]
    next_cursor: int | None


class Overview(BaseModel):
    total: int
    kinds: KindCounts
    projects: int
    integrations: int
    recent_activity: list[ActivityOut]


class UserOut(BaseModel):
    id: str
    email: str | None
    name: str | None


class Me(BaseModel):
    user: UserOut
    agent: str
    auth: str


class AuthConfig(BaseModel):
    auth: str
    methods: list[str]


class TokenLogin(BaseModel):
    token: str


class NewToken(BaseModel):
    name: str
    agent: str
    read_only: bool = False


class TokenOut(BaseModel):
    id: str
    name: str
    agent: str
    prefix: str
    read_only: bool
    created_at: str
    last_used_at: str | None


class CreatedToken(BaseModel):
    token: str
    record: TokenOut


def _pkce_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def create_app(
    service: MemoryService,
    settings: Settings = Settings(),
    verifier: TokenVerifier | None = None,
    oidc: OIDCProvider | None = None,
    allowed_hosts: set[str] | None = None,
) -> FastAPI:
    app = FastAPI(title="portable-mem", version="0.1.0")
    accounts = service.store
    if allowed_hosts:
        # Blocks DNS rebinding: a web page can't point its own hostname at
        # this server and read your memories through the browser.
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=sorted(allowed_hosts))

    def set_session(response: Response, user_id: str) -> None:
        response.set_cookie(
            SESSION_COOKIE,
            accounts.create_web_session(user_id, settings.session_ttl),
            max_age=settings.session_ttl,
            httponly=True,
            secure=settings.secure_cookies,
            samesite="lax",
        )

    def caller(request: Request) -> Caller:
        if settings.auth == "none":
            return Caller(LOCAL_USER, DASHBOARD_AGENT)
        header = request.headers.get("authorization", "")
        if header.lower().startswith("bearer ") and verifier is not None:
            if (token := verifier.verify(header[7:].strip())) is None:
                raise HTTPException(401, "invalid token")
            return caller_for(token, client_name=None, session_id=None)
        session = request.cookies.get(SESSION_COOKIE)
        if session and (user_id := accounts.web_session_user(session)):
            if request.method not in SAFE_METHODS and request.headers.get(CSRF_HEADER) != "1":
                raise HTTPException(403, "missing CSRF header")
            return Caller(user_id, DASHBOARD_AGENT)
        raise HTTPException(401, "not signed in")

    def writer(c: Caller = Depends(caller)) -> Caller:
        if not c.can_write:
            raise HTTPException(403, "this credential is read-only")
        return c

    # Handlers are async on purpose: each store holds one connection that isn't
    # safe to share across threads, and async handlers run one at a time on the
    # event loop. A pooled store would switch them to plain `def` (threadpool).

    # --- sign-in ---

    @app.get("/auth/config", response_model=AuthConfig)
    async def auth_config():
        methods = {"none": [], "token": ["token"], "oidc": ["oidc", "token"]}[settings.auth]
        return {"auth": settings.auth, "methods": methods}

    @app.post("/auth/token-login", status_code=204)
    async def token_login(body: TokenLogin, request: Request, response: Response):
        # Login CSRF: without this, a page could sign you in as its author.
        if request.headers.get(CSRF_HEADER) != "1":
            raise HTTPException(403, "missing CSRF header")
        if settings.auth == "none" or not body.token.startswith(API_TOKEN_PREFIX):
            raise HTTPException(400, "token sign-in is not available")
        record = accounts.verify_api_token(body.token.strip())
        # A read-only token is meant for a bot; the dashboard can delete things.
        if record is None or record.read_only:
            raise HTTPException(401, "invalid token")
        set_session(response, record.user_id)

    @app.get("/auth/login", include_in_schema=False)
    async def login():
        if oidc is None:
            raise HTTPException(404)
        state, nonce, code_verifier = new_token(), new_token(), new_token()
        response = RedirectResponse(
            oidc.authorize_url(
                settings.oidc_client_id, f"{settings.public_url}/auth/callback", state, nonce, _pkce_challenge(code_verifier)
            )
        )
        # The login attempt survives the round trip to the provider in a
        # signed, short-lived cookie: no server-side state to share between
        # instances. SameSite=Lax still sends it on the provider's redirect back.
        response.set_cookie(
            LOGIN_COOKIE,
            sign({"state": state, "nonce": nonce, "verifier": code_verifier}, settings.session_secret, ttl=600),
            max_age=600,
            httponly=True,
            secure=settings.secure_cookies,
            samesite="lax",
        )
        return response

    @app.get("/auth/callback", include_in_schema=False)
    async def callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None):
        if oidc is None:
            raise HTTPException(404)
        attempt = unsign(request.cookies.get(LOGIN_COOKIE, ""), settings.session_secret)
        if error or not code or not state or attempt is None or not hmac.compare_digest(state, attempt["state"]):
            raise HTTPException(400, f"sign-in failed: {error or 'invalid or expired login attempt'}")
        try:
            tokens = oidc.exchange_code(
                code, f"{settings.public_url}/auth/callback", settings.oidc_client_id,
                settings.oidc_client_secret, attempt["verifier"],
            )
            claims = oidc.verify(tokens["id_token"], audience=settings.oidc_client_id, nonce=attempt["nonce"])
        except Exception as e:
            raise HTTPException(400, "sign-in failed: could not verify the identity provider's response") from e
        try:
            user = admit(accounts, claims, settings.allowed_email_domains)
        except NotAdmitted as e:
            raise HTTPException(403, f"sign-in refused: {e}") from e
        response = RedirectResponse("/", status_code=303)
        set_session(response, user.id)
        response.delete_cookie(LOGIN_COOKIE)
        return response

    @app.post("/auth/logout", status_code=204)
    async def logout(request: Request, response: Response):
        if request.headers.get(CSRF_HEADER) != "1":
            raise HTTPException(403, "missing CSRF header")
        if session := request.cookies.get(SESSION_COOKIE):
            accounts.delete_web_session(session)
        response.delete_cookie(SESSION_COOKIE)

    @app.get("/api/me", response_model=Me)
    async def me(c: Caller = Depends(caller)):
        user = accounts.get_user(c.user_id)
        return {"user": asdict(user), "agent": c.agent, "auth": settings.auth}

    # --- tokens ---

    @app.get("/api/tokens", response_model=list[TokenOut])
    async def tokens(c: Caller = Depends(writer)):
        return [asdict(t) for t in accounts.list_api_tokens(c.user_id)]

    @app.post("/api/tokens", response_model=CreatedToken, status_code=201)
    async def create_token(body: NewToken, c: Caller = Depends(writer)):
        secret, record = accounts.create_api_token(c.user_id, body.name.strip(), body.agent.strip(), body.read_only)
        return {"token": secret, "record": asdict(record)}

    @app.delete("/api/tokens/{token_id}", status_code=204)
    async def revoke_token(token_id: str, c: Caller = Depends(writer)):
        if not accounts.revoke_api_token(token_id, c.user_id):
            raise HTTPException(404, "token not found")

    # --- memories ---

    @app.get("/api/overview", response_model=Overview)
    async def overview(c: Caller = Depends(caller)):
        projects = service.projects(c.user_id)
        kinds = {k: sum(p["kinds"][k] for p in projects) for k in KINDS}
        return {
            "total": sum(kinds.values()),
            "kinds": kinds,
            "projects": len(projects),
            "integrations": len(service.integrations(c.user_id)),
            "recent_activity": [a.to_dict() for a in service.activity(limit=10, user_id=c.user_id)],
        }

    @app.get("/api/projects", response_model=list[Project])
    async def projects(c: Caller = Depends(caller)):
        return service.projects(c.user_id)

    @app.get("/api/memories", response_model=MemoryPage)
    async def memories(
        c: Caller = Depends(caller),
        q: str | None = None,
        scope: str | None = None,
        kind: Kind | None = None,
        agent: str | None = None,
        cursor: str | None = None,
        limit: int = Query(50, ge=1, le=200),
    ):
        # Exact scope: a project page shows that project, not global as well.
        filter = Filter(user_id=c.user_id, scope=scope, kind=kind, agent=agent, include_global=False)
        if q:
            # Search results are ranked, not chronological: one page, no cursor.
            return {"items": [asdict(m) for m in service.recall(q, filter, limit)], "next_cursor": None}
        try:
            items, next_cursor = service.page(filter, limit, cursor)
        except ValueError as e:
            raise HTTPException(400, "invalid cursor") from e
        return {"items": [asdict(m) for m in items], "next_cursor": next_cursor}

    @app.get("/api/memories/{memory_id}", response_model=MemoryOut)
    async def memory(memory_id: str, c: Caller = Depends(caller)):
        if (m := service.get(memory_id, c.user_id)) is None:
            raise HTTPException(404, "memory not found")
        return asdict(m)

    @app.delete("/api/memories/{memory_id}", status_code=204)
    async def forget(memory_id: str, c: Caller = Depends(writer)):
        if not service.forget(memory_id, c.user_id):
            raise HTTPException(404, "memory not found")
        service.record(NewActivity(c.agent, "forget", detail=memory_id, results=1, user_id=c.user_id))

    @app.get("/api/integrations", response_model=list[Integration])
    async def integrations(c: Caller = Depends(caller)):
        return service.integrations(c.user_id)

    @app.get("/api/activity", response_model=ActivityPage)
    async def activity(
        c: Caller = Depends(caller),
        agent: str | None = None,
        before: int | None = None,
        limit: int = Query(50, ge=1, le=200),
    ):
        items = service.activity(agent, limit, before, c.user_id)
        return {"items": [a.to_dict() for a in items], "next_cursor": items[-1].id if len(items) == limit else None}

    if WEB_DIST.is_dir():
        app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

        # Client-side routes (/projects/x) must all return index.html.
        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str):
            if path.startswith(("api/", "auth/")):
                raise HTTPException(404)
            file = (WEB_DIST / path).resolve()
            if path and file.is_file() and file.is_relative_to(WEB_DIST):
                return FileResponse(file)
            return FileResponse(WEB_DIST / "index.html")

    return app
