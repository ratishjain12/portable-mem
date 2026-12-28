"""The seams of the system. Core logic depends only on these; each backend or
provider is an adapter in adapters/ that satisfies one (or several) of them."""

from __future__ import annotations  # `def list` would shadow list[...] in annotations

from collections.abc import Iterator
from typing import Protocol

from models import (
    LOCAL_USER,
    Activity,
    ActivityGroup,
    ApiToken,
    Filter,
    Group,
    Hit,
    Memory,
    NewActivity,
    NewMemory,
    User,
)


class Embedder(Protocol):
    # Identifies the vector space. Vectors from different models (or dims) are
    # not comparable, so the index records which model built it.
    model: str
    dim: int

    # Separate methods because some models are asymmetric: queries and
    # documents are embedded differently (e.g. bge adds an instruction prefix
    # to queries). Symmetric providers implement both the same way.
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class MemoryStore(Protocol):
    """Source of truth for memories, plus keyword search. Anything derived
    (vectors) can be rebuilt from here.

    Every read and delete is confined to one user. Ids are unguessable, but
    "unguessable" is not access control: fetching another user's memory by id
    must fail as if it didn't exist."""

    def add(self, memory: NewMemory) -> Memory: ...

    def get(self, ids: list[str], user_id: str = LOCAL_USER) -> list[Memory]: ...

    def delete(self, id: str, user_id: str = LOCAL_USER) -> bool: ...

    def list(self, filter: Filter, limit: int) -> list[Memory]: ...

    def page(self, filter: Filter, limit: int, cursor: str | None = None) -> tuple[list[Memory], str | None]:
        """Newest first, plus the cursor for the next page (None on the last).
        The cursor is opaque and adapter-defined (an internal row position), so
        it stays valid when the memory it came from is deleted."""
        ...

    def iter_all(self, batch_size: int) -> Iterator[list[Memory]]:
        """Every memory of every user: only for rebuilding derived indexes."""
        ...

    def keyword_search(self, query: str, filter: Filter, limit: int) -> list[Hit]: ...

    def summary(self, user_id: str = LOCAL_USER) -> list[Group]: ...

    # Activity lives with the memories (same database, same backups) but is
    # append-only and never feeds retrieval.
    def log_activity(self, activity: NewActivity) -> None: ...

    def activity(
        self, agent: str | None, limit: int, before: int | None = None, user_id: str = LOCAL_USER
    ) -> list[Activity]:
        """Newest first; `before` is the id of the last entry already seen."""
        ...

    def activity_summary(self, user_id: str = LOCAL_USER) -> list[ActivityGroup]: ...


class AccountStore(Protocol):
    """Users and their credentials. Identity (passwords, Google login, MFA)
    belongs to the identity provider; the account, and everything the account
    owns, belongs to us. Implemented by the same adapters as MemoryStore."""

    def get_user(self, user_id: str) -> User | None: ...

    def create_user(self, email: str | None = None, name: str | None = None) -> User: ...

    def find_identity(self, issuer: str, subject: str) -> User | None:
        """The user already signed in as (issuer, subject), without creating one."""
        ...

    def user_for_identity(self, issuer: str, subject: str, email: str | None, name: str | None) -> User:
        """The user signed in as (issuer, subject), created on first sign-in.
        Identities are never linked by email: an unverified email at one
        provider must not take over an account created through another."""
        ...

    def create_api_token(self, user_id: str, name: str, agent: str, read_only: bool = False) -> tuple[str, ApiToken]:
        """Returns the token itself (shown once, never stored) and its record."""
        ...

    def verify_api_token(self, token: str) -> ApiToken | None:
        """The token's record if it exists and isn't revoked; records last use."""
        ...

    def list_api_tokens(self, user_id: str) -> list[ApiToken]: ...

    def revoke_api_token(self, token_id: str, user_id: str) -> bool: ...

    def create_web_session(self, user_id: str, ttl_seconds: int) -> str: ...

    def web_session_user(self, session: str) -> str | None: ...

    def delete_web_session(self, session: str) -> None: ...


class VectorIndex(Protocol):
    def info(self) -> tuple[str, int] | None:
        """(model, dim) the index was built with, or None if it is empty, new,
        or from an older schema: the service then rebuilds it."""
        ...

    def reset(self, model: str, dim: int) -> None:
        """Drop all vectors and prepare for a (possibly different) model."""
        ...

    def upsert(self, memory: Memory, vector: list[float]) -> None: ...

    def delete(self, id: str) -> None: ...

    def search(self, vector: list[float], filter: Filter, limit: int) -> list[Hit]:
        """Must apply filter.user_id inside the search, like scope and kind."""
        ...
