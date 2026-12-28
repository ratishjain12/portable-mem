"""Behaviour every Embedder adapter must have. Remote providers only run when
their credentials are present, so the suite stays offline by default."""

import math
import os

import pytest


def _fastembed():
    from adapters.embedder.fastembed import FastEmbedEmbedder

    return FastEmbedEmbedder()


def _openai():
    if not os.environ.get("OPENAI_API_KEY"):
        pytest.skip("OPENAI_API_KEY not set")
    from adapters.embedder.openai import OpenAIEmbedder

    return OpenAIEmbedder(
        os.environ.get("OPENAI_EMBED_MODEL", "text-embedding-3-small"),
        base_url=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
        api_key=os.environ["OPENAI_API_KEY"],
    )


EMBEDDERS = {"fastembed": _fastembed, "openai": _openai}


@pytest.fixture(scope="module", params=EMBEDDERS)
def embedder(request):
    return EMBEDDERS[request.param]()


def cosine(a, b):
    return sum(x * y for x, y in zip(a, b)) / (math.hypot(*a) * math.hypot(*b))


def test_identity(embedder):
    assert embedder.model and embedder.dim > 0


def test_dimensions_match(embedder):
    docs = embedder.embed_documents(["one", "two", "three"])
    assert len(docs) == 3
    assert all(len(v) == embedder.dim for v in docs)
    assert len(embedder.embed_query("q")) == embedder.dim


def test_batch_preserves_order(embedder):
    texts = ["User prefers pnpm", "User likes coffee"]
    batch = embedder.embed_documents(texts)
    single = [embedder.embed_documents([t])[0] for t in texts]
    for b, s in zip(batch, single):
        assert cosine(b, s) == pytest.approx(1.0, abs=1e-4)


def test_query_is_closer_to_related_document(embedder):
    related, unrelated = embedder.embed_documents(["I always use pnpm", "User likes dark roast coffee"])
    query = embedder.embed_query("favourite JavaScript package manager")
    assert cosine(query, related) > cosine(query, unrelated)
