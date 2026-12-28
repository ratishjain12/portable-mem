# portable-mem

A portable memory layer for AI agents, exposed over MCP. Every agent you connect shares the same memory; storage, vector search and embeddings are swappable adapters.

## Self-host

One container (MCP, dashboard, API) plus Postgres, with optional automatic HTTPS:

```bash
cd deploy && cp .env.example .env   # fill in: Postgres password, embeddings API, public URL, auth
docker compose --profile tls up -d
```

Embeddings come from any OpenAI-compatible API; no model runs or downloads on the server. Full guide, including identity provider setup, backups and upgrades: [docs/self-hosting.md](docs/self-hosting.md).

## Run

```bash
uv sync
uv run pytest
uv run portable-mem             # MCP server over stdio
uv run portable-mem http        # MCP + dashboard + API over HTTP (needs --extra http)
uv run portable-mem reindex     # rebuild vectors, e.g. after changing embedding model
```

Server-backed adapters (Postgres, Qdrant) are tested against containers:

```bash
docker compose up -d
PORTABLE_MEM_TEST_PG_URL=postgresql://mem:mem@localhost:54329/mem \
PORTABLE_MEM_TEST_QDRANT_URL=http://localhost:63333 uv run pytest
```

## Architecture

```
app.py      one HTTP service: /mcp · /.well-known/oauth-protected-resource · /auth · /api · UI
    │
server.py (MCP tools)        api.py (dashboard API)  ←  web/ (React UI)
    │                            │
auth.py     credentials → Caller(user, agent, session): API tokens, OIDC JWTs
    │
memory.py   remember / recall / forget, RRF fusion of keyword + vector results
    │
ports.py    Embedder · MemoryStore · AccountStore · VectorIndex   (interfaces)
    │
adapters/
  store/      sqlite.py (FTS5) · postgres.py (tsvector)
  vector/     sqlite_vec.py · pgvector.py · qdrant.py
  embedder/   fastembed.py · openai.py (any OpenAI-compatible API)
```

- `MemoryStore` is the source of truth and does keyword search. `VectorIndex` holds derived data and can always be rebuilt from the store with `reindex`.
- The index records which embedding model built it; starting with a different model is refused until you reindex.
- Every adapter must pass the contract suite in `tests/contract/`. To add one, implement the interface, register it in `config.py` and `tests/conftest.py`.
- Every memory belongs to a user, and every query is confined to one. Identity comes from the transport (env var on stdio, token over HTTP), never from tool arguments. See [docs/auth.md](docs/auth.md).

## Configure

Copy `.env.example` to `.env` and run with `uv run --env-file .env portable-mem ...`, or set the variables directly.

| Env var | Default | |
|---|---|---|
| `PORTABLE_MEM_STORE` | `sqlite` | `sqlite` · `postgres` |
| `PORTABLE_MEM_STORE_URL` | `~/.portable-mem/memory.db` | file path, or `postgresql://...` |
| `PORTABLE_MEM_VECTOR` | `sqlite-vec` | `sqlite-vec` · `pgvector` · `qdrant` · `none` (keyword-only) |
| `PORTABLE_MEM_VECTOR_URL` | store URL; qdrant: `http://localhost:6333` | qdrant also takes `:memory:` or a directory |
| `PORTABLE_MEM_QDRANT_COLLECTION` | `portable_mem` | |
| `QDRANT_API_KEY` | | Qdrant Cloud |
| `PORTABLE_MEM_EMBEDDER` | `fastembed:BAAI/bge-small-en-v1.5` | `<provider>:<model>`; `fastembed` is local (extra `fastembed`, in the dev group), `openai` any OpenAI-compatible API |
| `OPENAI_BASE_URL`, `OPENAI_API_KEY` | `https://api.openai.com/v1` | for `openai:` embedders |
| `PORTABLE_MEM_AGENT` | client's self-reported name | stdio only: the agent recorded for this client. Over HTTP the token decides |
| `PORTABLE_MEM_AUTH` | `none` | `none` (local) · `token` (API tokens) · `oidc` (API tokens + OAuth) |
| `PORTABLE_MEM_PUBLIC_URL` | | e.g. `https://mem.example.com`; required for `oidc`, restricts accepted `Host` headers |
| `PORTABLE_MEM_OIDC_ISSUER` | | your identity provider, e.g. `https://you.us.auth0.com/` |
| `PORTABLE_MEM_OIDC_CLIENT_ID`, `_CLIENT_SECRET` | | the dashboard's OIDC client |
| `PORTABLE_MEM_OIDC_AUDIENCE` | `<public url>/mcp` | audience MCP access tokens must carry |
| `PORTABLE_MEM_SESSION_SECRET` | | signs the short-lived login cookie (`oidc`) |
| `PORTABLE_MEM_ALLOWED_EMAIL_DOMAINS` | anyone | `oidc`: domains whose verified emails may create an account, e.g. `acme.com,acme.io` |
| `PORTABLE_MEM_FORWARDED_ALLOW_IPS` | `127.0.0.1` | proxies whose `X-Forwarded-*` headers are trusted |

Postgres + pgvector, or any store with Qdrant:

