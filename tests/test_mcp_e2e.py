"""The real server, spawned over stdio and driven through the MCP protocol,
once per backend stack. This is what an agent like Claude Code actually sees."""

import asyncio

from client import call, connect


def run(coro):
    return asyncio.run(coro)


def test_tools_are_advertised_with_schemas(tmp_path):
    async def scenario():
        async with connect({"PORTABLE_MEM_STORE_URL": str(tmp_path / "m.db"), "PORTABLE_MEM_VECTOR": "none"}) as s:
            return {t.name: t for t in (await s.list_tools()).tools}

    tools = run(scenario())

    assert set(tools) == {"remember", "recall", "list_memories", "forget"}
    assert tools["remember"].input_schema["required"] == ["content"]
    assert "scope" in tools["recall"].input_schema["properties"]


def test_full_memory_lifecycle_over_mcp(stack_env):
    async def scenario():
        async with connect({**stack_env, "PORTABLE_MEM_AGENT": "e2e-agent"}) as s:
            saved = await call(s, "remember", content="I always use pnpm", scope="project:mem")
            await call(s, "remember", content="User likes dark roast coffee")
            await call(s, "remember", content="Other project uses yarn", scope="project:other")

            found = await call(s, "recall", query="favourite JavaScript package manager", scope="project:mem")
            listed = await call(s, "list_memories")
            deleted = await call(s, "forget", memory_id=saved["id"])
            after = await call(s, "recall", query="pnpm", scope="project:mem")
            return saved, found, listed, deleted, after

    saved, found, listed, deleted, after = run(scenario())

    assert found[0]["id"] == saved["id"]
    assert found[0]["agent"] == "e2e-agent"  # provenance comes from the client's env
    assert all(m["scope"] in ("project:mem", "global") for m in found)
    assert len(listed) == 3
    assert deleted == {"deleted": True}
    assert saved["id"] not in [m["id"] for m in after]


def test_memory_is_shared_across_agents(tmp_path):
    """The point of a portable layer: one agent writes, a different one reads."""
    env = {"PORTABLE_MEM_STORE_URL": str(tmp_path / "m.db")}

    async def scenario():
        async with connect({**env, "PORTABLE_MEM_AGENT": "claude-code"}) as s:
            await call(s, "remember", content="Deploys go through GitHub Actions to AWS Lambda")
        async with connect({**env, "PORTABLE_MEM_AGENT": "cursor"}) as s:
            return await call(s, "recall", query="how do we deploy?")

    [memory, *_] = run(scenario())

    assert memory["content"] == "Deploys go through GitHub Actions to AWS Lambda"
    assert memory["agent"] == "claude-code"

    # The dashboard's integrations view sees both agents: one wrote, one read.
    from adapters.store.sqlite import SqliteStore

    log = SqliteStore(tmp_path / "m.db").activity(None, 10)
    assert [(a.agent, a.tool) for a in log] == [("cursor", "recall"), ("claude-code", "remember")]
    assert log[0].detail == "how do we deploy?"


def test_tool_errors_reach_the_client(tmp_path):
    async def scenario():
        async with connect({"PORTABLE_MEM_STORE_URL": str(tmp_path / "m.db"), "PORTABLE_MEM_VECTOR": "none"}) as s:
            return await s.call_tool("remember", {"content": "x", "kind": "vibes"})

    result = run(scenario())

    assert result.is_error
    assert "kind must be one of" in result.content[0].text
