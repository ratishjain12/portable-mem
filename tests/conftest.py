import os
import re
import uuid

import pytest

from adapters.store.sqlite import SqliteStore
from adapters.vector.sqlite_vec import SqliteVecIndex

# Server-backed adapters run only when pointed at a server (see docker-compose.yml).
PG_URL = os.environ.get("PORTABLE_MEM_TEST_PG_URL")
QDRANT_URL = os.environ.get("PORTABLE_MEM_TEST_QDRANT_URL")


def reset_postgres():
    if not PG_URL:
        pytest.skip("PORTABLE_MEM_TEST_PG_URL not set")
    import psycopg

    with psycopg.connect(PG_URL, autocommit=True) as conn:
        conn.execute("DROP TABLE IF EXISTS memories, activity, web_sessions, api_tokens, identities, users, schema_migrations, memory_vectors, memory_vectors_info, memory_vectors_info_v2")


def _postgres_store(request):
    reset_postgres()
    from adapters.store.postgres import PostgresStore

    return PostgresStore(PG_URL)


def _pgvector_index(request):
    reset_postgres()
    from adapters.vector.pgvector import PgVectorIndex

    return PgVectorIndex(PG_URL)


def _qdrant_local(request):
    from adapters.vector.qdrant import QdrantIndex

    return QdrantIndex(":memory:")


def _qdrant_server(request):
    if not QDRANT_URL:
        pytest.skip("PORTABLE_MEM_TEST_QDRANT_URL not set")
    from adapters.vector.qdrant import QdrantIndex

    index = QdrantIndex(QDRANT_URL, collection=f"test_{uuid.uuid4().hex}")
    request.addfinalizer(lambda: index.client.delete_collection(index.collection))
    return index


# Every adapter listed here runs the full contract suite. Adding a backend =
# adding one line, and it must pass the same tests as the others.
STORES = {
    "sqlite": lambda request: SqliteStore(":memory:"),
    "postgres": _postgres_store,
}
VECTOR_INDEXES = {
    "sqlite-vec": lambda request: SqliteVecIndex(":memory:"),
    "pgvector": _pgvector_index,
    "qdrant-local": _qdrant_local,
    "qdrant-server": _qdrant_server,
}


# Full stacks as environment variables, for tests that go through config.py
# (in-process) or spawn the MCP server (subprocess).
def _sqlite_stack(tmp):
    return {"PORTABLE_MEM_STORE_URL": str(tmp / "memory.db")}


def _sqlite_qdrant_local_stack(tmp):
    return {**_sqlite_stack(tmp), "PORTABLE_MEM_VECTOR": "qdrant", "PORTABLE_MEM_VECTOR_URL": ":memory:"}


def _postgres_pgvector_stack(tmp):
    reset_postgres()
    return {"PORTABLE_MEM_STORE": "postgres", "PORTABLE_MEM_STORE_URL": PG_URL, "PORTABLE_MEM_VECTOR": "pgvector"}


def _postgres_qdrant_stack(tmp):
    reset_postgres()
    if not QDRANT_URL:
        pytest.skip("PORTABLE_MEM_TEST_QDRANT_URL not set")
    return {
        "PORTABLE_MEM_STORE": "postgres",
        "PORTABLE_MEM_STORE_URL": PG_URL,
        "PORTABLE_MEM_VECTOR": "qdrant",
        "PORTABLE_MEM_VECTOR_URL": QDRANT_URL,
        "PORTABLE_MEM_QDRANT_COLLECTION": f"test_{uuid.uuid4().hex}",
    }


STACKS = {
    "sqlite+sqlite-vec": _sqlite_stack,
    "sqlite+qdrant-local": _sqlite_qdrant_local_stack,
    "postgres+pgvector": _postgres_pgvector_stack,
    "postgres+qdrant": _postgres_qdrant_stack,
}


@pytest.fixture(params=STACKS)
def stack_env(request, tmp_path):
    env = STACKS[request.param](tmp_path)
    yield env
    if env.get("PORTABLE_MEM_QDRANT_COLLECTION", "").startswith("test_"):
        from qdrant_client import QdrantClient

        QdrantClient(url=env["PORTABLE_MEM_VECTOR_URL"]).delete_collection(env["PORTABLE_MEM_QDRANT_COLLECTION"])


@pytest.fixture(params=STORES)
def store(request):
    return STORES[request.param](request)


@pytest.fixture(params=VECTOR_INDEXES)
def index(request):
    return VECTOR_INDEXES[request.param](request)


# Words that mean the same thing share a dimension, so this fake "understands"
# paraphrases keyword search can't match: "pnpm" ~ "package manager".
CONCEPTS = {
    "pnpm": 0, "npm": 0, "package": 0, "manager": 0,
    "coffee": 1, "espresso": 1,
    "lives": 2, "city": 2, "pune": 2, "bangalore": 2,
}


class FakeEmbedder:
    model = "fake:concepts"
    dim = 4

    def __init__(self):
        self.calls = 0

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for word in re.findall(r"\w+", text.lower()):
            vec[CONCEPTS.get(word, 3)] += 1.0
        return vec

    def embed_documents(self, texts):
        self.calls += 1
        return [self._embed(t) for t in texts]

    def embed_query(self, text):
        self.calls += 1
        return self._embed(text)


@pytest.fixture
def fake_embedder():
    return FakeEmbedder()
