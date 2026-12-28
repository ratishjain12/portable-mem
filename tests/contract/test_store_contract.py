"""Behaviour every MemoryStore adapter must have. Runs once per adapter in
conftest.STORES."""

import pytest

from models import Filter, NewActivity, NewMemory


def test_add_returns_memory_with_string_id(store):
    memory = store.add(NewMemory("User prefers pnpm", kind="semantic", scope="global", agent="claude-code"))

    assert isinstance(memory.id, str) and memory.id
    assert (memory.content, memory.kind, memory.scope, memory.agent) == (
        "User prefers pnpm", "semantic", "global", "claude-code",
    )
    assert memory.created_at


def test_get_returns_existing_and_skips_unknown(store):
    a = store.add(NewMemory("a"))
    b = store.add(NewMemory("b"))

    assert {m.id for m in store.get([a.id, b.id, "missing"])} == {a.id, b.id}
    assert store.get([]) == []


def test_delete(store):
    memory = store.add(NewMemory("User lives in Pune"))

    assert store.delete(memory.id)
    assert store.get([memory.id]) == []
    assert store.keyword_search("Pune", Filter(), 5) == []
    assert not store.delete(memory.id)


def test_list_newest_first_with_filters(store):
    store.add(NewMemory("one", scope="project:a"))
    store.add(NewMemory("two", scope="global", kind="procedural"))
    store.add(NewMemory("three", scope="project:b"))

    assert [m.content for m in store.list(Filter(), 10)] == ["three", "two", "one"]
    assert [m.content for m in store.list(Filter(scope="project:a"), 10)] == ["two", "one"]
    assert [m.content for m in store.list(Filter(kind="procedural"), 10)] == ["two"]
    assert len(store.list(Filter(), 2)) == 2


def test_iter_all_yields_every_memory_in_batches(store):
    ids = {store.add(NewMemory(f"memory {i}")).id for i in range(7)}

    batches = list(store.iter_all(batch_size=3))

    assert [len(b) for b in batches] == [3, 3, 1]
    assert {m.id for b in batches for m in b} == ids


def test_keyword_search_ranks_better_match_first(store):
    best = store.add(NewMemory("User prefers pnpm for Node projects"))
    other = store.add(NewMemory("User deploys Node services on AWS Lambda"))
    store.add(NewMemory("User likes dark roast coffee"))

    hits = store.keyword_search("which package manager for node projects, pnpm or npm?", Filter(), 5)

    assert [h.id for h in hits] == [best.id, other.id]
    assert hits[0].score > hits[1].score


def test_keyword_search_matches_word_forms(store):
    store.add(NewMemory("User prefers short responses"))
    assert store.keyword_search("preference about response length", Filter(), 5)


@pytest.mark.parametrize("query", ['FCWC-123 "qa" AND NEAR(', "a:b OR -c*"])
def test_keyword_search_treats_operators_as_text(store, query):
    store.add(NewMemory("Branch naming is FCWC-123/qa"))
    store.keyword_search(query, Filter(), 5)


def test_keyword_search_with_no_words_returns_nothing(store):
    store.add(NewMemory("anything"))
    assert store.keyword_search("!!!", Filter(), 5) == []


def test_keyword_search_project_scope_includes_global(store):
    g = store.add(NewMemory("User prefers pnpm", scope="global"))
    p = store.add(NewMemory("This project uses pnpm workspaces", scope="project:mem"))
    store.add(NewMemory("Other project pins pnpm 8", scope="project:other"))

    hits = store.keyword_search("pnpm", Filter(scope="project:mem"), 5)

    assert {h.id for h in hits} == {g.id, p.id}


def test_keyword_search_kind_filter(store):
    rule = store.add(NewMemory("Always run lint before committing", kind="procedural"))
    store.add(NewMemory("Lint failed on 24 Dec due to unused import", kind="episodic"))

    assert [h.id for h in store.keyword_search("lint", Filter(kind="procedural"), 5)] == [rule.id]


