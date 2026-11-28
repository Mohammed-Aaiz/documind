"""Selected documents bound ranking and every optional expansion stage."""
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID
import pytest
from chat import rag
from generation.service import retrieve_evidence

DOC = str(UUID(int=10))
OTHER = str(UUID(int=20))

class Database:
    @asynccontextmanager
    async def begin_nested(self):
        yield

@pytest.mark.asyncio
@pytest.mark.parametrize("entry", [rag.retrieve_chunks, rag.retrieve_hybrid_chunks, retrieve_evidence])
async def test_empty_selection_never_embeds_or_queries(entry, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Empty selected corpus must not search")
    monkeypatch.setattr(rag, "embed_query", forbidden)
    assert await entry(SimpleNamespace(execute=forbidden), "owner", "question", document_ids=[]) == []

@pytest.mark.asyncio
async def test_expansion_cannot_widen_selected_document_scope(monkeypatch):
    from generation import reranking, topic_context, spatial_retrieval
    own = rag.SourceChunk("own", "Selected content.", .9, DOC, "selected.pdf", 1)
    other = rag.SourceChunk("other", "PRIVATE content.", .9, OTHER, "other.pdf", 1)
    hybrid = AsyncMock(return_value=[own, other])
    monkeypatch.setattr(rag, "retrieve_hybrid_chunks", hybrid)
    async def rerank(question, values, **kwargs):
        assert values == [own]
        return values, {"status": "ready", "candidates": 1}
    monkeypatch.setattr(reranking, "rerank_candidates", rerank)
    monkeypatch.setattr(topic_context, "expand_topic_context", AsyncMock(return_value=([own, other], {"status": "complete"})))
    monkeypatch.setattr(rag, "table_evidence_enabled", lambda: True)
    monkeypatch.setattr(rag, "retrieve_table_row_evidence", AsyncMock(return_value=[other]))
    monkeypatch.setattr(spatial_retrieval, "enrich_spatial_sources", AsyncMock(return_value=([own, other], "ready")))
    result = await retrieve_evidence(Database(), "owner", "question", document_ids=[DOC])
    assert list(result) == [own]
    assert hybrid.await_args.kwargs["document_ids"] == [DOC]
    assert result.routing["documentIds"] == [DOC]

@pytest.mark.asyncio
async def test_dense_and_lexical_document_predicate_precedes_limit(monkeypatch):
    monkeypatch.setattr(rag, "embed_query", lambda query: [.1] * 384)
    monkeypatch.setattr(rag, "compatible_embedding_labels", lambda: ("model",))
    execute = AsyncMock(return_value=SimpleNamespace(fetchall=lambda: []))
    db = Database()
    db.execute = execute
    await rag.retrieve_hybrid_chunks(db, "owner", "question", document_ids=[DOC])
    sql_calls = [(str(call.args[0]), call.args[1]) for call in execute.await_args_list if len(call.args) == 2]
    assert len(sql_calls) == 2
    for sql, parameters in sql_calls:
        assert sql.index("dc.document_id = ANY") < sql.index("LIMIT")
        assert "d.user_id = :user_id" in sql
        assert parameters["document_ids"] == [DOC]
        assert parameters["user_id"] == "owner"

@pytest.mark.asyncio
@pytest.mark.parametrize("graph_outcome", ["match", "empty", "failure"])
async def test_scoped_graph_route_keeps_quotes_and_rescues_dense(monkeypatch, graph_outcome):
    from generation import reranking, topic_context, spatial_retrieval, query_router
    from graph import service as graph
    owner = str(UUID(int=1))
    dense = rag.SourceChunk("dense", "Selected text.", .9, DOC, "selected.pdf", 1)
    candidate = SimpleNamespace(chunk_id="graph", content="Alpha links Beta.", document_id=DOC,
        document_name="selected.pdf", page=1, heading_path=[], section=None,
        graph_path="Alpha -> Beta", hops=1, predicate="links", evidence_quote="Alpha links Beta.")
    foreign = SimpleNamespace(**{**vars(candidate), "chunk_id": "foreign", "document_id": OTHER})
    status = AsyncMock(return_value="available")
    graph_search = AsyncMock(return_value=[candidate, foreign] if graph_outcome == "match" else [])
    if graph_outcome == "failure":
        graph_search.side_effect = RuntimeError("Unavailable")
    monkeypatch.setattr(graph, "knowledge_graph_status", status)
    monkeypatch.setattr(graph, "retrieve_knowledge_graph_candidates", graph_search)
    monkeypatch.setattr(query_router, "route_query", AsyncMock(return_value=SimpleNamespace(
        path="graph", source="test", reason="multi-hop", latency_ms=0, provider=None, hosted=False)))
    hybrid = AsyncMock(return_value=[dense])
    monkeypatch.setattr(rag, "retrieve_hybrid_chunks", hybrid)
    async def rerank(question, values, **kwargs):
        return values, {"status": "ready"}
    async def expand(db, user_id, values, **kwargs):
        return values, {"status": "ready"}
    async def enrich(db, user_id, question, values):
        return values, "ready"
    monkeypatch.setattr(reranking, "rerank_candidates", rerank)
    monkeypatch.setattr(topic_context, "expand_topic_context", expand)
    monkeypatch.setattr(spatial_retrieval, "enrich_spatial_sources", enrich)
    monkeypatch.setattr(rag, "table_evidence_enabled", lambda: False)
    result = await retrieve_evidence(Database(), owner, "How does Alpha connect?", document_ids=[DOC], query_routing=True)
    assert graph_search.await_args.kwargs["document_ids"] == [DOC]
    assert status.await_args.kwargs["document_ids"] == [DOC]
    assert all(item.document_id == DOC for item in result)
    if graph_outcome == "match":
        assert result[0].knowledge_graph_quote == candidate.evidence_quote
        hybrid.assert_not_awaited()
    else:
        assert list(result) == [dense]
        assert result.routing["denseRescue"] is True
        assert result.knowledge_graph_status == ("unavailable" if graph_outcome == "failure" else "available_no_match")
        assert hybrid.await_args.kwargs["document_ids"] == [DOC]


@pytest.mark.asyncio
@pytest.mark.parametrize("fails", [False, True])
async def test_scoped_visual_route_filters_and_falls_back(monkeypatch, fails):
    from generation import reranking, topic_context, spatial_retrieval
    from graph import service as graph
    from embeddings import visual, visual_index
    owner = str(UUID(int=1))
    dense = rag.SourceChunk("dense", "Selected text.", .9, DOC, "selected.pdf", 1)
    patch = rag.SourceChunk("patch", "Chart label.", .9, DOC, "selected.pdf", 1)
    foreign = rag.SourceChunk("foreign", "PRIVATE chart.", .9, OTHER, "other.pdf", 1)
    monkeypatch.setattr(graph, "knowledge_graph_status", AsyncMock(return_value="empty"))
    monkeypatch.setattr(rag, "retrieve_hybrid_chunks", AsyncMock(return_value=[dense]))
    async def rerank(question, values, **kwargs):
        return values, {"status": "ready"}
    async def expand(db, user_id, values, **kwargs):
        return values, {"status": "ready"}
    async def enrich(db, user_id, question, values):
        return values, "ready"
    monkeypatch.setattr(reranking, "rerank_candidates", rerank)
    monkeypatch.setattr(topic_context, "expand_topic_context", expand)
    monkeypatch.setattr(spatial_retrieval, "enrich_spatial_sources", enrich)
    monkeypatch.setattr(spatial_retrieval, "is_spatial_query", lambda _: True)
    monkeypatch.setattr(rag, "table_evidence_enabled", lambda: False)
    monkeypatch.setattr(visual, "visual_model_status", lambda _: {"available": True, "status": "ready"})
    search = AsyncMock(return_value=[patch, foreign])
    if fails:
        search.side_effect = RuntimeError("Encoder unavailable")
    monkeypatch.setattr(visual_index, "retrieve_visual_patches", search)
    result = await retrieve_evidence(Database(), owner, "Read this chart", document_ids=[DOC], query_routing=True)
    assert search.await_args.args[2] == UUID(owner)
    assert search.await_args.kwargs["document_ids"] == [UUID(DOC)]
    assert list(result) == ([dense] if fails else [dense, patch])
    assert result.routing["visualIndex"] == ("unavailable" if fails else "retrieved")

@pytest.mark.asyncio
async def test_empty_scope_with_routing_does_not_call_optional_routes(monkeypatch):
    from graph import service as graph
    from embeddings import visual_index
    def forbidden(*args, **kwargs):
        pytest.fail("An empty corpus must not query any retrieval route")
    monkeypatch.setattr(graph, "knowledge_graph_status", forbidden)
    monkeypatch.setattr(graph, "retrieve_knowledge_graph_candidates", forbidden)
    monkeypatch.setattr(visual_index, "retrieve_visual_patches", forbidden)
    monkeypatch.setattr(rag, "retrieve_hybrid_chunks", forbidden)
    result = await retrieve_evidence(Database(), str(UUID(int=1)), "Read the chart", document_ids=[], query_routing=True)
    assert list(result) == []
