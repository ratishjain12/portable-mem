# Identity and auth

How portable-mem decides who is calling, and why it is built this way.

## The Caller

Every request is resolved to one object before any memory code runs:

```python
Caller(user_id, agent, session_id, can_write)
```

- **`user_id`** is the security boundary: whose memories can be seen. Every store and vector query filters on it, and fetching another user's memory by id fails as if it didn't exist.
- **`agent`** is provenance within a user: which client wrote or recalled something. It's what the dashboard's integrations view shows.
- **`session_id`** is the MCP session over HTTP (the `Mcp-Session-Id` header the server assigns), or none on stdio.

Tools never take identity as an argument. A model fills in arguments, and a model can claim to be anyone.

## Where each part comes from

| Transport | user_id | agent |
|---|---|---|
| stdio | the local user | `PORTABLE_MEM_AGENT`, else the client's `clientInfo.name` |
| HTTP, API token | the token's user | the agent bound to the token |
| HTTP, OAuth token | the user for (issuer, `sub`), created on first sign-in if `PORTABLE_MEM_ALLOWED_EMAIL_DOMAINS` admits its verified email | the client's domain when its `client_id` is an https URL (verified); else `clientInfo.name`; else the `client_id` |
| Dashboard | the signed-in user | `dashboard` |

`clientInfo` is what a client sends in the MCP handshake. The host sets it, not the model, but it's self-reported, so it's used as a label and never for access decisions.

## Roles in the OAuth flow

```
MCP client (Claude, Cursor)  ──►  authorization server (your OIDC provider)  ──►  user signs in
          │                          issues access token (aud = <public url>/mcp)
          ▼
portable-mem /mcp (resource server)  ── verifies signature, issuer, audience, expiry → Caller
```

portable-mem never handles passwords and runs no login page of its own. It:
1. answers unauthenticated `/mcp` requests with `401` and `WWW-Authenticate: Bearer resource_metadata=...`;
2. serves `/.well-known/oauth-protected-resource/mcp`, which names the authorization server;
3. verifies JWTs locally against the provider's published keys (refetched once when an unknown key id appears, which handles rotation), accepting only asymmetric algorithms;
4. maps (issuer, `sub`) to its own user id, so changing providers or linking logins later doesn't touch memory rows.

Identities are never linked by email: an unverified email at one provider must not take over an account created through another.

## The dashboard

The dashboard is a first-party app, so it signs in with OIDC authorization code + PKCE through the same provider, handled by the backend (`/auth/login`, `/auth/callback`). The browser only ever holds an opaque, HttpOnly, SameSite=Lax session cookie. The session lives in `web_sessions` and is deleted on sign-out.

- **Login state:** state, nonce and the PKCE verifier survive the round trip to the provider in a signed cookie with a 10-minute lifetime, so instances share no server memory.
- **CSRF:** cookie-authenticated writes must carry `X-PM-CSRF: 1`. A cross-site page can't add a custom header without a CORS preflight, which is never granted.
- **Token mode:** the dashboard signs in with a personal API token instead. Read-only tokens are refused, since the dashboard can delete things.

## Credentials at rest

API tokens and session ids are 256-bit random values, and only their SHA-256 hashes are stored. A fast hash is enough because there's nothing to brute-force, unlike a password. A database leak exposes no usable credential.

## Known limits

- **One connection per store.** Handlers run one at a time, which is fine for a personal or small-team server. A connection pool is the next step for heavier load.
- **Scopes.** `memory:read` / `memory:write` are enforced for tokens that carry them. Tokens from providers that issue neither get full access to their own user's memories.
- **Teams and workspaces** don't exist yet. Memories belong to a user.
