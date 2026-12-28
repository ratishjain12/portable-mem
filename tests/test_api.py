import pytest
from fastapi.testclient import TestClient

from adapters.store.sqlite import SqliteStore
from adapters.vector.sqlite_vec import SqliteVecIndex
from api import create_app
from memory import MemoryService
from models import NewActivity, NewMemory


@pytest.fixture
def service(fake_embedder):
    return MemoryService(SqliteStore(":memory:"), fake_embedder, SqliteVecIndex(":memory:"))


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


@pytest.fixture
def seeded(service):
    s = service
    s.remember(NewMemory("User prefers pnpm over npm", kind="semantic", scope="global", agent="claude-code"))
    s.remember(NewMemory("This repo uses Postgres 17", kind="semantic", scope="project:mem", agent="claude-code"))
    s.remember(NewMemory("Migration v3 shipped on 24 Dec", kind="episodic", scope="project:mem", agent="cursor"))
    s.remember(NewMemory("Always run tests before committing", kind="procedural", scope="project:mem", agent="cursor"))
    s.record(NewActivity("cursor", "recall", scope="project:mem", detail="package manager", results=1))
    s.record(NewActivity("grok", "recall", detail="anything", results=0))
    return s


def test_overview(client, seeded):
    body = client.get("/api/overview").json()

    assert body["total"] == 4
    assert body["kinds"] == {"episodic": 1, "semantic": 2, "procedural": 1}
    assert (body["projects"], body["integrations"]) == (2, 3)
    assert [a["agent"] for a in body["recent_activity"]] == ["grok", "cursor"]


def test_projects(client, seeded):
    projects = {p["scope"]: p for p in client.get("/api/projects").json()}

    assert set(projects) == {"global", "project:mem"}
    mem = projects["project:mem"]
    assert mem["total"] == 3
    assert mem["kinds"] == {"episodic": 1, "semantic": 1, "procedural": 1}
    assert mem["agents"] == ["claude-code", "cursor"]


def test_integrations_merge_writes_and_activity(client, seeded):
    agents = {a["agent"]: a for a in client.get("/api/integrations").json()}

    assert agents["cursor"]["memories"] == 2
    assert agents["cursor"]["tools"] == {"recall": 1}
    assert agents["cursor"]["scopes"] == ["project:mem"]
    # Only ever recalled: still an integration, with nothing written.
    assert (agents["grok"]["memories"], agents["grok"]["tools"]) == (0, {"recall": 1})


def test_memories_scope_is_exact(client, seeded):
    items = client.get("/api/memories", params={"scope": "project:mem"}).json()["items"]
    assert {m["scope"] for m in items} == {"project:mem"}
    assert len(items) == 3


def test_memories_filters(client, seeded):
    assert [m["content"] for m in client.get("/api/memories", params={"kind": "procedural"}).json()["items"]] == [
        "Always run tests before committing"
    ]
    assert {m["agent"] for m in client.get("/api/memories", params={"agent": "cursor"}).json()["items"]} == {"cursor"}
    assert client.get("/api/memories", params={"kind": "nope"}).status_code == 422


def test_memories_search_is_ranked_and_filtered(client, seeded):
    body = client.get("/api/memories", params={"q": "which package manager?"}).json()
    assert body["items"][0]["content"] == "User prefers pnpm over npm"
    assert body["items"][0]["score"] > 0
    assert body["next_cursor"] is None

    cursor_only = client.get("/api/memories", params={"q": "package manager", "agent": "cursor"}).json()["items"]
    assert all(m["agent"] == "cursor" for m in cursor_only)


def test_memories_paging(client, service):
    for i in range(5):
        service.remember(NewMemory(f"memory {i}"))

    first = client.get("/api/memories", params={"limit": 3}).json()
    second = client.get("/api/memories", params={"limit": 3, "cursor": first["next_cursor"]}).json()

    assert [m["content"] for m in first["items"] + second["items"]] == [f"memory {i}" for i in range(4, -1, -1)]
    assert second["next_cursor"] is None
    assert client.get("/api/memories", params={"cursor": "garbage"}).status_code == 400


def test_get_and_delete_memory(client, service):
    memory = service.remember(NewMemory("User lives in Pune"))

    assert client.get(f"/api/memories/{memory.id}").json()["content"] == "User lives in Pune"
    assert client.delete(f"/api/memories/{memory.id}").status_code == 204
    assert client.get(f"/api/memories/{memory.id}").status_code == 404
    assert client.delete(f"/api/memories/{memory.id}").status_code == 404
    assert service.recall("Pune") == []

    [entry] = client.get("/api/activity").json()["items"]
    assert (entry["agent"], entry["tool"], entry["detail"]) == ("dashboard", "forget", memory.id)


def test_activity_paging_and_filter(client, service):
    for i in range(3):
        service.record(NewActivity("cursor", "recall", detail=f"q{i}"))
    service.record(NewActivity("grok", "recall"))

    first = client.get("/api/activity", params={"agent": "cursor", "limit": 2}).json()
    second = client.get("/api/activity", params={"agent": "cursor", "limit": 2, "before": first["next_cursor"]}).json()

    assert [a["detail"] for a in first["items"] + second["items"]] == ["q2", "q1", "q0"]
    assert second["next_cursor"] is None


def test_unknown_host_rejected_when_bound_locally(service):
    client = TestClient(create_app(service, allowed_hosts={"127.0.0.1", "localhost"}))
    assert client.get("/api/projects", headers={"host": "evil.example"}).status_code == 400
    assert client.get("/api/projects", headers={"host": "localhost:8765"}).status_code == 200
