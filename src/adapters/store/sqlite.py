from __future__ import annotations  # `def list` would shadow list[...] in annotations

import re
import sqlite3
import uuid
from collections.abc import Iterator
from pathlib import Path

from models import LOCAL_USER, Activity, ActivityGroup, ApiToken, Filter, Group, Hit, Memory, NewActivity, NewMemory, User
from tokens import API_TOKEN_PREFIX, new_token, token_hash

NOW = "strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"

FTS_SYNC = """
    CREATE TRIGGER memories_ai AFTER INSERT ON memories BEGIN
        INSERT INTO memories_fts(rowid, content) VALUES (new.pk, new.content);
    END;
    -- External-content tables can't be deleted from directly; the special
    -- 'delete' command needs the old text to remove its tokens.
    CREATE TRIGGER memories_ad AFTER DELETE ON memories BEGIN
        INSERT INTO memories_fts(memories_fts, rowid, content) VALUES ('delete', old.pk, old.content);
    END;
    CREATE TRIGGER memories_au AFTER UPDATE OF content ON memories BEGIN
        INSERT INTO memories_fts(memories_fts, rowid, content) VALUES ('delete', old.pk, old.content);
        INSERT INTO memories_fts(rowid, content) VALUES (new.pk, new.content);
    END;
"""

# Append-only: never edit a shipped migration, add a new one. PRAGMA user_version
# records how many have been applied.
MIGRATIONS = [
    # 1: integer ids, external-content FTS5 index.
    f"""
    CREATE TABLE memories (
        id         INTEGER PRIMARY KEY,
        content    TEXT NOT NULL,
        kind       TEXT NOT NULL CHECK (kind IN ('episodic', 'semantic', 'procedural')),
        scope      TEXT NOT NULL DEFAULT 'global',
        agent      TEXT,
        created_at TEXT NOT NULL DEFAULT ({NOW}),
        updated_at TEXT NOT NULL DEFAULT ({NOW})
    );
    CREATE INDEX memories_scope_kind ON memories(scope, kind);
    CREATE VIRTUAL TABLE memories_fts USING fts5(
        content, content = 'memories', content_rowid = 'id', tokenize = 'porter unicode61'
    );
    {FTS_SYNC.replace("new.pk", "new.id").replace("old.pk", "old.id")}
    """,
    # 2: string ids, so ids mean the same thing in every backend (Mongo, Qdrant,
    # Postgres...). FTS5 still needs a stable integer rowid, so the integer key
    # stays as an internal `pk` and `id` becomes the public UUID.
    f"""
    CREATE TABLE memories_v2 (
        pk         INTEGER PRIMARY KEY,
        id         TEXT NOT NULL UNIQUE,
        content    TEXT NOT NULL,
        kind       TEXT NOT NULL CHECK (kind IN ('episodic', 'semantic', 'procedural')),
        scope      TEXT NOT NULL DEFAULT 'global',
        agent      TEXT,
        created_at TEXT NOT NULL DEFAULT ({NOW}),
        updated_at TEXT NOT NULL DEFAULT ({NOW})
    );
    INSERT INTO memories_v2 (pk, id, content, kind, scope, agent, created_at, updated_at)
        SELECT id, lower(hex(randomblob(16))), content, kind, scope, agent, created_at, updated_at FROM memories;

    DROP TRIGGER memories_ai;
    DROP TRIGGER memories_ad;
    DROP TRIGGER memories_au;
    DROP TABLE memories_fts;
    DROP TABLE memories;
    ALTER TABLE memories_v2 RENAME TO memories;

    CREATE INDEX memories_scope_kind ON memories(scope, kind);
    CREATE VIRTUAL TABLE memories_fts USING fts5(
        content, content = 'memories', content_rowid = 'pk', tokenize = 'porter unicode61'
    );
    INSERT INTO memories_fts(memories_fts) VALUES ('rebuild');
    {FTS_SYNC}
    """,
    # 3: which agent did what, for the dashboard's integrations view. Memories
    # only record who wrote them; recalls leave no trace without this.
    f"""
    CREATE INDEX memories_agent ON memories(agent);
    CREATE TABLE activity (
        id      INTEGER PRIMARY KEY,
        at      TEXT NOT NULL DEFAULT ({NOW}),
        agent   TEXT NOT NULL,
        tool    TEXT NOT NULL,
        scope   TEXT,
        detail  TEXT,
        results INTEGER
    );
    CREATE INDEX activity_agent ON activity(agent, id);
    """,
    # 4: accounts. Every memory and activity row gets an owner; rows written
    # before accounts existed belong to the local user.
    f"""
    ALTER TABLE memories ADD COLUMN user_id TEXT NOT NULL DEFAULT '{LOCAL_USER}';
    ALTER TABLE activity ADD COLUMN user_id TEXT NOT NULL DEFAULT '{LOCAL_USER}';
    DROP INDEX memories_scope_kind;
    DROP INDEX memories_agent;
    DROP INDEX activity_agent;
    CREATE INDEX memories_user_scope_kind ON memories(user_id, scope, kind);
    CREATE INDEX memories_user_agent ON memories(user_id, agent);
    CREATE INDEX activity_user_agent ON activity(user_id, agent, id);

    CREATE TABLE users (
        id         TEXT PRIMARY KEY,
        email      TEXT,
        name       TEXT,
        created_at TEXT NOT NULL DEFAULT ({NOW})
    );
    INSERT INTO users (id, name) VALUES ('{LOCAL_USER}', 'Local user');
    CREATE TABLE identities (
        issuer     TEXT NOT NULL,
        subject    TEXT NOT NULL,
        user_id    TEXT NOT NULL REFERENCES users(id),
        created_at TEXT NOT NULL DEFAULT ({NOW}),
        PRIMARY KEY (issuer, subject)
    );
    CREATE TABLE api_tokens (
        id           TEXT PRIMARY KEY,
        user_id      TEXT NOT NULL REFERENCES users(id),
        hash         TEXT NOT NULL UNIQUE,
        prefix       TEXT NOT NULL,
        name         TEXT NOT NULL,
        agent        TEXT NOT NULL,
        read_only    INTEGER NOT NULL DEFAULT 0,
        created_at   TEXT NOT NULL DEFAULT ({NOW}),
        last_used_at TEXT,
        revoked_at   TEXT
    );
    CREATE INDEX api_tokens_user ON api_tokens(user_id);
    CREATE TABLE web_sessions (
        hash       TEXT PRIMARY KEY,
        user_id    TEXT NOT NULL REFERENCES users(id),
        created_at TEXT NOT NULL DEFAULT ({NOW}),
        expires_at TEXT NOT NULL
    );
    """,
]

