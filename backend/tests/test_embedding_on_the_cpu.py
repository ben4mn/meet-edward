"""The memory-search model runs on the CPU."""

import sys
from types import SimpleNamespace

import pytest


@pytest.mark.unit
def test_the_model_is_never_left_to_pick_the_gpu(monkeypatch):
    from services import memory_service

    asked = []
    monkeypatch.setattr(memory_service, "_embedding_model", None)
    monkeypatch.setitem(sys.modules, "sentence_transformers",
                        SimpleNamespace(SentenceTransformer=lambda name, **kw: asked.append((name, kw)) or object()))
    assert memory_service.get_embedding_model() is memory_service.get_embedding_model()
    assert asked == [("all-MiniLM-L6-v2", {"device": "cpu"})]
