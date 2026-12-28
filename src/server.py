"""The MCP server: tools over stdio (local) or Streamable HTTP (hosted, see
app.py), plus admin commands.

    portable-mem                     MCP over stdio (what local clients spawn)
    portable-mem http                MCP + dashboard + API over HTTP
    portable-mem reindex             rebuild vectors, e.g. after changing embedding model
    portable-mem user create --email you@example.com
    portable-mem token create --agent grok-bot [--user <id>] [--read-only]
    portable-mem token list [--user <id>]
    portable-mem token revoke <token id> [--user <id>]
"""

import argparse
import json
import logging
import os
import sys

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from auth import caller_for
from config import Settings, build_service, load_settings
from memory import MemoryService
from models import LOCAL_USER, Caller, Filter, NewActivity, NewMemory


def resolve_caller(ctx: Context, settings: Settings) -> Caller:
    params = ctx.session.client_params
    headers = ctx.headers or {}
    return caller_for(
        get_access_token(),
        # Self-reported by the client in the MCP handshake: a label, not proof.
        client_name=params.client_info.name if params else None,
        # Assigned by the server per connection over HTTP; absent on stdio.
        session_id=headers.get("mcp-session-id"),
        local_agent=settings.agent,
    )


def create_mcp(service: MemoryService, settings: Settings, token_verifier=None) -> MCPServer:
    auth = None
    if token_verifier is not None:
        auth = AuthSettings(
            # With OIDC, clients that only speak OAuth discover the provider
            # through /.well-known/oauth-protected-resource. Token-only mode
            # has no provider to advertise: clients send the header directly.
            issuer_url=settings.oidc_issuer or settings.public_url or "http://localhost",
            resource_server_url=settings.mcp_url if settings.auth == "oidc" else None,
            # The verifier checks the audience itself (OIDCProvider.verify).
            validate_token_resource=False if settings.auth == "oidc" else None,
        )
    mcp = MCPServer("portable-mem", token_verifier=token_verifier, auth=auth)

    @mcp.tool()
    def remember(content: str, ctx: Context, kind: str = "semantic", scope: str = "global") -> dict:
        """Save a memory that should persist across sessions and agents.

        Store one self-contained fact per call, written so it makes sense with no
        surrounding conversation ("User prefers pnpm over npm", not "they prefer it").

        kind: "semantic" for facts and preferences, "episodic" for what happened
        (events, outcomes, decisions), "procedural" for rules on how to work.
        scope: "global", or "project:<name>" for facts that only apply to one project.
        """
        caller = resolve_caller(ctx, settings)
        if not caller.can_write:
            raise ToolError("this credential is read-only")
        try:
            new = NewMemory(content, kind=kind, scope=scope, agent=caller.agent, user_id=caller.user_id)
        except ValueError as e:
            # ToolError's message reaches the model so it can fix its call. Any
            # other exception is treated as a crash and its text (which may hold
            # internals like connection strings) stays in the server log.
            raise ToolError(str(e)) from e
        memory = service.remember(new)
        service.record(NewActivity(caller.agent, "remember", scope=scope, detail=memory.id, results=1, user_id=caller.user_id))
        return {"id": memory.id}

    @mcp.tool()
    def recall(query: str, ctx: Context, scope: str | None = None, kind: str | None = None, limit: int = 5) -> list[dict]:
        """Search saved memories by meaning and keywords. Use before answering
        questions that may depend on the user's preferences, past work, or project facts.

        A project scope also returns global memories.
        """
        caller = resolve_caller(ctx, settings)
        memories = service.recall(query, Filter(user_id=caller.user_id, scope=scope, kind=kind), limit)
        service.record(
            NewActivity(caller.agent, "recall", scope=scope, detail=query, results=len(memories), user_id=caller.user_id)
        )
        return [m.to_dict() for m in memories]

    @mcp.tool()
    def list_memories(ctx: Context, scope: str | None = None, kind: str | None = None, limit: int = 50) -> list[dict]:
        """List the most recent memories, optionally filtered by scope and kind."""
        caller = resolve_caller(ctx, settings)
        memories = service.list(Filter(user_id=caller.user_id, scope=scope, kind=kind), limit)
        service.record(
            NewActivity(caller.agent, "list_memories", scope=scope, results=len(memories), user_id=caller.user_id)
        )
        return [m.to_dict() for m in memories]

    @mcp.tool()
    def forget(memory_id: str, ctx: Context) -> dict:
        """Delete a memory by id, e.g. when the user says it is wrong or outdated."""
        caller = resolve_caller(ctx, settings)
        if not caller.can_write:
            raise ToolError("this credential is read-only")
        deleted = service.forget(memory_id, caller.user_id)
        service.record(NewActivity(caller.agent, "forget", detail=memory_id, results=int(deleted), user_id=caller.user_id))
        return {"deleted": deleted}

    return mcp