COLUMNS = "id, content, kind, scope, agent, created_at, user_id"
ACTIVITY_COLUMNS = "id, at, agent, tool, scope, detail, results"
TOKEN_COLUMNS = "id, user_id, name, agent, prefix, read_only, created_at, last_used_at"


def to_fts_query(text: str) -> str:
    # Raw user text is not safe as an FTS5 query: '-', ':', '"', 'AND', 'NEAR'
    # are operators. Quote each word so it's matched literally, and OR them so
    # a memory matching only some words still comes back. BM25 ranks memories
    # that match more (and rarer) words higher.
    tokens = re.findall(r"\w+", text.lower())
    return " OR ".join(f'"{t}"' for t in tokens)


def _where(filter: Filter) -> tuple[str, list]:
    sql, params = " AND m.user_id = ?", [filter.user_id]
    if scopes := filter.scopes():
        sql += f" AND m.scope IN ({', '.join('?' * len(scopes))})"
        params += scopes
    if filter.kind:
        sql += " AND m.kind = ?"
        params.append(filter.kind)
    if filter.agent:
        sql += " AND m.agent = ?"
        params.append(filter.agent)
    return sql, params


def _memory(row: sqlite3.Row) -> Memory:
    return Memory(**{k: row[k] for k in row.keys() if k != "pk"})


def _token(row: sqlite3.Row) -> ApiToken:
    return ApiToken(**{**row, "read_only": bool(row["read_only"])})


