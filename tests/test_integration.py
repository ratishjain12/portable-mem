"""End to end through config.build_service with the real fastembed model,
once per backend stack (conftest.STACKS)."""

import pytest

from config import build_service
from memory import IndexMismatch, MemoryService
from models import NewMemory


@pytest.fixture
def service(stack_env):
    return build_service(stack_env)


def test_paraphrase_is_found_among_distractors(service):
    target = service.remember(NewMemory("I always use pnpm"))
    for text in [
        "User likes dark roast coffee",
        "User deploys services on AWS Lambda",
        "User lives in Bangalore",
        "Branch names follow FCWC-<card>/<env>",
    ]:
        service.remember(NewMemory(text))

    assert service.recall("favourite JavaScript package manager")[0].id == target.id


def test_restart_reuses_index_and_detects_model_change(service, monkeypatch):
    memory = service.remember(NewMemory("I always use pnpm"))
    assert service.index.info() == (service.embedder.model, service.embedder.dim)

    # A different model on an existing index must be refused, not mixed in.
    monkeypatch.setattr(service.embedder, "model", "fastembed:some-other-model")
    with pytest.raises(IndexMismatch):
        MemoryService(service.store, service.embedder, service.index)

    service.reindex()
    assert service.recall("package manager")[0].id == memory.id