def _print(data) -> None:
    print(json.dumps(data, indent=2, default=str))


def main() -> None:
    parser = argparse.ArgumentParser(prog="portable-mem", description="Portable memory layer for AI agents.")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("serve", help="MCP over stdio (default)")
    http = sub.add_parser("http", help="MCP, dashboard and API over HTTP")
    http.add_argument("--host", default="127.0.0.1")
    http.add_argument("--port", type=int, default=8765)
    sub.add_parser("reindex", help="rebuild the vector index")

    user = sub.add_parser("user", help="manage users").add_subparsers(dest="action", required=True)
    p = user.add_parser("create")
    p.add_argument("--email")
    p.add_argument("--name")

    token = sub.add_parser("token", help="manage personal API tokens").add_subparsers(dest="action", required=True)
    p = token.add_parser("create")
    p.add_argument("--agent", required=True, help="the client this token is for, e.g. grok-bot")
    p.add_argument("--name", help="a label; defaults to the agent")
    p.add_argument("--user", default=LOCAL_USER)
    p.add_argument("--read-only", action="store_true")
    for action in ("list", "revoke"):
        p = token.add_parser(action)
        if action == "revoke":
            p.add_argument("id")
        p.add_argument("--user", default=LOCAL_USER)

    args = parser.parse_args()
    # stdout is the MCP stdio channel; anything else printed there corrupts it.
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    command = args.command or "serve"

    if command == "serve":
        create_mcp(build_service(), load_settings()).run()
    elif command == "http":
        import uvicorn

        from app import create_http_app

        settings = load_settings()
        uvicorn.run(
            create_http_app(build_service(), settings, bind_host=args.host),
            host=args.host,
            port=args.port,
            # Behind a TLS proxy, trust its X-Forwarded-* headers so the
            # client's address and scheme are the real ones.
            proxy_headers=True,
            forwarded_allow_ips=os.environ.get("PORTABLE_MEM_FORWARDED_ALLOW_IPS", "127.0.0.1"),
        )
    elif command == "reindex":
        print(f"reindexed {build_service(check_index=False).reindex()} memories", file=sys.stderr)
    elif command == "user":
        _print(build_service(check_index=False).store.create_user(args.email, args.name).__dict__)
    elif command == "token":
        accounts = build_service(check_index=False).store
        if accounts.get_user(args.user) is None:
            sys.exit(f"no user {args.user!r}; create one with `portable-mem user create`")
        if args.action == "create":
            secret, record = accounts.create_api_token(args.user, args.name or args.agent, args.agent, args.read_only)
            print("Token (shown once, store it now):", secret, file=sys.stderr)
            _print({"token": secret, **record.__dict__})
        elif args.action == "list":
            _print([t.__dict__ for t in accounts.list_api_tokens(args.user)])
        else:
            _print({"revoked": accounts.revoke_api_token(args.id, args.user)})


if __name__ == "__main__":
    main()
