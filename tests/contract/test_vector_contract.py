"""Behaviour every VectorIndex adapter must have. Runs once per adapter in
conftest.VECTOR_INDEXES."""

import pytest

from models import Filter, Memory


def mem(id: str, kind: str = "semantic", scope: str = "global") -> Memory:
    return Memory(id=id, content="", kind=kind, scope=scope, agent=None, created_at="")


@pytest.fixture
def ready(index):
    index.reset("test-model", 3)
    return index


def test_new_index_has_no_info(index):
    assert index.info() is None


def test_reset_records_model(index):
    index.reset("model-a", 3)
    assert index.info() == ("model-a", 3)
    index.reset("model-b", 5)
    assert index.info() == ("model-b", 5)


def test_search_returns_nearest_first(ready):
    ready.upsert(mem("near"), [1.0, 0.0, 0.0])
    ready.upsert(mem("mid"), [0.7, 0.7, 0.0])
    ready.upsert(mem("far"), [0.0, 0.0, 1.0])

    hits = ready.search([1.0, 0.1, 0.0], Filter(), 3)

    assert [h.id for h in hits] == ["near", "mid", "far"]
    assert hits[0].score > hits[1].score > hits[2].score


def test_search_respects_limit(ready):
    for i in range(5):
        ready.upsert(mem(f"m{i}"), [1.0, float(i), 0.0])
    assert len(ready.search([1.0, 0.0, 0.0], Filter(), 2)) == 2


def test_upsert_replaces_existing_vector(ready):
    ready.upsert(mem("a"), [1.0, 0.0, 0.0])
    ready.upsert(mem("a"), [0.0, 1.0, 0.0])

    hits = ready.search([0.0, 1.0, 0.0], Filter(), 5)

    assert [h.id for h in hits] == ["a"]
    assert hits[0].score == pytest.approx(1.0, abs=1e-5)


def test_filters_apply_before_limit(ready):
    # The closest vector is out of scope. A filter applied after top-1 would
    # return nothing; it must return the best in-scope match instead.
    ready.upsert(mem("other", scope="project:other"), [1.0, 0.0, 0.0])
    ready.upsert(mem("mine", scope="project:mem"), [0.5, 0.5, 0.0])
    ready.upsert(mem("shared", scope="global"), [0.0, 1.0, 0.0])
    ready.upsert(mem("rule", kind="procedural", scope="project:other"), [0.9, 0.1, 0.0])

    assert [h.id for h in ready.search([1.0, 0.0, 0.0], Filter(scope="project:mem"), 1)] == ["mine"]
    scoped = ready.search([1.0, 0.0, 0.0], Filter(scope="project:mem"), 5)
    assert {h.id for h in scoped} == {"mine", "shared"}
    assert [h.id for h in ready.search([1.0, 0.0, 0.0], Filter(kind="procedural"), 5)] == ["rule"]


def test_delete(ready):
    ready.upsert(mem("a"), [1.0, 0.0, 0.0])
    ready.delete("a")
    ready.delete("never-existed")
    assert ready.search([1.0, 0.0, 0.0], Filter(), 5) == []


def test_reset_clears_vectors(ready):
    ready.upsert(mem("a"), [1.0, 0.0, 0.0])
    ready.reset("test-model", 3)
    assert ready.search([1.0, 0.0, 0.0], Filter(), 5) == []


def test_exact_scope_excludes_global(ready):
    ready.upsert(mem("mine", scope="project:mem"), [1.0, 0.0, 0.0])
    ready.upsert(mem("shared", scope="global"), [1.0, 0.1, 0.0])

    hits = ready.search([1.0, 0.0, 0.0], Filter(scope="project:mem", include_global=False), 5)

    assert [h.id for h in hits] == ["mine"]


def test_search_is_confined_to_one_user(ready):
    ready.upsert(Memory(id="bobs", content="", kind="semantic", scope="global", agent=None, created_at="", user_id="bob"), [1.0, 0.0, 0.0])
    ready.upsert(Memory(id="alices", content="", kind="semantic", scope="global", agent=None, created_at="", user_id="alice"), [0.0, 1.0, 0.0])

    assert [h.id for h in ready.search([1.0, 0.0, 0.0], Filter(user_id="alice"), 5)] == ["alices"]
