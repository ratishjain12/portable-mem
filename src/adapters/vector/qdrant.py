import os
import uuid

from qdrant_client import QdrantClient, models

from models import Filter, Hit, Memory

# Qdrant point ids must be integers or UUIDs. Deriving one with uuid5 works for
# any memory id format; the original id travels in the payload.
POINT_NAMESPACE = uuid.UUID("5b0c1f0e-7a4e-4d1c-9a65-6f2b3c7d9e10")


# v2 adds user_id to the payload; an older collection reports no info and is rebuilt.
SCHEMA = 2


def _point_id(memory_id: str) -> str:
    return str(uuid.uuid5(POINT_NAMESPACE, memory_id))


class QdrantIndex:
    """url: http(s)://host:port for a server, ":memory:" for an in-process
    index, or a directory path for local on-disk storage."""

    def __init__(self, url: str, collection: str = "portable_mem", api_key: str | None = None):
        self._server = url.startswith(("http://", "https://"))
        if self._server:
            self.client = QdrantClient(url=url, api_key=api_key)
        elif url == ":memory:":
            self.client = QdrantClient(location=":memory:")
        else:
            self.client = QdrantClient(path=os.path.expanduser(url))
        self.collection = collection

    def info(self) -> tuple[str, int] | None:
        if not self.client.collection_exists(self.collection):
            return None
        meta = self.client.get_collection(self.collection).config.metadata or {}
        if meta.get("schema") != SCHEMA or "model" not in meta:
            return None
        return (meta["model"], int(meta["dim"]))

    def reset(self, model: str, dim: int) -> None:
        if self.client.collection_exists(self.collection):
            self.client.delete_collection(self.collection)
        self.client.create_collection(
            self.collection,
            vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE),
            metadata={"model": model, "dim": dim, "schema": SCHEMA},
        )
        # Payload indexes let Qdrant filter *during* the HNSW traversal rather
        # than after it, so filtered searches still return k results. Local
        # mode does brute-force search and ignores them.
        if self._server:
            for field in ("user_id", "scope", "kind"):
                self.client.create_payload_index(self.collection, field, models.PayloadSchemaType.KEYWORD)

    def upsert(self, memory: Memory, vector: list[float]) -> None:
        # wait=True: Qdrant applies writes asynchronously by default, so a
        # recall right after remember could otherwise miss the new memory.
        self.client.upsert(
            self.collection,
            points=[
                models.PointStruct(
                    id=_point_id(memory.id),
                    vector=vector,
                    payload={"memory_id": memory.id, "user_id": memory.user_id, "kind": memory.kind, "scope": memory.scope},
                )
            ],
            wait=True,
        )

    def delete(self, id: str) -> None:
        self.client.delete(self.collection, points_selector=models.PointIdsList(points=[_point_id(id)]), wait=True)

    def search(self, vector: list[float], filter: Filter, limit: int) -> list[Hit]:
        conditions = [models.FieldCondition(key="user_id", match=models.MatchValue(value=filter.user_id))]
        if scopes := filter.scopes():
            conditions.append(models.FieldCondition(key="scope", match=models.MatchAny(any=scopes)))
        if filter.kind:
            conditions.append(models.FieldCondition(key="kind", match=models.MatchValue(value=filter.kind)))
        result = self.client.query_points(
            self.collection,
            query=vector,
            query_filter=models.Filter(must=conditions),
            limit=limit,
            with_payload=["memory_id"],
        )
        # Cosine collections already return similarity (higher = better).
        return [Hit(p.payload["memory_id"], p.score) for p in result.points]
