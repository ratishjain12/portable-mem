"""Builds a MemoryService from environment variables. This is the only module
that reads configuration; adapters take plain constructor arguments. Adapter
imports are lazy, so a provider's dependencies (extras) are only needed if
that provider is selected.

PORTABLE_MEM_STORE        sqlite (default) | postgres
PORTABLE_MEM_STORE_URL    ~/.portable-mem/memory.db (default) | postgresql://...
PORTABLE_MEM_VECTOR       sqlite-vec (default) | pgvector | qdrant | none
PORTABLE_MEM_VECTOR_URL   sqlite-vec, pgvector: defaults to PORTABLE_MEM_STORE_URL
                          qdrant: http://localhost:6333 (default), :memory:, or a directory
PORTABLE_MEM_QDRANT_COLLECTION  portable_mem (default)
QDRANT_API_KEY
PORTABLE_MEM_EMBEDDER     <provider>:<model>
                          fastembed:BAAI/bge-small-en-v1.5 (default)
                          openai:text-embedding-3-small
OPENAI_BASE_URL, OPENAI_API_KEY

Identity and auth (see load_settings):
PORTABLE_MEM_AGENT        stdio only: the agent name recorded for this client
PORTABLE_MEM_AUTH         none (default, local) | token | oidc
PORTABLE_MEM_PUBLIC_URL   https://mem.example.com (required for oidc)
PORTABLE_MEM_OIDC_ISSUER, PORTABLE_MEM_OIDC_CLIENT_ID, PORTABLE_MEM_OIDC_CLIENT_SECRET
PORTABLE_MEM_OIDC_AUDIENCE  audience of MCP access tokens; default <public url>/mcp
PORTABLE_MEM_SESSION_SECRET signs the short-lived OIDC login cookie (oidc mode)
PORTABLE_MEM_ALLOWED_EMAIL_DOMAINS  oidc: comma-separated domains whose verified
                          emails may create an account, e.g. acme.com,acme.io
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlparse

from memory import MemoryService

DEFAULT_DB = "~/.portable-mem/memory.db"
AUTH_MODES = ("none", "token", "oidc")


@dataclass(frozen=True)
class Settings:
    agent: str | None = None
    auth: str = "none"
    public_url: str | None = None
    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: str | None = None
    oidc_audience: str | None = None
    session_secret: str | None = None
    session_ttl: int = 7 * 24 * 3600
    allowed_email_domains: tuple[str, ...] = ()

    @property
    def mcp_url(self) -> str | None:
        return f"{self.public_url}/mcp" if self.public_url else None

    @property
    def secure_cookies(self) -> bool:
        return bool(self.public_url and self.public_url.startswith("https://"))


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    public_url = (env.get("PORTABLE_MEM_PUBLIC_URL") or "").rstrip("/") or None
    settings = Settings(
        agent=env.get("PORTABLE_MEM_AGENT") or None,
        auth=env.get("PORTABLE_MEM_AUTH", "none"),
        public_url=public_url,
        oidc_issuer=env.get("PORTABLE_MEM_OIDC_ISSUER") or None,
        oidc_client_id=env.get("PORTABLE_MEM_OIDC_CLIENT_ID") or None,
        oidc_client_secret=env.get("PORTABLE_MEM_OIDC_CLIENT_SECRET") or None,
        oidc_audience=env.get("PORTABLE_MEM_OIDC_AUDIENCE") or (f"{public_url}/mcp" if public_url else None),
        session_secret=env.get("PORTABLE_MEM_SESSION_SECRET") or None,
        allowed_email_domains=tuple(
            d.strip().lower().lstrip("@") for d in env.get("PORTABLE_MEM_ALLOWED_EMAIL_DOMAINS", "").split(",") if d.strip()
        ),
    )
    if settings.auth not in AUTH_MODES:
        raise ValueError(f"PORTABLE_MEM_AUTH must be one of {AUTH_MODES}")
    if settings.auth == "oidc":
        missing = [
            name
            for name, value in [
                ("PORTABLE_MEM_PUBLIC_URL", settings.public_url),
                ("PORTABLE_MEM_OIDC_ISSUER", settings.oidc_issuer),
                ("PORTABLE_MEM_OIDC_CLIENT_ID", settings.oidc_client_id),
                ("PORTABLE_MEM_OIDC_CLIENT_SECRET", settings.oidc_client_secret),
                ("PORTABLE_MEM_SESSION_SECRET", settings.session_secret),
            ]
            if not value
        ]
        if missing:
            raise ValueError(f"PORTABLE_MEM_AUTH=oidc needs {', '.join(missing)}")
        # Session cookies and OAuth redirects over plain HTTP can be stolen in
        # transit; only a local test setup gets away with it.
        url = urlparse(settings.public_url)
        if url.scheme != "https" and url.hostname not in ("localhost", "127.0.0.1"):
            raise ValueError("PORTABLE_MEM_PUBLIC_URL must be https:// in oidc mode")
    return settings


def _sqlite_store(url: str, env: Mapping[str, str]):
    from adapters.store.sqlite import SqliteStore

    return SqliteStore(url)


def _postgres_store(url: str, env: Mapping[str, str]):
    from adapters.store.postgres import PostgresStore

    return PostgresStore(url)


def _sqlite_vec_index(url: str, env: Mapping[str, str]):
    from adapters.vector.sqlite_vec import SqliteVecIndex

    return SqliteVecIndex(url)


def _pgvector_index(url: str, env: Mapping[str, str]):
    from adapters.vector.pgvector import PgVectorIndex

    return PgVectorIndex(url)


def _qdrant_index(url: str, env: Mapping[str, str]):
    from adapters.vector.qdrant import QdrantIndex

    return QdrantIndex(
        url,
        collection=env.get("PORTABLE_MEM_QDRANT_COLLECTION", "portable_mem"),
        api_key=env.get("QDRANT_API_KEY"),
    )


def _fastembed(model: str, env: Mapping[str, str]):
    try:
        from adapters.embedder.fastembed import FastEmbedEmbedder
    except ImportError as e:
        raise ValueError(
            "the fastembed embedder isn't installed (extra: fastembed); "
            "install it or set PORTABLE_MEM_EMBEDDER=openai:<model>"
        ) from e

    return FastEmbedEmbedder(model)


def _openai(model: str, env: Mapping[str, str]):
    from adapters.embedder.openai import OpenAIEmbedder

    return OpenAIEmbedder(
        model,
        base_url=env.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
        api_key=env.get("OPENAI_API_KEY"),
    )


STORES = {"sqlite": _sqlite_store, "postgres": _postgres_store}
VECTOR_INDEXES = {"sqlite-vec": _sqlite_vec_index, "pgvector": _pgvector_index, "qdrant": _qdrant_index}
EMBEDDERS = {"fastembed": _fastembed, "openai": _openai}

# Vector backends that don't share the store's database need their own default.
DEFAULT_VECTOR_URLS = {"qdrant": "http://localhost:6333"}


def _pick(registry: dict, name: str, kind: str):
    if name not in registry:
        raise ValueError(f"unknown {kind} {name!r}; available: {', '.join(registry)}")
    return registry[name]


def build_service(env: Mapping[str, str] = os.environ, check_index: bool = True) -> MemoryService:
    store_url = env.get("PORTABLE_MEM_STORE_URL", DEFAULT_DB)
    store = _pick(STORES, env.get("PORTABLE_MEM_STORE", "sqlite"), "store")(store_url, env)

    vector = env.get("PORTABLE_MEM_VECTOR", "sqlite-vec")
    if vector == "none":
        return MemoryService(store)

    provider, _, model = env.get("PORTABLE_MEM_EMBEDDER", "fastembed:BAAI/bge-small-en-v1.5").partition(":")
    embedder = _pick(EMBEDDERS, provider, "embedder")(model, env)
    vector_url = env.get("PORTABLE_MEM_VECTOR_URL") or DEFAULT_VECTOR_URLS.get(vector, store_url)
    index = _pick(VECTOR_INDEXES, vector, "vector index")(vector_url, env)
    return MemoryService(store, embedder, index, check_index=check_index)
