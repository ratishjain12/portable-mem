import pytest

from adapters.store.sqlite import SqliteStore
from adapters.vector.sqlite_vec import SqliteVecIndex
from memory import IndexMismatch, MemoryService, rrf
from models import Filter, Hit, NewActivity, NewMemory


@pytest.fixture
def service(fake_embedder):
    return MemoryService(SqliteStore(":memory:"), fake_embedder, SqliteVecIndex(":memory:"))


def ids(hits):
    return [h.id for h in hits]


def test_rrf_rewards_appearing_in_both_lists():
    keyword = [Hit("a", 9.0), Hit("b", 5.0)]
    vector = [Hit("d", 0.9), Hit("b", 0.8)]
    # b is 2nd in both; a and d are 1st but each in only one list.
    assert ids(rrf([keyword, vector]))[0] == "b"


def test_rrf_ignores_raw_scores():
    huge = [Hit("a", 1000.0), Hit("b", 999.0)]
    tiny = [Hit("b", 0.002), Hit("a", 0.001)]
    fused = rrf([huge, tiny])
    assert fused[0].score == pytest.approx(fused[1].score)


def test_recall_finds_paraphrase_keyword_search_misses(service):
    target = service.remember(NewMemory("I always use pnpm"))
    service.remember(NewMemory("User likes dark roast coffee"))

    assert service.store.keyword_search("favourite package manager", Filter(), 5) == []
    assert service.recall("favourite package manager")[0].id == target.id


def test_recall_still_finds_exact_identifiers(service):
    target = service.remember(NewMemory("Ticket FCWC-4821 tracks the Bedrock timeout"))
    service.remember(NewMemory("Ticket FCWC-4812 tracks dark mode"))

    assert service.recall("FCWC-4821")[0].id == target.id


def test_recall_respects_filter(service):
    service.remember(NewMemory("Uses pnpm workspaces", scope="project:other"))
    mine = service.remember(NewMemory("Uses pnpm 9", scope="project:mem"))

    assert [m.id for m in service.recall("pnpm", Filter(scope="project:mem"))] == [mine.id]


def test_recall_attaches_scores(service):
    service.remember(NewMemory("User prefers pnpm"))
    assert service.recall("pnpm")[0].score > 0


def test_forget_removes_from_both_indexes(service):
    memory = service.remember(NewMemory("User lives in Pune"))
    assert service.forget(memory.id)
    assert service.recall("Pune city") == []


def test_keyword_only_mode():
    service = MemoryService(SqliteStore(":memory:"))
    memory = service.remember(NewMemory("User prefers pnpm"))
    assert service.recall("pnpm")[0].id == memory.id


def test_embedder_and_index_must_come_together(fake_embedder):
    with pytest.raises(ValueError):
        MemoryService(SqliteStore(":memory:"), fake_embedder, None)


def test_fresh_index_backfills_existing_memories(fake_embedder):
    store = SqliteStore(":memory:")
    old = store.add(NewMemory("I always use pnpm"))  # saved before vectors existed

    service = MemoryService(store, fake_embedder, SqliteVecIndex(":memory:"))

    assert service.recall("favourite package manager")[0].id == old.id


def test_changed_embedding_model_is_refused_until_reindex(fake_embedder):
    store, index = SqliteStore(":memory:"), SqliteVecIndex(":memory:")
    index.reset("some-other-model", 4)

    with pytest.raises(IndexMismatch):
        MemoryService(store, fake_embedder, index)

    service = MemoryService(store, fake_embedder, index, check_index=False)
    service.reindex()
    assert index.info() == (fake_embedder.model, fake_embedder.dim)


def test_index_failure_does_not_lose_the_memory(service, monkeypatch):
    def broken(*_):
        raise RuntimeError("vector db down")

    monkeypatch.setattr(service.index, "upsert", broken)
    memory = service.remember(NewMemory("User prefers pnpm"))

    assert service.store.get([memory.id])
    assert service.recall("pnpm")[0].id == memory.id  # still found by keyword

    monkeypatch.undo()
    service.reindex()
    assert service.recall("favourite package manager")[0].id == memory.id


def test_recording_activity_never_fails_the_caller(service, monkeypatch):
    def broken(*_):
        raise RuntimeError("disk full")

    monkeypatch.setattr(service.store, "log_activity", broken)
    service.record(NewActivity("cursor", "recall"))


def test_recall_agent_filter_applies_to_vector_hits(service):
    service.remember(NewMemory("User prefers pnpm", agent="cursor"))
    service.remember(NewMemory("Use npm for this package", agent="claude-code"))

    results = service.recall("which package manager?", Filter(agent="claude-code"))

    assert [m.agent for m in results] == ["claude-code"]
