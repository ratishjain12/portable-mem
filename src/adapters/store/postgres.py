from __future__ import annotations  # `def list` would shadow list[...] in annotations

import re
import uuid
from collections.abc import Iterator

import psycopg
from psycopg.rows import dict_row

from models import LOCAL_USER, Activity, ActivityGroup, ApiToken, Filter, Group, Hit, Memory, NewActivity, NewMemory, User
from tokens import API_TOKEN_PREFIX, new_token, token_hash

# Append-only, like the SQLite migrations. Postgres has no user_version, so
# applied versions are tracked in a table.
MIGRATIONS = [
    """
    CREATE TABLE memories (
        seq        BIGINT GENERATED ALWAYS AS IDENTITY UNIQUE,
        id         TEXT PRIMARY KEY,
        content    TEXT NOT NULL,
        kind       TEXT NOT NULL CHECK (kind IN ('episodic', 'semantic', 'procedural')),
        scope      TEXT NOT NULL DEFAULT 'global',
        agent      TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        -- A generated column: Postgres keeps the search vector in sync itself,
        -- which is what the triggers do in the SQLite store.
        tsv        TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', content)) STORED
    );
    CREATE INDEX memories_tsv ON memories USING GIN (tsv);
    CREATE INDEX memories_scope_kind ON memories (scope, kind);
    """,
    """
    CREATE INDEX memories_agent ON memories (agent);
    CREATE TABLE activity (
        id      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        at      TIMESTAMPTZ NOT NULL DEFAULT now(),
        agent   TEXT NOT NULL,
        tool    TEXT NOT NULL,
        scope   TEXT,
        detail  TEXT,
        results INT
    );
    CREATE INDEX activity_agent ON activity (agent, id);
    """,
    f"""
    ALTER TABLE memories ADD COLUMN user_id TEXT NOT NULL DEFAULT '{LOCAL_USER}';
    ALTER TABLE activity ADD COLUMN user_id TEXT NOT NULL DEFAULT '{LOCAL_USER}';
    DROP INDEX memories_scope_kind;
    DROP INDEX memories_agent;
    DROP INDEX activity_agent;
    CREATE INDEX memories_user_scope_kind ON memories (user_id, scope, kind);
    CREATE INDEX memories_user_agent ON memories (user_id, agent);
    CREATE INDEX activity_user_agent ON activity (user_id, agent, id);

    CREATE TABLE users (
        id         TEXT PRIMARY KEY,
        email      TEXT,
        name       TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    INSERT INTO users (id, name) VALUES ('{LOCAL_USER}', 'Local user');
    CREATE TABLE identities (
        issuer     TEXT NOT NULL,
        subject    TEXT NOT NULL,
        user_id    TEXT NOT NULL REFERENCES users (id),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (issuer, subject)
    );
    CREATE TABLE api_tokens (
        id           TEXT PRIMARY KEY,
        user_id      TEXT NOT NULL REFERENCES users (id),
        hash         TEXT NOT NULL UNIQUE,
        prefix       TEXT NOT NULL,
        name         TEXT NOT NULL,
        agent        TEXT NOT NULL,
        read_only    BOOLEAN NOT NULL DEFAULT false,
        created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
        last_used_at TIMESTAMPTZ,
        revoked_at   TIMESTAMPTZ
    );
    CREATE INDEX api_tokens_user ON api_tokens (user_id);
    CREATE TABLE web_sessions (
        hash       TEXT PRIMARY KEY,
        user_id    TEXT NOT NULL REFERENCES users (id),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        expires_at TIMESTAMPTZ NOT NULL
    );
    """,
]

COLUMNS = "id, content, kind, scope, agent, created_at, user_id"
ACTIVITY_COLUMNS = "id, at, agent, tool, scope, detail, results"
TOKEN_COLUMNS = "id, user_id, name, agent, prefix, read_only, created_at, last_used_at"


def to_tsquery(text: str) -> str:
    # Same idea as the FTS5 version: only word characters reach the query
    # parser, OR'd together. Stop words ("for", "or") are dropped by Postgres.
    return " | ".join(re.findall(r"\w+", text.lower()))


def _where(filter: Filter) -> tuple[str, list]:
    sql, params = " AND user_id = %s", [filter.user_id]
    if scopes := filter.scopes():
        sql += " AND scope = ANY(%s)"
        params.append(scopes)
    if filter.kind:
        sql += " AND kind = %s"
        params.append(filter.kind)
    if filter.agent:
        sql += " AND agent = %s"
        params.append(filter.agent)
    return sql, params


def _memory(row: dict) -> Memory:
    row = {k: v for k, v in row.items() if k != "seq"}
    return Memory(**{**row, "created_at": row["created_at"].isoformat()})


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _token(row: dict) -> ApiToken:
    return ApiToken(**{**row, "created_at": _iso(row["created_at"]), "last_used_at": _iso(row["last_used_at"])})


