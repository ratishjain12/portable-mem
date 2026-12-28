"""A minimal MCP client for portable-mem. It spawns the server over stdio, or
connects to a remote one over HTTP, and calls its tools, the same way
Claude Code, Cursor or Claude Desktop do.

    portable-mem-client tools
    portable-mem-client remember "User prefers pnpm" --kind semantic --scope global
    portable-mem-client recall "package manager" --scope project:mem
    portable-mem-client list
    portable-mem-client forget <id>

Over stdio the server is configured by the same PORTABLE_MEM_* environment
variables. For a remote server pass --url (or PORTABLE_MEM_URL) and --token
(or PORTABLE_MEM_TOKEN):

    portable-mem-client --url https://mem.example.com/mcp --token pm_... recall "deploys"
"""

import argparse
import asyncio
import json
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx2
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client


@asynccontextmanager
async def connect_http(url: str, token: str | None = None) -> AsyncIterator[ClientSession]:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with httpx2.AsyncClient(headers=headers, timeout=30) as http:
        async with streamable_http_client(url, http_client=http) as (read, write, *_):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session


@asynccontextmanager
async def connect(env: dict[str, str] | None = None) -> AsyncIterator[ClientSession]:
    # MCP stdio: the client owns the server process and talks JSON-RPC over
    # its stdin/stdout. Server logs go to stderr, which is why the server must
    # never print to stdout.
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "server"],
        env={"PORTABLE_MEM_AGENT": "cli", **os.environ, **(env or {})},
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            # The handshake: client and server agree on protocol version and
            # capabilities before any tool call.
            await session.initialize()
            yield session


async def call(session: ClientSession, tool: str, **arguments):
    result = await session.call_tool(tool, {k: v for k, v in arguments.items() if v is not None})
    if result.is_error:
        raise RuntimeError(f"{tool} failed: {result.content[0].text}")
    # Tools returning a list come back as structured content wrapped in
    # {"result": ...}; tools returning a dict come back as JSON text.
    if result.structured_content is not None:
        return result.structured_content.get("result", result.structured_content)
    return json.loads(result.content[0].text)


async def run(args: argparse.Namespace):
    url = args.url or os.environ.get("PORTABLE_MEM_URL")
    token = args.token or os.environ.get("PORTABLE_MEM_TOKEN")
    async with connect_http(url, token) if url else connect() as session:
        if args.command == "tools":
            return [{"name": t.name, "description": (t.description or "").split("\n")[0]} for t in (await session.list_tools()).tools]
        if args.command == "remember":
            return await call(session, "remember", content=args.content, kind=args.kind, scope=args.scope)
        if args.command == "recall":
            return await call(session, "recall", query=args.query, scope=args.scope, kind=args.kind, limit=args.limit)
        if args.command == "list":
            return await call(session, "list_memories", scope=args.scope, kind=args.kind, limit=args.limit)
        if args.command == "forget":
            return await call(session, "forget", memory_id=args.id)


def main() -> None:
    parser = argparse.ArgumentParser(prog="portable-mem-client", description=__doc__.split("\n\n")[0])
    parser.add_argument("--url", help="remote server, e.g. https://mem.example.com/mcp")
    parser.add_argument("--token", help="API or OAuth access token for --url")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("tools", help="list the server's tools")

    p = sub.add_parser("remember", help="save a memory")
    p.add_argument("content")
    p.add_argument("--kind", choices=["semantic", "episodic", "procedural"])
    p.add_argument("--scope")

    for name, help in [("recall", "search memories"), ("list", "list recent memories")]:
        p = sub.add_parser(name, help=help)
        if name == "recall":
            p.add_argument("query")
        p.add_argument("--scope")
        p.add_argument("--kind", choices=["semantic", "episodic", "procedural"])
        p.add_argument("--limit", type=int)

    p = sub.add_parser("forget", help="delete a memory by id")
    p.add_argument("id")

    print(json.dumps(asyncio.run(run(parser.parse_args())), indent=2))


if __name__ == "__main__":
    main()