```bash
uv sync --extra postgres --extra qdrant     # psycopg, qdrant-client (only what you use)
PORTABLE_MEM_STORE=postgres PORTABLE_MEM_STORE_URL=postgresql://mem:mem@localhost:54329/mem \
PORTABLE_MEM_VECTOR=pgvector uv run portable-mem
PORTABLE_MEM_VECTOR=qdrant PORTABLE_MEM_VECTOR_URL=http://localhost:63333 uv run portable-mem
```

OpenAI-compatible embeddings (OpenAI, Ollama, LM Studio, vLLM, ...):

```bash
uv sync --extra openai
PORTABLE_MEM_EMBEDDER=openai:text-embedding-3-small OPENAI_API_KEY=... uv run portable-mem reindex
# Ollama:
PORTABLE_MEM_EMBEDDER=openai:nomic-embed-text OPENAI_BASE_URL=http://localhost:11434/v1 uv run portable-mem reindex
```

## Try it with the bundled client

`portable-mem-client` spawns the server over stdio, exactly as an agent would, and calls its tools:

```bash
uv run portable-mem-client tools
uv run portable-mem-client remember "User prefers pnpm for Node projects"
uv run portable-mem-client recall "favourite package manager"
uv run portable-mem-client list --scope project:mem
uv run portable-mem-client forget <id>
```

The same `PORTABLE_MEM_*` variables pick the backend. `tests/test_mcp_e2e.py` uses this client to run the full lifecycle over MCP against every backend stack.

## Connect a client

Claude Code, in this repo: `.mcp.json` registers the server for the project (Claude Code asks you to approve it on first use).

Claude Code, everywhere (user scope):

```bash
claude mcp add --scope user portable-mem -e PORTABLE_MEM_AGENT=claude-code -- uv --directory /Users/mac/Desktop/oss/portable-mem run portable-mem
```

Any stdio MCP client (Cursor, Claude Desktop, ...):

```json
{
  "mcpServers": {
    "portable-mem": {
      "command": "uv",
      "args": ["--directory", "/Users/mac/Desktop/oss/portable-mem", "run", "portable-mem"],
      "env": { "PORTABLE_MEM_AGENT": "cursor" }
    }
  }
}
```

## HTTP server and dashboard

`portable-mem http` serves MCP over Streamable HTTP at `/mcp`, the dashboard and its API, all from one process: projects, memories and facts with hybrid search, the integrations (agents) that used it, a log of every tool call, and access tokens.

```bash
uv sync --extra http               # fastapi, uvicorn, httpx, pyjwt
cd web && pnpm install && pnpm build && cd ..
uv run portable-mem http           # http://127.0.0.1:8765 · API docs at /docs
```

UI development with hot reload: run `uv run portable-mem http` and `pnpm dev` in `web/` (Vite proxies `/api` and `/auth`).

Integrations come from two places: `memories.agent` (who wrote what) and the `activity` table, which every tool call appends to. Recalls leave no other trace.

### Auth modes

**`none`** (default): local only. Everything belongs to the local user and nobody signs in, so it binds to `127.0.0.1` and checks `Host` headers; it refuses to start on any other address.

**`token`**: personal API tokens, no identity provider needed. Each token is bound to a user and an agent name:

```bash
uv run portable-mem token create --agent grok-bot            # prints pm_... once
uv run portable-mem token create --agent dashboard           # to sign in to the UI
PORTABLE_MEM_AUTH=token PORTABLE_MEM_PUBLIC_URL=https://mem.example.com uv run portable-mem http --host 0.0.0.0
```

Agents send `Authorization: Bearer pm_...` to `/mcp`; the dashboard signs in with a (non-read-only) token. `--read-only` tokens can recall but not remember or forget. Tokens can also be created and revoked in the dashboard.

**`oidc`**: everything in `token`, plus OAuth through any OpenID Connect provider (Auth0, WorkOS, Keycloak, ...), where sign-in methods like Google or GitHub are configured. The dashboard signs in through the provider; MCP clients that only speak OAuth discover it at `/.well-known/oauth-protected-resource/mcp`. Users are created on first sign-in; set `PORTABLE_MEM_ALLOWED_EMAIL_DOMAINS` to limit that to your organization. The provider must support registration for MCP clients (dynamic client registration or client ID metadata documents) and issue access tokens with audience `PORTABLE_MEM_OIDC_AUDIENCE`.

Remote clients:

```json
{ "mcpServers": { "portable-mem": {
    "type": "http", "url": "https://mem.example.com/mcp",
    "headers": { "Authorization": "Bearer ${PORTABLE_MEM_TOKEN}" } } } }
```

```bash
uv run portable-mem-client --url https://mem.example.com/mcp --token pm_... recall "deploys"
```

Serve it behind HTTPS (a reverse proxy or load balancer): tokens and session cookies must never travel over plain HTTP.

## Inspect

```bash
sqlite3 ~/.portable-mem/memory.db "SELECT id, kind, scope, agent, content FROM memories"
sqlite3 ~/.portable-mem/memory.db "SELECT * FROM vec_info_v2"
sqlite3 ~/.portable-mem/memory.db "SELECT at, agent, tool, detail, results FROM activity ORDER BY id DESC LIMIT 20"
sqlite3 ~/.portable-mem/memory.db "SELECT id, user_id, agent, prefix, read_only, last_used_at FROM api_tokens WHERE revoked_at IS NULL"
```