def _user(row: dict) -> User:
    return User(**{**row, "created_at": _iso(row["created_at"])})


class PostgresStore:
    def __init__(self, url: str):
        # One autocommit connection: psycopg serialises use across threads,
        # which is enough for one MCP server. A pool (psycopg_pool) is the next
        # step for a shared HTTP deployment.
        self.conn = psycopg.connect(url, autocommit=True, row_factory=dict_row)
        self._migrate()

    def _migrate(self) -> None:
        with self.conn.transaction():
            # Two servers starting at once would both try to apply the same
            # migration; the advisory lock makes the second one wait.
            self.conn.execute("SELECT pg_advisory_xact_lock(hashtext('portable_mem_migrations'))")
            self.conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INT PRIMARY KEY)")
            applied = self.conn.execute("SELECT COALESCE(MAX(version), 0) AS v FROM schema_migrations").fetchone()["v"]
            for version, sql in enumerate(MIGRATIONS[applied:], start=applied + 1):
                self.conn.execute(sql)
                self.conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (version,))

    def add(self, memory: NewMemory) -> Memory:
        row = self.conn.execute(
            f"""INSERT INTO memories (id, content, kind, scope, agent, user_id) VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING {COLUMNS}""",
            (uuid.uuid4().hex, memory.content.strip(), memory.kind, memory.scope, memory.agent, memory.user_id),
        ).fetchone()
        return _memory(row)

    def get(self, ids: list[str], user_id: str = LOCAL_USER) -> list[Memory]:
        if not ids:
            return []
        rows = self.conn.execute(
            f"SELECT {COLUMNS} FROM memories WHERE user_id = %s AND id = ANY(%s)", (user_id, ids)
        )
        return [_memory(r) for r in rows]

    def delete(self, id: str, user_id: str = LOCAL_USER) -> bool:
        return self.conn.execute("DELETE FROM memories WHERE id = %s AND user_id = %s", (id, user_id)).rowcount > 0

    def list(self, filter: Filter, limit: int) -> list[Memory]:
        return self.page(filter, limit)[0]

    def page(self, filter: Filter, limit: int, cursor: str | None = None) -> tuple[list[Memory], str | None]:
        where, params = _where(filter)
        if cursor:
            where += " AND seq < %s"
            params.append(int(cursor))
        rows = self.conn.execute(
            f"SELECT seq, {COLUMNS} FROM memories WHERE TRUE {where} ORDER BY seq DESC LIMIT %s",
            [*params, limit + 1],
        ).fetchall()
        next_cursor = str(rows[limit - 1]["seq"]) if len(rows) > limit else None
        return [_memory(r) for r in rows[:limit]], next_cursor

    def iter_all(self, batch_size: int) -> Iterator[list[Memory]]:
        last = 0
        while True:
            rows = self.conn.execute(
                f"SELECT seq, {COLUMNS} FROM memories WHERE seq > %s ORDER BY seq LIMIT %s", (last, batch_size)
            ).fetchall()
            if not rows:
                return
            last = rows[-1]["seq"]
            yield [_memory(r) for r in rows]

    def keyword_search(self, query: str, filter: Filter, limit: int) -> list[Hit]:
        tsquery = to_tsquery(query)
        if not tsquery:
            return []
        where, params = _where(filter)
        # ts_rank is term-frequency based, not BM25: scores differ from the
        # SQLite store, but only the ranking matters once RRF fuses results.
        rows = self.conn.execute(
            f"""
            SELECT id, ts_rank(tsv, q) AS score
            FROM memories, to_tsquery('english', %s) q
            WHERE tsv @@ q {where}
            ORDER BY score DESC LIMIT %s
            """,
            [tsquery, *params, limit],
        )
        return [Hit(r["id"], float(r["score"])) for r in rows]

    def summary(self, user_id: str = LOCAL_USER) -> list[Group]:
        rows = self.conn.execute(
            """
            SELECT scope, kind, agent, COUNT(*) AS count, MIN(created_at) AS first_at, MAX(created_at) AS last_at
            FROM memories WHERE user_id = %s GROUP BY scope, kind, agent
            """,
            (user_id,),
        )
        return [Group(**{**r, "first_at": r["first_at"].isoformat(), "last_at": r["last_at"].isoformat()}) for r in rows]

    def log_activity(self, activity: NewActivity) -> None:
        self.conn.execute(
            "INSERT INTO activity (agent, tool, scope, detail, results, user_id) VALUES (%s, %s, %s, %s, %s, %s)",
            (activity.agent, activity.tool, activity.scope, activity.detail, activity.results, activity.user_id),
        )

    def activity(
        self, agent: str | None, limit: int, before: int | None = None, user_id: str = LOCAL_USER
    ) -> list[Activity]:
        sql, params = f"SELECT {ACTIVITY_COLUMNS} FROM activity WHERE user_id = %s", [user_id]
        if agent:
            sql += " AND agent = %s"
            params.append(agent)
        if before:
            sql += " AND id < %s"
            params.append(before)
        rows = self.conn.execute(f"{sql} ORDER BY id DESC LIMIT %s", [*params, limit])
        return [Activity(**{**r, "at": r["at"].isoformat()}) for r in rows]

    def activity_summary(self, user_id: str = LOCAL_USER) -> list[ActivityGroup]:
        rows = self.conn.execute(
            """SELECT agent, tool, COUNT(*) AS count, MAX(at) AS last_at FROM activity
            WHERE user_id = %s GROUP BY agent, tool""",
            (user_id,),
        )
        return [ActivityGroup(**{**r, "last_at": r["last_at"].isoformat()}) for r in rows]

    # --- accounts ---

    def get_user(self, user_id: str) -> User | None:
        row = self.conn.execute("SELECT id, email, name, created_at FROM users WHERE id = %s", (user_id,)).fetchone()
        return _user(row) if row else None

    def create_user(self, email: str | None = None, name: str | None = None) -> User:
        row = self.conn.execute(
            "INSERT INTO users (id, email, name) VALUES (%s, %s, %s) RETURNING id, email, name, created_at",
            (f"usr_{uuid.uuid4().hex}", email, name),
        ).fetchone()
        return _user(row)

    def find_identity(self, issuer: str, subject: str) -> User | None:
        row = self.conn.execute(
            "SELECT user_id FROM identities WHERE issuer = %s AND subject = %s", (issuer, subject)
        ).fetchone()
        return self.get_user(row["user_id"]) if row else None

    def user_for_identity(self, issuer: str, subject: str, email: str | None, name: str | None) -> User:
        if existing := self.find_identity(issuer, subject):
            return existing
        user = self.create_user(email, name)
        # Two first sign-ins racing: the primary key keeps one identity and
        # the loser's freshly created user stays unused.
        self.conn.execute(
            "INSERT INTO identities (issuer, subject, user_id) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
            (issuer, subject, user.id),
        )
        owner = self.conn.execute(
            "SELECT user_id FROM identities WHERE issuer = %s AND subject = %s", (issuer, subject)
        ).fetchone()["user_id"]
        return user if owner == user.id else self.get_user(owner)

    def create_api_token(self, user_id: str, name: str, agent: str, read_only: bool = False) -> tuple[str, ApiToken]:
        token = new_token(API_TOKEN_PREFIX)
        row = self.conn.execute(
            f"""INSERT INTO api_tokens (id, user_id, hash, prefix, name, agent, read_only)
            VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING {TOKEN_COLUMNS}""",
            (f"tok_{uuid.uuid4().hex}", user_id, token_hash(token), token[:10], name, agent, read_only),
        ).fetchone()
        return token, _token(row)

    def verify_api_token(self, token: str) -> ApiToken | None:
        row = self.conn.execute(
            f"""UPDATE api_tokens SET last_used_at = now() WHERE hash = %s AND revoked_at IS NULL
            RETURNING {TOKEN_COLUMNS}""",
            (token_hash(token),),
        ).fetchone()
        return _token(row) if row else None

    def list_api_tokens(self, user_id: str) -> list[ApiToken]:
        rows = self.conn.execute(
            f"""SELECT {TOKEN_COLUMNS} FROM api_tokens WHERE user_id = %s AND revoked_at IS NULL
            ORDER BY created_at DESC""",
            (user_id,),
        )
        return [_token(r) for r in rows]

    def revoke_api_token(self, token_id: str, user_id: str) -> bool:
        return (
            self.conn.execute(
                "UPDATE api_tokens SET revoked_at = now() WHERE id = %s AND user_id = %s AND revoked_at IS NULL",
                (token_id, user_id),
            ).rowcount
            > 0
        )

    def create_web_session(self, user_id: str, ttl_seconds: int) -> str:
        session = new_token()
        self.conn.execute(
            "INSERT INTO web_sessions (hash, user_id, expires_at) VALUES (%s, %s, now() + make_interval(secs => %s))",
            (token_hash(session), user_id, int(ttl_seconds)),
        )
        return session

    def web_session_user(self, session: str) -> str | None:
        row = self.conn.execute(
            "SELECT user_id FROM web_sessions WHERE hash = %s AND expires_at > now()", (token_hash(session),)
        ).fetchone()
        return row["user_id"] if row else None

    def delete_web_session(self, session: str) -> None:
        self.conn.execute("DELETE FROM web_sessions WHERE hash = %s", (token_hash(session),))
