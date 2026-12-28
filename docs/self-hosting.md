# Self-hosting portable-mem

This guide is for teams running portable-mem on their own server: one container serving MCP, the dashboard and the API, with Postgres holding both memories and vectors.

```
agents (Claude Code, Cursor, your bots) ──┐
dashboard (browser) ──────────────────────┼─ HTTPS ─▶ Caddy ─▶ app :8765 ─▶ Postgres + pgvector
                                          │                      │
identity provider (optional, oidc) ◀──────┘                      └─▶ embeddings API
```

Each person's memories are private to their account. Agents connect with a personal API token or through OAuth.

## Requirements

- A Linux host with Docker and Docker Compose v2. 1 vCPU and 1 GB of RAM is plenty for a team.
- A DNS name pointing at the host, for example `mem.acme.com`, with ports 80 and 443 open (needed for automatic HTTPS).
- An embeddings API. Any OpenAI-compatible `/embeddings` endpoint works: OpenAI, Azure OpenAI, OpenRouter, or your own Ollama, vLLM or TEI server. The server never downloads or runs a model itself.
- Optional: an OpenID Connect provider (Google Workspace, Auth0, Okta, Keycloak, Microsoft Entra, ...) for team sign-in.

## Quickstart

```bash
git clone https://github.com/ratishjain12/portable-mem && cd portable-mem/deploy
cp .env.example .env
```

Fill in `.env`:

| Variable | What to put |
|---|---|
| `POSTGRES_PASSWORD` | `openssl rand -base64 32` |
| `PORTABLE_MEM_EMBEDDER`, `OPENAI_BASE_URL`, `OPENAI_API_KEY` | your embeddings API (see [Embeddings](#embeddings)) |
| `PORTABLE_MEM_PUBLIC_URL` | `https://mem.acme.com` |
| `PORTABLE_MEM_AUTH` | `token` to start simple, `oidc` for team sign-in (see [Sign-in](#sign-in)) |

Then start it:

```bash
docker compose --profile tls up -d      # app + Postgres + Caddy (HTTPS)
docker compose logs -f app              # wait for "Application startup complete"
curl https://mem.acme.com/healthz       # {"status":"ok"}
```

Already running a reverse proxy or load balancer? Leave out `--profile tls`. The app is then published on `127.0.0.1:8765` (change the port with `PORTABLE_MEM_PORT`). Point your proxy at it, forward the original `Host` header, and terminate TLS there.

Database migrations run automatically when the app starts.

## Embeddings

Every memory is embedded once when stored, and every search embeds the query. Pick one model and keep it: switching models means re-embedding everything (see [Changing the embedding model](#changing-the-embedding-model)).

```bash
# OpenAI
PORTABLE_MEM_EMBEDDER=openai:text-embedding-3-small
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_API_KEY=sk-...

# Your own Ollama (on the host, reachable from the container)
PORTABLE_MEM_EMBEDDER=openai:nomic-embed-text
OPENAI_BASE_URL=http://host.docker.internal:11434/v1
```

The app checks the endpoint at startup by embedding a probe string, so a wrong key or URL shows up immediately in `docker compose logs app`.

## Sign-in

### Option A: API tokens (`PORTABLE_MEM_AUTH=token`)

You don't need an identity provider. An admin creates an account and a first token for each person with the CLI inside the container:

```bash
docker compose exec app portable-mem user create --email alice@acme.com --name Alice
# {"id": "usr_...", ...}
docker compose exec app portable-mem token create --user usr_... --agent dashboard
# Token (shown once): pm_...
```

Alice signs in to the dashboard at `https://mem.acme.com` with that token. In the dashboard she can create one token for each agent she uses (Claude Code, Cursor, a bot) and revoke any of them.

### Option B: your identity provider (`PORTABLE_MEM_AUTH=oidc`)

People sign in to the dashboard through your provider, and an account is created the first time they do. API tokens still work alongside it.

1. At the provider, create a **web application** (confidential client):
   - Redirect URI: `https://mem.acme.com/auth/callback`
   - Scopes: `openid email profile`
2. Fill in `.env`:
   ```bash
   PORTABLE_MEM_OIDC_ISSUER=...          # the "issuer" from <issuer>/.well-known/openid-configuration, copied exactly
   PORTABLE_MEM_OIDC_CLIENT_ID=...
   PORTABLE_MEM_OIDC_CLIENT_SECRET=...
   PORTABLE_MEM_SESSION_SECRET=...       # openssl rand -base64 32
   PORTABLE_MEM_ALLOWED_EMAIL_DOMAINS=acme.com
   ```
3. Restart with `docker compose up -d`.

**Always set `PORTABLE_MEM_ALLOWED_EMAIL_DOMAINS`.** Without it, anyone who can sign in at your issuer gets an account, which for Google means anyone with a Google account. With it, a new account needs a verified email in one of those domains. People who already have an account keep signing in as before. To remove someone, disable them at your provider: it then stops issuing them tokens. Also revoke any API tokens they created.

#### Agents: tokens or OAuth

There are two ways for agents to connect in oidc mode:

- **A personal API token** made in the dashboard. This works with every provider and every MCP client.
- **OAuth directly**: the MCP client opens a browser and the user signs in. The client finds your provider through `https://mem.acme.com/.well-known/oauth-protected-resource/mcp`. This needs a provider that lets MCP clients register themselves (dynamic client registration) and issues access tokens whose audience is `PORTABLE_MEM_OIDC_AUDIENCE` (default `https://mem.acme.com/mcp`). A user must sign in to the dashboard once before connecting this way, because access tokens often carry no email to check against the allowed domains.

| Provider | Dashboard sign-in | Agents over OAuth |
|---|---|---|
| Google Workspace | Yes | No: Google won't register MCP clients or issue tokens for your API. Use API tokens. |
| Microsoft Entra ID | Yes | No dynamic registration. Use API tokens. |
| Okta | Yes | Dynamic registration needs an admin API token. Use API tokens. |
| Auth0 | Yes | Yes: enable Dynamic Client Registration, create an API whose Identifier is `https://mem.acme.com/mcp`, and promote your connections to domain level. |
| Keycloak | Yes | Yes: allow anonymous client registration for trusted hosts, and add an audience mapper that puts `https://mem.acme.com/mcp` in `aud`. |

If your provider can't use your URL as the audience, set `PORTABLE_MEM_OIDC_AUDIENCE` to whatever it puts in `aud`. To find that value, decode one of its access tokens.

## Connecting agents

Claude Code:

```bash
claude mcp add --transport http portable-mem https://mem.acme.com/mcp --header "Authorization: Bearer pm_..."
```

Any client that takes JSON config:

```json
{ "mcpServers": { "portable-mem": {
    "type": "http", "url": "https://mem.acme.com/mcp",
    "headers": { "Authorization": "Bearer pm_..." } } } }
```

Each token is bound to the agent name it was created with, and that name is what the dashboard's integrations page shows. Create a **read-only** token for agents that should only recall.

## Operations

### Backups

Everything lives in Postgres: memories, accounts, tokens and vectors.

```bash
docker compose exec -T postgres pg_dump -U mem -Fc mem > portable-mem-$(date +%F).dump
```

Restore into a fresh stack:

```bash
docker compose up -d postgres
docker compose exec -T postgres pg_restore -U mem -d mem --clean --if-exists < portable-mem-2026-12-28.dump
docker compose up -d
```

Vectors can always be rebuilt from the memories (`portable-mem reindex`), so a backup made without them can still be restored in full.

### Upgrades

```bash
# back up first, then:
docker compose pull && docker compose up -d
```

Set `PORTABLE_MEM_VERSION=0.2.0` in `.env` to pin a release instead of tracking `latest`. Migrations run on startup and only move forward, so restore your backup if you need to roll back.

To build from source instead of pulling: `docker compose build`.

### Changing the embedding model

The vector index records which model built it, and the app refuses to start with a different one, rather than silently mixing incompatible vectors. To switch:

```bash
# set the new PORTABLE_MEM_EMBEDDER in .env, then:
docker compose run --rm app portable-mem reindex
docker compose up -d
```

### Logs and health

- `GET /healthz` is unauthenticated and answers `{"status":"ok"}`. Use it for load balancer health checks; the image's Docker `HEALTHCHECK` already does.
- Logs go to stdout: `docker compose logs app`.

## Security checklist

- [ ] HTTPS only. In oidc mode, the app refuses to start unless `PORTABLE_MEM_PUBLIC_URL` is `https://` (localhost excepted).
- [ ] `PORTABLE_MEM_AUTH` is `token` or `oidc`. The app refuses to listen on the network with `none`.
- [ ] `PORTABLE_MEM_ALLOWED_EMAIL_DOMAINS` is set (oidc).
- [ ] `PORTABLE_MEM_PUBLIC_URL` matches the domain people use. Requests for any other `Host` are rejected, which blocks DNS rebinding.
- [ ] Postgres isn't published to the internet. The compose file only exposes it on the internal network.
- [ ] `deploy/.env` stays out of version control; the repo's `.gitignore` already excludes it.
- [ ] Backups are scheduled and a restore has been tested.