class SqliteStore:
    def __init__(self, path: str | Path):
        if str(path) != ":memory:":
            Path(path).expanduser().parent.mkdir(parents=True, exist_ok=True)
            path = Path(path).expanduser()
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        # WAL lets several agents read while one writes: needed once multiple
        # MCP clients share the same file.
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.execute("PRAGMA busy_timeout = 5000")
        self._migrate()

    def _migrate(self) -> None:
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        for i, sql in enumerate(MIGRATIONS[version:], start=version + 1):
            self.conn.executescript(f"BEGIN; {sql}; PRAGMA user_version = {i}; COMMIT;")

    def add(self, memory: NewMemory) -> Memory:
        with self.conn:
            row = self.conn.execute(
                f"""INSERT INTO memories (id, content, kind, scope, agent, user_id) VALUES (?, ?, ?, ?, ?, ?)
                RETURNING {COLUMNS}""",
                (uuid.uuid4().hex, memory.content.strip(), memory.kind, memory.scope, memory.agent, memory.user_id),
            ).fetchone()
        return Memory(**row)

    def get(self, ids: list[str], user_id: str = LOCAL_USER) -> list[Memory]:
        if not ids:
            return []
        rows = self.conn.execute(
            f"SELECT {COLUMNS} FROM memories WHERE user_id = ? AND id IN ({', '.join('?' * len(ids))})",
            [user_id, *ids],
        )
        return [Memory(**r) for r in rows]

    def delete(self, id: str, user_id: str = LOCAL_USER) -> bool:
        with self.conn:
            return self.conn.execute("DELETE FROM memories WHERE id = ? AND user_id = ?", (id, user_id)).rowcount > 0

    def list(self, filter: Filter, limit: int) -> list[Memory]:
        return self.page(filter, limit)[0]

    def page(self, filter: Filter, limit: int, cursor: str | None = None) -> tuple[list[Memory], str | None]:
        where, params = _where(filter)
        if cursor:
            where += " AND m.pk < ?"
            params.append(int(cursor))
        # One extra row tells us whether a next page exists without a COUNT.
        rows = self.conn.execute(
            f"SELECT pk, {COLUMNS} FROM memories m WHERE 1 = 1 {where} ORDER BY m.pk DESC LIMIT ?",
            [*params, limit + 1],
        ).fetchall()
        next_cursor = str(rows[limit - 1]["pk"]) if len(rows) > limit else None
        return [_memory(r) for r in rows[:limit]], next_cursor

    def iter_all(self, batch_size: int) -> Iterator[list[Memory]]:
        # Keyset pagination (pk > last) instead of OFFSET: stays fast on large
        # tables and doesn't skip rows if something is deleted mid-iteration.
        last = 0
        while True:
            rows = self.conn.execute(
                f"SELECT pk, {COLUMNS} FROM memories WHERE pk > ? ORDER BY pk LIMIT ?", (last, batch_size)
            ).fetchall()
            if not rows:
                return
            last = rows[-1]["pk"]
            yield [_memory(r) for r in rows]

    def keyword_search(self, query: str, filter: Filter, limit: int) -> list[Hit]:
        fts_query = to_fts_query(query)
        if not fts_query:
            return []
        where, params = _where(filter)
        # bm25() is negative and lower is better; negate so higher = more relevant.
        rows = self.conn.execute(
            f"""
            SELECT m.id, -bm25(memories_fts) AS score
            FROM memories_fts JOIN memories m ON m.pk = memories_fts.rowid
            WHERE memories_fts MATCH ? {where}
            ORDER BY score DESC LIMIT ?
            """,
            [fts_query, *params, limit],
        )
        return [Hit(r["id"], r["score"]) for r in rows]

    def summary(self, user_id: str = LOCAL_USER) -> list[Group]:
        rows = self.conn.execute(
            """
            SELECT scope, kind, agent, COUNT(*) AS count, MIN(created_at) AS first_at, MAX(created_at) AS last_at
            FROM memories WHERE user_id = ? GROUP BY scope, kind, agent
            """,
            (user_id,),
        )
        return [Group(**r) for r in rows]

    def log_activity(self, activity: NewActivity) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO activity (agent, tool, scope, detail, results, user_id) VALUES (?, ?, ?, ?, ?, ?)",
                (activity.agent, activity.tool, activity.scope, activity.detail, activity.results, activity.user_id),
            )

    def activity(
        self, agent: str | None, limit: int, before: int | None = None, user_id: str = LOCAL_USER
    ) -> list[Activity]:
        sql, params = f"SELECT {ACTIVITY_COLUMNS} FROM activity WHERE user_id = ?", [user_id]
        if agent:
            sql += " AND agent = ?"
            params.append(agent)
        if before:
            sql += " AND id < ?"
            params.append(before)
        rows = self.conn.execute(f"{sql} ORDER BY id DESC LIMIT ?", [*params, limit])
        return [Activity(**r) for r in rows]

    def activity_summary(self, user_id: str = LOCAL_USER) -> list[ActivityGroup]:
        rows = self.conn.execute(
            """SELECT agent, tool, COUNT(*) AS count, MAX(at) AS last_at FROM activity
            WHERE user_id = ? GROUP BY agent, tool""",
            (user_id,),
        )
        return [ActivityGroup(**r) for r in rows]

    # --- accounts ---

    def get_user(self, user_id: str) -> User | None:
        row = self.conn.execute("SELECT id, email, name, created_at FROM users WHERE id = ?", (user_id,)).fetchone()
        return User(**row) if row else None

    def create_user(self, email: str | None = None, name: str | None = None) -> User:
        with self.conn:
            row = self.conn.execute(
                "INSERT INTO users (id, email, name) VALUES (?, ?, ?) RETURNING id, email, name, created_at",
                (f"usr_{uuid.uuid4().hex}", email, name),
            ).fetchone()
        return User(**row)

    def find_identity(self, issuer: str, subject: str) -> User | None:
        row = self.conn.execute(
            "SELECT user_id FROM identities WHERE issuer = ? AND subject = ?", (issuer, subject)
        ).fetchone()
        return self.get_user(row["user_id"]) if row else None

    def user_for_identity(self, issuer: str, subject: str, email: str | None, name: str | None) -> User:
        if existing := self.find_identity(issuer, subject):
            return existing
        user = self.create_user(email, name)
        with self.conn:
            # Two first sign-ins racing: the primary key keeps one identity and
            # the loser's freshly created user stays unused.
            self.conn.execute(
                "INSERT OR IGNORE INTO identities (issuer, subject, user_id) VALUES (?, ?, ?)",
                (issuer, subject, user.id),
            )
        owner = self.conn.execute(
            "SELECT user_id FROM identities WHERE issuer = ? AND subject = ?", (issuer, subject)
        ).fetchone()["user_id"]
        return user if owner == user.id else self.get_user(owner)

    def create_api_token(self, user_id: str, name: str, agent: str, read_only: bool = False) -> tuple[str, ApiToken]:
        token = new_token(API_TOKEN_PREFIX)
        with self.conn:
            row = self.conn.execute(
                f"""INSERT INTO api_tokens (id, user_id, hash, prefix, name, agent, read_only)
                VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING {TOKEN_COLUMNS}""",
                (f"tok_{uuid.uuid4().hex}", user_id, token_hash(token), token[:10], name, agent, int(read_only)),
            ).fetchone()
        return token, _token(row)

    def verify_api_token(self, token: str) -> ApiToken | None:
        with self.conn:
            row = self.conn.execute(
                f"""UPDATE api_tokens SET last_used_at = {NOW} WHERE hash = ? AND revoked_at IS NULL
                RETURNING {TOKEN_COLUMNS}""",
                (token_hash(token),),
            ).fetchone()
        return _token(row) if row else None

    def list_api_tokens(self, user_id: str) -> list[ApiToken]:
        rows = self.conn.execute(
            f"SELECT {TOKEN_COLUMNS} FROM api_tokens WHERE user_id = ? AND revoked_at IS NULL ORDER BY created_at DESC",
            (user_id,),
        )
        return [_token(r) for r in rows]

    def revoke_api_token(self, token_id: str, user_id: str) -> bool:
        with self.conn:
            return (
                self.conn.execute(
                    f"UPDATE api_tokens SET revoked_at = {NOW} WHERE id = ? AND user_id = ? AND revoked_at IS NULL",
                    (token_id, user_id),
                ).rowcount
                > 0
            )

    def create_web_session(self, user_id: str, ttl_seconds: int) -> str:
        session = new_token()
        with self.conn:
            self.conn.execute(
                "INSERT INTO web_sessions (hash, user_id, expires_at) "
                "VALUES (?, ?, strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?))",
                (token_hash(session), user_id, f"{int(ttl_seconds):+d} seconds"),
            )
        return session

    def web_session_user(self, session: str) -> str | None:
        row = self.conn.execute(
            f"SELECT user_id FROM web_sessions WHERE hash = ? AND expires_at > {NOW}", (token_hash(session),)
        ).fetchone()
        return row["user_id"] if row else None

    def delete_web_session(self, session: str) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM web_sessions WHERE hash = ?", (token_hash(session),))
