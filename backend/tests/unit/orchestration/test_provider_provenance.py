"""The saved chat must identify the provider that actually supplied its draft."""
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select

from chat.models import ChatMessage, ChatSession
from chat.rag import SourceChunk
from generation import service as generation_service
from generation.providers import ProviderDelta
from generation.service import RetrievedEvidence
from orchestration import service
from reliability import routes as reliability_routes
from tests.fixtures.source_answer_evidence import sufficient_sources


@pytest.mark.asyncio
@pytest.mark.parametrize("visual_evidence", [False, True])
async def test_groq_provider_and_evidence_provenance_are_reported_and_persisted(
    db_session, create_test_user, monkeypatch, visual_evidence,
):
    user = await create_test_user(email=f"provider-{uuid4()}@example.com")
    session = ChatSession(user_id=user.id, workspace="student")
    db_session.add(session)
    await db_session.flush()
    settings = SimpleNamespace(
        conversation_history_limit=12, answer_provider="groq", groq_context_tokens=8192,
        answer_auto_fallback=False,
        groq_model="hosted-model", groq_api_key="server-only-key",
    )
    monkeypatch.setattr("config.get_settings", lambda: settings)
    text = "The Kestrel platform performs autonomous survey missions in uneven terrain."

    sources = sufficient_sources("Kestrel platform", text)
    if visual_evidence:
        for source in sources:
            source.evidence_kind = "visual_patch"
            source.spatial_regions = [{"id": "crop1", "bbox": [.1, .2, .7, .8], "visual_embedding": True}]
    simplified_text = "The Kestrel platform carries out autonomous survey missions in uneven terrain."

    async def retrieve(_db, owner, _query, **kwargs):
        assert owner == str(user.id)
        assert kwargs["query_routing"] is True
        return RetrievedEvidence(
            sources,
            knowledge_graph_status="empty",
        )

    async def groq_stream(messages, **kwargs):
        assert kwargs["json_mode"] is True
        units = json.loads(messages[-1]["content"])["passages"]
        unit, = [unit for unit in units if unit["editable"] and unit["text"] == text]
        draft = json.dumps({str(unit["id"]): simplified_text})
        yield ProviderDelta(text=draft, model="hosted-model", provider="groq", fallback_used=False)
        yield ProviderDelta(done=True, model="hosted-model", provider="groq", fallback_used=False, finish_reason="stop")

    async def store_reliability(*_args, **_kwargs):
        return None

    monkeypatch.setattr(generation_service, "retrieve_evidence", retrieve)
    monkeypatch.setattr(service, "stream_answer", groq_stream)
    monkeypatch.setattr(reliability_routes, "store_query_reliability", store_reliability)
    events = [event async for event in service.stream_with_memory(
        db_session, user_id=str(user.id), session_id=str(session.id), question="What is the Kestrel platform?", answer_mode="simple",
    )]
    assert events[0]["data"]["provider"] == "groq"
    final = events[-1]["data"]
    assert final.engine == "groq"
    assert final.model == "hosted-model"
    assert final.hosted is True
    assert final.abstained is False
    assert simplified_text in final.answer
    assert not any("replacement draft" in warning for warning in final.warnings)
    deltas = [event["data"] for event in events if event["event"] == "delta"]
    assert deltas == [{"text": final.answer, "provisional": False}]

    saved = (await db_session.execute(select(ChatMessage).where(
        ChatMessage.session_id == session.id, ChatMessage.sender == "oracle",
    ))).scalar_one()
    assert saved.evidence_metadata["engine"] == "groq"
    assert saved.evidence_metadata["model"] == "hosted-model"
    assert saved.evidence_metadata["fallbackUsed"] is False
    assert saved.evidence_metadata["spatialContext"]["learnedVisualEmbeddings"] is visual_evidence
    assert "server-only-key" not in str(saved.evidence_metadata)
