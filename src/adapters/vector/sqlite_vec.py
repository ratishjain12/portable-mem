import sqlite3
from pathlib import Path

import sqlite_vec

from models import Filter, Hit, Memory


# v2 adds user_id. A new info table means an index built by an older version
# reports no info, and the service rebuilds it from the store.
INFO_TABLE = "vec_info_v2"


class SqliteVecIndex:
    """Vectors in a sqlite-vec `vec0` table. user_id, kind and scope are
    metadata columns so filters apply inside the KNN search; filtering after
    a top-k search would silently return fewer than k results."""

    def __init__(self, path: str | Path):
        if str(path) != ":memory:":
            path = Path(path).expanduser()
            path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.enable_load_extension(True)
        sqlite_vec.load(self.conn)
        self.conn.enable_load_extension(False)
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.execute("PRAGMA busy_timeout = 5000")
        self.conn.execute(f"CREATE TABLE IF NOT EXISTS {INFO_TABLE} (model TEXT NOT NULL, dim INTEGER NOT NULL)")

    def info(self) -> tuple[str, int] | None:
        row = self.conn.execute(f"SELECT model, dim FROM {INFO_TABLE}").fetchone()
        return (row[0], row[1]) if row else None

    def reset(self, model: str, dim: int) -> None:
        # The vector width is fixed at table creation, so a new model means a new table.
        with self.conn:
            self.conn.execute("DROP TABLE IF EXISTS vec_memories")
            self.conn.execute(
                f"""
                CREATE VIRTUAL TABLE vec_memories USING vec0(
                    id TEXT PRIMARY KEY,
                    embedding float[{int(dim)}] distance_metric=cosine,
                    user_id TEXT,
                    kind TEXT,
                    scope TEXT
                )
                """
            )
            self.conn.execute(f"DELETE FROM {INFO_TABLE}")
            self.conn.execute(f"INSERT INTO {INFO_TABLE} (model, dim) VALUES (?, ?)", (model, dim))

    def upsert(self, memory: Memory, vector: list[float]) -> None:
        # vec0 has no ON CONFLICT support, so upsert is delete + insert.
        with self.conn:
            self.conn.execute("DELETE FROM vec_memories WHERE id = ?", (memory.id,))
            self.conn.execute(
                "INSERT INTO vec_memories (id, embedding, user_id, kind, scope) VALUES (?, ?, ?, ?, ?)",
                (memory.id, sqlite_vec.serialize_float32(vector), memory.user_id, memory.kind, memory.scope),
            )

    def delete(self, id: str) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM vec_memories WHERE id = ?", (id,))

    def search(self, vector: list[float], filter: Filter, limit: int) -> list[Hit]:
        sql = "SELECT id, distance FROM vec_memories WHERE embedding MATCH ? AND k = ? AND user_id = ?"
        params: list = [sqlite_vec.serialize_float32(vector), limit, filter.user_id]
        if scopes := filter.scopes():
            sql += f" AND scope IN ({', '.join('?' * len(scopes))})"
            params += scopes
        if filter.kind:
            sql += " AND kind = ?"
            params.append(filter.kind)
        sql += " ORDER BY distance"
        # cosine distance = 1 - cosine similarity; report similarity so higher = better.
        return [Hit(id, 1.0 - distance) for id, distance in self.conn.execute(sql, params)]
