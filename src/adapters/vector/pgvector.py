import psycopg

from models import Filter, Hit, Memory

# pgvector's HNSW index supports `vector` columns up to 2000 dimensions.
# Larger models (e.g. text-embedding-3-large, 3072) fall back to exact search.
HNSW_MAX_DIM = 2000
# v2 adds user_id; an index from an older version reports no info and is rebuilt.
INFO_TABLE = "memory_vectors_info_v2"


def _literal(vector: list[float]) -> str:
    return "[" + ",".join(map(str, vector)) + "]"


class PgVectorIndex:
    def __init__(self, url: str):
        self.conn = psycopg.connect(url, autocommit=True)
        # Needs CREATE privilege on the database; managed Postgres (RDS, Neon,
        # Supabase) allows it for the vector extension.
        self.conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        self.conn.execute(f"CREATE TABLE IF NOT EXISTS {INFO_TABLE} (model TEXT NOT NULL, dim INT NOT NULL)")
        # An HNSW scan returns its ef_search nearest candidates and *then*
        # applies WHERE, so a selective filter can leave fewer than k rows.
        # Iterative scans (pgvector >= 0.8) keep scanning until k rows match.
        self.conn.execute("SET hnsw.iterative_scan = strict_order")

    def info(self) -> tuple[str, int] | None:
        row = self.conn.execute(f"SELECT model, dim FROM {INFO_TABLE}").fetchone()
        return (row[0], row[1]) if row else None

    def reset(self, model: str, dim: int) -> None:
        dim = int(dim)
        with self.conn.transaction():
            self.conn.execute("DROP TABLE IF EXISTS memory_vectors")
            self.conn.execute(
                f"""
                CREATE TABLE memory_vectors (
                    id        TEXT PRIMARY KEY,
                    embedding vector({dim}) NOT NULL,
                    user_id   TEXT NOT NULL,
                    kind      TEXT NOT NULL,
                    scope     TEXT NOT NULL
                )
                """
            )
            if dim <= HNSW_MAX_DIM:
                self.conn.execute("CREATE INDEX ON memory_vectors USING hnsw (embedding vector_cosine_ops)")
            self.conn.execute("CREATE INDEX ON memory_vectors (user_id, scope, kind)")
            self.conn.execute(f"DELETE FROM {INFO_TABLE}")
            self.conn.execute(f"INSERT INTO {INFO_TABLE} (model, dim) VALUES (%s, %s)", (model, dim))

    def upsert(self, memory: Memory, vector: list[float]) -> None:
        self.conn.execute(
            """
            INSERT INTO memory_vectors (id, embedding, user_id, kind, scope) VALUES (%s, %s::vector, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET embedding = excluded.embedding, kind = excluded.kind, scope = excluded.scope
            """,
            (memory.id, _literal(vector), memory.user_id, memory.kind, memory.scope),
        )

    def delete(self, id: str) -> None:
        self.conn.execute("DELETE FROM memory_vectors WHERE id = %s", (id,))

    def search(self, vector: list[float], filter: Filter, limit: int) -> list[Hit]:
        where, params = " AND user_id = %s", [filter.user_id]
        if scopes := filter.scopes():
            where += " AND scope = ANY(%s)"
            params.append(scopes)
        if filter.kind:
            where += " AND kind = %s"
            params.append(filter.kind)
        q = _literal(vector)
        # ORDER BY must be the distance operator expression itself for the
        # planner to use the HNSW index.
        rows = self.conn.execute(
            f"""
            SELECT id, embedding <=> %s::vector AS distance FROM memory_vectors
            WHERE TRUE {where}
            ORDER BY embedding <=> %s::vector LIMIT %s
            """,
            [q, *params, q, limit],
        )
        # <=> is cosine distance; report similarity so higher = better.
        return [Hit(id, 1.0 - distance) for id, distance in rows]
