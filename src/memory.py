from __future__ import annotations  # `def list` would shadow list[...] in annotations

import logging

from models import KINDS, LOCAL_USER, Activity, Filter, Hit, Memory, NewActivity, NewMemory

UNKNOWN_AGENT = "unknown"
from ports import Embedder, MemoryStore, VectorIndex

log = logging.getLogger(__name__)


class IndexMismatch(RuntimeError):
    pass


def rrf(result_lists: list[list[Hit]], k: int = 60) -> list[Hit]:
    """Reciprocal Rank Fusion. BM25 scores and cosine similarities live on
    different scales, so only ranks are combined: each list contributes
    1 / (k + rank). k=60 (from the original paper) damps the advantage of the
    very top ranks, so appearing in both lists beats being first in only one."""
    scores: dict[str, float] = {}
    for hits in result_lists:
        for rank, hit in enumerate(hits):
            scores[hit.id] = scores.get(hit.id, 0.0) + 1.0 / (k + rank + 1)
    return [Hit(id, s) for id, s in sorted(scores.items(), key=lambda kv: kv[1], reverse=True)]


class MemoryService:
    def __init__(
        self,
        store: MemoryStore,
        embedder: Embedder | None = None,
        index: VectorIndex | None = None,
        check_index: bool = True,
    ):
        if (embedder is None) != (index is None):
            raise ValueError("embedder and vector index must be configured together")
        self.store = store
        self.embedder = embedder
        self.index = index
        if index is not None and check_index:
            self._check_index()

    def _check_index(self) -> None:
        built_with = self.index.info()
        expected = (self.embedder.model, self.embedder.dim)
        if built_with is None:
            self.reindex()
        elif built_with != expected:
            raise IndexMismatch(
                f"vector index was built with {built_with}, embedder is {expected}; run `portable-mem reindex`"
            )

    def remember(self, memory: NewMemory) -> Memory:
        # Embed before writing: if the provider is down, nothing is persisted
        # and the caller sees the error.
        vector = self.embedder.embed_documents([memory.content])[0] if self.embedder else None
        saved = self.store.add(memory)
        if vector is not None:
            # Two writes to two systems can't be atomic. The store is the source
            # of truth; if the index write fails the memory is still findable by
            # keyword, and `reindex` repairs the gap.
            try:
                self.index.upsert(saved, vector)
            except Exception:
                log.exception("vector index write failed for %s; run reindex", saved.id)
        return saved

    def recall(self, query: str, filter: Filter = Filter(), limit: int = 5) -> list[Memory]:
        # Each retriever returns a bigger candidate pool than needed, so a memory
        # ranked e.g. 8th by keyword but 1st by vector can still win after fusion.
        pool = limit * 4
        result_lists = [self.store.keyword_search(query, filter, pool)]
        if self.index is not None:
            result_lists.append(self.index.search(self.embedder.embed_query(query), filter, pool))

        fused = rrf(result_lists)
        if not filter.agent:
            fused = fused[:limit]
        by_id = {m.id: m for m in self.store.get([h.id for h in fused], filter.user_id)}
        results = []
        for hit in fused:
            memory = by_id.get(hit.id)
            # A vector hit can outlive its memory if a delete half-failed; and
            # the vector index can't filter by agent, so that happens here.
            if memory is None or (filter.agent and memory.agent != filter.agent):
                continue
            memory.score = round(hit.score, 5)
            results.append(memory)
            if len(results) == limit:
                break
        return results

    def get(self, id: str, user_id: str = LOCAL_USER) -> Memory | None:
        return next(iter(self.store.get([id], user_id)), None)

    def list(self, filter: Filter = Filter(), limit: int = 50) -> list[Memory]:
        return self.store.list(filter, limit)

    def page(self, filter: Filter = Filter(), limit: int = 50, cursor: str | None = None):
        return self.store.page(filter, limit, cursor)

    def forget(self, id: str, user_id: str = LOCAL_USER) -> bool:
        deleted = self.store.delete(id, user_id)
        # The index has no notion of ownership for deletes, so only touch it
        # once the store has confirmed the memory was this user's.
        if deleted and self.index is not None:
            self.index.delete(id)
        return deleted

    def reindex(self, batch_size: int = 64) -> int:
        self.index.reset(self.embedder.model, self.embedder.dim)
        count = 0
        for batch in self.store.iter_all(batch_size):
            vectors = self.embedder.embed_documents([m.content for m in batch])
            for memory, vector in zip(batch, vectors, strict=True):
                self.index.upsert(memory, vector)
            count += len(batch)
        log.info("reindexed %d memories with %s", count, self.embedder.model)
        return count

    def record(self, activity: NewActivity) -> None:
        # Bookkeeping must never fail the tool call it describes.
        try:
            self.store.log_activity(activity)
        except Exception:
            log.exception("could not record %s activity", activity.tool)

    def activity(
        self, agent: str | None = None, limit: int = 50, before: int | None = None, user_id: str = LOCAL_USER
    ) -> list[Activity]:
        return self.store.activity(agent, limit, before, user_id)

    def projects(self, user_id: str = LOCAL_USER) -> list[dict]:
        """One entry per scope: counts by kind, who wrote there, when."""
        projects: dict[str, dict] = {}
        for g in self.store.summary(user_id):
            p = projects.setdefault(
                g.scope,
                {"scope": g.scope, "total": 0, "kinds": dict.fromkeys(KINDS, 0), "agents": set(),
                 "first_at": g.first_at, "last_at": g.last_at},
            )
            p["total"] += g.count
            p["kinds"][g.kind] += g.count
            p["agents"].add(g.agent or UNKNOWN_AGENT)
            p["first_at"] = min(p["first_at"], g.first_at)
            p["last_at"] = max(p["last_at"], g.last_at)
        for p in projects.values():
            p["agents"] = sorted(p["agents"])
        return sorted(projects.values(), key=lambda p: p["last_at"], reverse=True)

    def integrations(self, user_id: str = LOCAL_USER) -> list[dict]:
        """One entry per agent, merging what it wrote (memories) with what it
        did (activity: recalls leave no memory behind)."""
        agents: dict[str, dict] = {}

        def entry(name: str, at: str) -> dict:
            return agents.setdefault(
                name,
                {"agent": name, "memories": 0, "kinds": dict.fromkeys(KINDS, 0), "scopes": set(), "tools": {},
                 "first_seen": at, "last_seen": at},
            )

        for g in self.store.summary(user_id):
            a = entry(g.agent or UNKNOWN_AGENT, g.first_at)
            a["memories"] += g.count
            a["kinds"][g.kind] += g.count
            a["scopes"].add(g.scope)
            a["first_seen"] = min(a["first_seen"], g.first_at)
            a["last_seen"] = max(a["last_seen"], g.last_at)
        for g in self.store.activity_summary(user_id):
            a = entry(g.agent, g.last_at)
            a["tools"][g.tool] = g.count
            a["last_seen"] = max(a["last_seen"], g.last_at)
        for a in agents.values():
            a["scopes"] = sorted(a["scopes"])
        return sorted(agents.values(), key=lambda a: a["last_seen"], reverse=True)
