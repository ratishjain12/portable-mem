"""One HTTP service for everything:

    /healthz                                 liveness, for load balancers and Docker
    /mcp                                     MCP over Streamable HTTP (agents)
    /.well-known/oauth-protected-resource/*  where OAuth clients find the identity provider
    /auth/*, /api/*                          dashboard sign-in and API
    /*                                       the dashboard UI

All of it resolves a request to the same Caller and the same MemoryService.
"""

import logging
from urllib.parse import urlparse

from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from api import WEB_DIST, create_app
from auth import OIDCProvider, TokenVerifier
from config import Settings
from memory import MemoryService
from server import create_mcp

log = logging.getLogger(__name__)
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def create_http_app(service: MemoryService, settings: Settings, bind_host: str = "127.0.0.1", oidc=None) -> Starlette:
    if settings.auth == "oidc":
        oidc = oidc or OIDCProvider(settings.oidc_issuer)
    if settings.auth == "none" and bind_host not in LOCAL_HOSTS:
        raise ValueError(
            f"refusing to listen on {bind_host} with PORTABLE_MEM_AUTH=none: anyone on the network "
            "could read and delete memories. Use token or oidc."
        )
    if settings.auth == "oidc" and not settings.allowed_email_domains:
        log.warning("PORTABLE_MEM_ALLOWED_EMAIL_DOMAINS is unset: anyone who can sign in at the issuer gets an account")
    verifier = (
        TokenVerifier(service.store, oidc, settings.oidc_audience, settings.allowed_email_domains)
        if settings.auth != "none"
        else None
    )

    # Which Host headers to accept. Checking it stops DNS rebinding: a web page
    # pointing its own domain at this server to read it through your browser.
    if bind_host in LOCAL_HOSTS:
        allowed_hosts, transport_security = LOCAL_HOSTS, None  # the SDK protects localhost itself
    elif settings.public_url:
        host = urlparse(settings.public_url).hostname
        allowed_hosts = {host}
        transport_security = TransportSecuritySettings(
            allowed_hosts=[host, f"{host}:*"], allowed_origins=[settings.public_url]
        )
    else:
        log.warning("listening on %s without PORTABLE_MEM_PUBLIC_URL: Host headers are not checked", bind_host)
        allowed_hosts, transport_security = None, TransportSecuritySettings(enable_dns_rebinding_protection=False)
    if not WEB_DIST.is_dir():
        log.warning("no UI build at %s; serving the API only (run `pnpm build` in web/)", WEB_DIST)

    mcp_app = create_mcp(service, settings, verifier).streamable_http_app(
        host=bind_host, transport_security=transport_security
    )
    api = create_app(service, settings, verifier, oidc, allowed_hosts)
    return Starlette(
        routes=[
            # Outside the API's Host check: probes call it by IP or localhost.
            Route("/healthz", lambda request: JSONResponse({"status": "ok"})),
            # Route (not Mount) keeps the full path, which the MCP app routes on.
            Route("/mcp", mcp_app),
            Route("/.well-known/oauth-protected-resource{rest:path}", mcp_app),
            Mount("/", app=api),
        ],
        # The MCP app's lifespan runs its session manager; a mounted app's
        # lifespan isn't run by Starlette, so the outer app runs it.
        lifespan=lambda app: mcp_app.router.lifespan_context(app),
    )