def test_exact_scope_and_agent_filters(store):
    store.add(NewMemory("pnpm everywhere", scope="global", agent="cursor"))
    mine = store.add(NewMemory("pnpm workspaces here", scope="project:mem", agent="claude-code"))

    exact = Filter(scope="project:mem", include_global=False)
    assert [m.id for m in store.list(exact, 10)] == [mine.id]
    assert [h.id for h in store.keyword_search("pnpm", exact, 5)] == [mine.id]
    assert [m.id for m in store.list(Filter(agent="claude-code"), 10)] == [mine.id]
    assert [h.id for h in store.keyword_search("pnpm", Filter(agent="claude-code"), 5)] == [mine.id]


def test_page_walks_all_memories_newest_first(store):
    for i in range(5):
        store.add(NewMemory(f"m{i}"))

    first, cursor = store.page(Filter(), 2)
    second, cursor2 = store.page(Filter(), 2, cursor)
    third, cursor3 = store.page(Filter(), 2, cursor2)

    assert [[m.content for m in p] for p in (first, second, third)] == [["m4", "m3"], ["m2", "m1"], ["m0"]]
    assert cursor3 is None


def test_page_cursor_survives_deleting_its_memory(store):
    for i in range(4):
        store.add(NewMemory(f"m{i}"))
    first, cursor = store.page(Filter(), 2)

    store.delete(first[-1].id)

    assert [m.content for m in store.page(Filter(), 2, cursor)[0]] == ["m1", "m0"]


def test_page_exact_fit_has_no_next_cursor(store):
    store.add(NewMemory("a"))
    store.add(NewMemory("b"))
    assert store.page(Filter(), 2)[1] is None


def test_summary_groups_by_scope_kind_agent(store):
    store.add(NewMemory("a", scope="project:mem", kind="semantic", agent="cursor"))
    store.add(NewMemory("b", scope="project:mem", kind="semantic", agent="cursor"))
    store.add(NewMemory("c", scope="global", kind="procedural"))

    groups = {(g.scope, g.kind, g.agent): g for g in store.summary()}

    assert {k: g.count for k, g in groups.items()} == {
        ("project:mem", "semantic", "cursor"): 2,
        ("global", "procedural", None): 1,
    }
    g = groups[("project:mem", "semantic", "cursor")]
    assert g.first_at <= g.last_at


def test_activity_log_newest_first_with_paging_and_agent_filter(store):
    store.log_activity(NewActivity("cursor", "recall", scope="project:mem", detail="pnpm?", results=2))
    store.log_activity(NewActivity("claude-code", "remember", detail="abc", results=1))
    store.log_activity(NewActivity("cursor", "forget", detail="abc", results=0))

    entries = store.activity(None, 10)
    assert [(a.agent, a.tool) for a in entries] == [("cursor", "forget"), ("claude-code", "remember"), ("cursor", "recall")]
    assert (entries[2].scope, entries[2].detail, entries[2].results) == ("project:mem", "pnpm?", 2)
    assert entries[0].at

    assert [a.tool for a in store.activity("cursor", 10)] == ["forget", "recall"]
    assert [a.tool for a in store.activity(None, 10, before=entries[0].id)] == ["remember", "recall"]


def test_activity_summary(store):
    store.log_activity(NewActivity("cursor", "recall"))
    store.log_activity(NewActivity("cursor", "recall"))
    store.log_activity(NewActivity("cursor", "remember"))

    assert {(g.agent, g.tool): g.count for g in store.activity_summary()} == {
        ("cursor", "recall"): 2, ("cursor", "remember"): 1,
    }


def test_users_cannot_see_or_touch_each_others_memories(store):
    mine = store.add(NewMemory("Alice prefers pnpm", user_id="alice"))
    theirs = store.add(NewMemory("Bob prefers pnpm", user_id="bob"))
    store.log_activity(NewActivity("cursor", "recall", user_id="bob"))

    alice = Filter(user_id="alice")
    assert [m.id for m in store.list(alice, 10)] == [mine.id]
    assert [h.id for h in store.keyword_search("pnpm", alice, 10)] == [mine.id]
    assert store.get([theirs.id], "alice") == []
    assert not store.delete(theirs.id, "alice")
    assert store.get([theirs.id], "bob")
    assert {g.count for g in store.summary("alice")} == {1}
    assert store.activity(None, 10, user_id="alice") == []
    assert store.activity_summary("alice") == []
