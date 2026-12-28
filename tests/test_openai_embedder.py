"""The OpenAI-compatible adapter against a fake server, so the HTTP contract
(auth, batching, ordering) is tested without a key or network."""

import json

import httpx

from adapters.embedder import openai as openai_embedder
from adapters.embedder.openai import OpenAIEmbedder


def fake_server(requests: list):
    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests.append((request, body))
        # Return items out of order: the spec orders by "index", not position.
        data = [{"index": i, "embedding": [float(len(text)), float(i)]} for i, text in enumerate(body["input"])]
        return httpx.Response(200, json={"data": list(reversed(data))})

    return httpx.MockTransport(handle)


def test_calls_endpoint_with_auth_and_orders_by_index():
    requests = []
    embedder = OpenAIEmbedder("nomic-embed-text", "http://localhost:11434/v1/", "sk-test", fake_server(requests))

    vectors = embedder.embed_documents(["a", "bbb"])

    assert vectors == [[1.0, 0.0], [3.0, 1.0]]
    assert embedder.dim == 2
    assert embedder.model == "openai:http://localhost:11434/v1/:nomic-embed-text"
    request, body = requests[-1]
    assert str(request.url) == "http://localhost:11434/v1/embeddings"
    assert request.headers["authorization"] == "Bearer sk-test"
    assert body["model"] == "nomic-embed-text"


def test_splits_large_inputs_into_batches(monkeypatch):
    monkeypatch.setattr(openai_embedder, "MAX_BATCH", 2)
    requests = []
    embedder = OpenAIEmbedder("m", "http://x/v1", "k", fake_server(requests))
    requests.clear()

    vectors = embedder.embed_documents(["a", "bb", "ccc", "dddd", "eeeee"])

    assert [len(body["input"]) for _, body in requests] == [2, 2, 1]
    assert [v[0] for v in vectors] == [1.0, 2.0, 3.0, 4.0, 5.0]
