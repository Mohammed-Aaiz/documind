"""Tests for opt-in diagnostic capture; no model or hosted service required."""
import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest

from chat.models import ChatSession
from chat.rag import SourceChunk
from generation import diagnostic_capture as diagnostic
from generation import reranking
from generation import service as generation_service
from generation.providers import ProviderDelta
from generation.service import RetrievedEvidence
from generation.types import GenerationUnavailableError
from orchestration import service
from reliability import routes as reliability_routes
from tests.fixtures.source_answer_evidence import sufficient_sources
from generation.source_answers import assemble_source_answer


@pytest.mark.asyncio
async def test_capture_is_task_scoped_and_reset_even_after_exception():
    async def run(label):
        events = []
        with diagnostic.capture_into(events):
            diagnostic.record("first", label=label)
            await asyncio.sleep(0)
            diagnostic.record("second", label=label)
        return events

    a, b = await asyncio.gather(run("a"), run("b"))
    assert [e["label"] for e in a] == ["a", "a"]
    assert [e["label"] for e in b] == ["b", "b"]
    with pytest.raises(RuntimeError):
        with diagnostic.capture_into(a):
            raise RuntimeError("sentinel")
    diagnostic.record("after")
    assert len(a) == 2


def test_capture_snapshots_mutable_values_and_disabled_sources_do_not_inspect():
    class Explosive:
        def __repr__(self):
            raise AssertionError("disabled diagnostics inspected source")

    assert diagnostic.sources([Explosive()]) is None
    values = {"content": ["original"]}
    events = []
    with diagnostic.capture_into(events):
        diagnostic.record("sample", value=values)
        values["content"].append("later")
    assert events == [{"stage": "sample", "value": {"content": ["original"]}}]


@pytest.mark.asyncio
async def test_reranking_trace_retains_raw_scores_and_actual_order(monkeypatch):
    candidates = [SourceChunk("first", "first text", .9, "doc", "report.pdf", 1),
                  SourceChunk("second", "second text", .2, "doc", "report.pdf", 2)]
    monkeypatch.setattr(reranking, "reranker_status", lambda: {"available": True})

    def score(_question, _pool):
        try:
            return [0.1, 0.8]
        finally:
            reranking._admission.release()

    monkeypatch.setattr(reranking, "_score", score)
    events = []
    with diagnostic.capture_into(events):
        ranked, status = await reranking.rerank_candidates("question", candidates, top_k=2)
    assert status["status"] == "ready"
    assert [x.chunk_id for x in ranked] == ["second", "first"]
    logits = next(e for e in events if e["stage"] == "reranker_logits")
    assert [x["chunk_id"] for x in logits["candidates"]] == ["first", "second"]
    assert logits["logits"] == [0.1, 0.8]
    result = next(e for e in events if e["stage"] == "reranking_result")
    assert [x["chunk_id"] for x in result["ranked"]] == ["second", "first"]


@pytest.mark.asyncio
async def test_unavailable_reranker_records_order_without_fabricated_logits(monkeypatch):
    candidates = [SourceChunk("first", "one", .9, "doc", "report.pdf", 1),
                  SourceChunk("second", "two", .2, "doc", "report.pdf", 2)]
    monkeypatch.setattr(reranking, "reranker_status", lambda: {"available": False})
    events = []
    with diagnostic.capture_into(events):
        ranked, status = await reranking.rerank_candidates("question", candidates, top_k=2)
    assert status["status"] == "missing_assets"
    assert [item.chunk_id for item in ranked] == ["first", "second"]
    assert not any(e["stage"] == "reranker_logits" for e in events)
    assert events[0]["status"]["status"] == "missing_assets"


@pytest.mark.asyncio
@pytest.mark.parametrize("unavailable", [False, True])
@pytest.mark.parametrize("answer_mode", ["original", "simple"])
async def test_conversation_capture_matches_final_without_changing_answer(
    db_session, create_test_user, monkeypatch, unavailable, answer_mode,
):
    user = await create_test_user(email=f"diagnostic-{uuid4()}@example.com")
    sessions = [ChatSession(user_id=user.id, workspace="student") for _ in range(2)]
    db_session.add_all(sessions)
    await db_session.flush()
    settings = SimpleNamespace(conversation_history_limit=12, answer_provider="groq",
                               groq_context_tokens=16384, answer_auto_fallback=False,
                               groq_model="test-model", groq_api_key="secret-never-in-trace")
    monkeypatch.setattr("config.get_settings", lambda: settings)
    evidence = sufficient_sources()
    prompt_calls = []

    async def retrieve(_db, owner, _query, **kwargs):
        assert owner == str(user.id) and kwargs["query_routing"]
        return RetrievedEvidence(evidence, knowledge_graph_status="empty")

    async def stream(messages, **_kwargs):
        prompt_calls.append(messages)
        if unavailable:
            raise GenerationUnavailableError("secret-never-in-trace")
        yield ProviderDelta(text=assemble_source_answer("Explain VAWT with a neat diagram.", evidence, 10).answer, model="test-model", provider="groq")
        yield ProviderDelta(done=True, model="test-model", provider="groq", finish_reason="stop")

    async def ignore_reliability(*_args, **_kwargs):
        pass

    monkeypatch.setattr(generation_service, "retrieve_evidence", retrieve)
    monkeypatch.setattr(service, "stream_answer", stream)
    monkeypatch.setattr(reliability_routes, "store_query_reliability", ignore_reliability)

    async def ask(session):
        response = [item async for item in service.stream_with_memory(
            db_session, user_id=str(user.id), session_id=str(session.id),
            question="Explain VAWT with a neat diagram.", workspace="student", answer_format="10", answer_mode=answer_mode)]
        return response[-1]["data"]

    control = await ask(sessions[0])
    captured = []
    with diagnostic.capture_into(captured):
        traced = await ask(sessions[1])

    assert (traced.answer, traced.model, traced.abstained, traced.verification) == (
        control.answer, control.model, control.abstained, control.verification)
    if answer_mode == "simple":
        context = next(e for e in captured if e["stage"] == "model_context")
        assert context["messages"] == prompt_calls[1]
        assert context["blocks"] and context["sources"]
    else:
        assert prompt_calls == []
        assert not any(e["stage"] == "model_context" for e in captured)
    assert any(e["stage"] == "source_selection" for e in captured)
    request = next(e for e in captured if e["stage"] == "request")
    assert request["history"] == [] and request["marks"] == 10
    final = next(e for e in captured if e["stage"] == "final_decision")
    assert final["answer"] == traced.answer and final["verification"] == traced.verification
    assert "secret-never-in-trace" not in repr(captured)
    if answer_mode == "original":
        assert traced.engine == "source"
        assert traced.simplification_status == "not_requested"
    elif unavailable:
        assert any(e["stage"] == "provider_error" for e in captured)
        draft = next(e for e in captured if e["stage"] == "provider_draft")
        assert draft["status"] == "incomplete" and draft["text"] == ""
        assert traced.simplification_status == "unavailable"
        assert traced.answer == traced.original_answer
    else:
        draft = next(e for e in captured if e["stage"] == "provider_draft")
        assert draft["status"] == "complete" and draft["text"] == assemble_source_answer("Explain VAWT with a neat diagram.", evidence, 10).answer
