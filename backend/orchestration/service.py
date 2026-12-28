"""Workspace-authorized SQL conversations, shared by text and voice.

Only completed turns are persisted. Provider streaming never loads the legacy
QA model. Historical graph evaluation code is kept separate from this path.
"""
from __future__ import annotations

import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

from sqlalchemy import delete, select
from sqlalchemy.exc import DBAPIError

from chat.models import ChatMessage, ChatSession
from generation.provider_prompt import (
    asks_for_diagram, extract_student_evidence_gaps, prepare_prompt, select_evidence,
    student_question_plan, validate_intent,
)
from generation.planning import _with_citation, filter_text_diagrams
from generation.providers import provider_status, stream_answer
from generation.topic_context import select_topic_heading_path
from generation.types import AnswerFormat, EvidenceBlock, GenerationUnavailableError
from generation.verification import content_tokens, split_sentences
from orchestration.followup import resolve_followup
from session.store import ConversationMessage

PIPELINE_VERSION = "source-preserving-depth-v1"
_CITATION = re.compile(r"\[(\d+)\]")


def _build_extractive_fallback(question: str, blocks: list[EvidenceBlock], marks: int) -> str:
    """Build a cited answer from exact retrieved sentences when synthesis fails.

    The provider may omit references or add unsupported details. In that
    case, quote only complete sentences that occur verbatim (whitespace
    normalized) in retrieved evidence, including a bounded same-source
    continuation when concrete terms connect it to a question match. Persisted
    source headings also anchor steps split into separate topic passages.
    This fallback is intentionally extractive; it does not turn lexical overlap
    into a factual paraphrase.
    """
    terms = set(content_tokens(question))
    if not terms:
        return ""
    command_words = {"explain", "describe", "define", "discuss", "compare", "evaluate",
                     "what", "which", "how", "why", "with", "illustrate", "list"}
    _, parts = student_question_plan(question)
    part_terms = [set(content_tokens(part)) - command_words for part in parts]
    capitalized_terms = {
        token.casefold() for token in re.findall(r"\b[A-Z][a-z0-9]+\b", question)
        if token.casefold() in terms and token.casefold() not in command_words
    }
    focus_terms = set().union(*part_terms) if part_terms else capitalized_terms or terms
    limit = {5: 6, 10: 10, 15: 14}.get(marks, 10)
    candidates: list[tuple[int, int, int, str]] = []
    metadata = re.compile(r"\b(?:report id|revision|document pages)\b", re.IGNORECASE)
    window_anchors = {}
    for block in blocks:
        if block.topic_context_kind == "section_window" and block.topic_context_id:
            heading = select_topic_heading_path(question, block.heading_path or ((block.section,) if block.section else ()))
            key = (block.document_id, block.topic_context_id)
            overlap = len(focus_terms & set(content_tokens(" ".join(heading))))
            window_anchors[key] = max(window_anchors.get(key, 0), overlap)
    for block_rank, block in enumerate(blocks):
        source = re.sub(r"\s+", " ", block.content).strip()
        raw_sentences = split_sentences(block.content)
        # Expanded working steps keep their own citations and may not repeat
        # the topic name in the body. Their persisted matching heading anchors
        # relevance without inventing a relationship between independent blocks.
        heading = select_topic_heading_path(
            question, block.heading_path or ((block.section,) if block.section else ()),
        )
        heading_overlap = len(focus_terms & set(content_tokens(" ".join(heading))))
        if block.topic_context_kind == "section_window":
            heading_overlap = max(heading_overlap, window_anchors.get((block.document_id, block.topic_context_id), 0))
        anchors: set[int] = set()
        for sentence_rank, raw_sentence in enumerate(raw_sentences):
            sentence = re.sub(r"\s+", " ", raw_sentence).strip()
            if len(sentence) < 45 or not re.search(r"[.!?]$", sentence) or metadata.search(sentence):
                continue
            overlap = max(heading_overlap, len(focus_terms & set(content_tokens(sentence))))
            if not overlap:
                continue
            if sentence not in source:
                continue
            anchors.add(sentence_rank)
            candidates.append((-overlap, block_rank, sentence_rank,
                               f"- {_with_citation(sentence, block.index)}"))
        # A process can continue after the last question-term match: "wind
        # turns a rotor. The rotor drives a shaft. The shaft drives a generator."
        # ponytail: concrete shared terms are a relevance heuristic, not an
        # entailment model. Keep at most two adjacent continuation sentences
        # from this source; never invent a link or bridge separate documents.
        generic = {"system", "process", "component", "operation", "energy", "unit", "document", "report"}
        def link_terms(value: str) -> set[str]:
            return {token.strip(".,;:!?/") for token in content_tokens(value)
                    if len(token.strip(".,;:!?/")) >= 4} - generic

        for anchor_rank in sorted(anchors):
            priority = -len(focus_terms & set(content_tokens(raw_sentences[anchor_rank])))
            for sentence_rank in range(anchor_rank + 1, min(anchor_rank + 3, len(raw_sentences))):
                if sentence_rank in anchors:
                    break
                sentence = re.sub(r"\s+", " ", raw_sentences[sentence_rank]).strip()
                if (len(sentence) < 45 or not re.search(r"[.!?]$", sentence) or metadata.search(sentence)
                        or sentence not in source or not (link_terms(sentence) & link_terms(raw_sentences[sentence_rank - 1]))):
                    break
                candidates.append((priority, block_rank, sentence_rank, f"- {_with_citation(sentence, block.index)}"))
    candidates.sort(key=lambda item: item[:3])
    # Give each explicitly requested part a relevant excerpt before allocating
    # the remaining capacity; many hits for part (a) must not crowd out part (b).
    promoted = []
    for terms_for_part in part_terms:
        if not candidates or not terms_for_part:
            continue
        best = max(range(len(candidates)), key=lambda i: len(terms_for_part & set(content_tokens(candidates[i][3]))))
        if terms_for_part & set(content_tokens(candidates[best][3])):
            promoted.append(candidates.pop(best))
    candidates = promoted + candidates
    selected: list[str] = []
    selected_order: list[tuple[int, int]] = []
    seen: dict[str, int] = {}
    for _, block_rank, sentence_rank, excerpt in candidates:
        # Citations differ between sources even when the quoted sentence is
        # identical. Deduplicate the text, while keeping each source reference.
        sentence_text = _CITATION.sub("", excerpt)
        fingerprint = re.sub(r"\s+", " ", sentence_text).strip()
        if fingerprint in seen:
            index = seen[fingerprint]
            citation = _CITATION.search(excerpt)
            if citation:
                existing = {f"[{number}]" for number in _CITATION.findall(selected[index])}
                if citation.group() not in existing:
                    selected[index] = _with_citation(selected[index], int(citation.group(1)))
            continue
        if len(selected) >= limit:
            continue
        seen[fingerprint] = len(selected)
        selected.append(excerpt)
        selected_order.append((block_rank, sentence_rank))
    return "\n".join(item for _, item in sorted(zip(selected_order, selected)))


class ConversationSessionNotFound(LookupError):
    """The caller cannot access this session in the requested workspace."""


class SessionBusyError(RuntimeError):
    """A turn is already running in this session."""


@dataclass(frozen=True)
class StoredConversationMessage(ConversationMessage):
    metadata: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {**super().as_dict(), "metadata": self.metadata}


@dataclass(frozen=True)
class ConversationAnswer:
    session_id: str
    question: str
    retrieval_query: str
    followup_resolved: bool
    answer: str
    engine: str
    model: str
    marks: int
    verification: dict
    warnings: list[str] = field(default_factory=list)
    sources: list[Any] = field(default_factory=list)
    history: list[dict] = field(default_factory=list)
    rerank: dict = field(default_factory=dict)
    insufficient_context: bool = False
    abstained: bool = False
    latency_ms: int = 0
    memory_backend: str = "postgresql"
    memory_error: str | None = None
    pipeline_version: str = PIPELINE_VERSION
    workspace: str = "student"
    task: str = "answer"
    first_token_ms: int | None = None
    hosted: bool = False
    timings: dict = field(default_factory=dict)
    answer_mode: str = "original"
    original_answer: str = ""
    simplification_status: str = "not_requested"
    evidence_selection: dict = field(default_factory=dict)


async def require_session(db: Any, user_id: str, session_id: str, workspace: str = "student", *, lock: bool = False) -> ChatSession:
    validate_intent(workspace, "answer")
    try:
        user_uuid, session_uuid = uuid.UUID(str(user_id)), uuid.UUID(str(session_id))
    except ValueError as exc:
        raise ConversationSessionNotFound("Session not found") from exc
    query = select(ChatSession).where(ChatSession.id == session_uuid,
        ChatSession.user_id == user_uuid, ChatSession.workspace == workspace)
    if lock:
        query = query.with_for_update(nowait=True)
    try:
        session = (await db.execute(query)).scalar_one_or_none()
    except DBAPIError as exc:
        origin = getattr(exc, "orig", None)
        if getattr(origin, "sqlstate", None) == "55P03" or getattr(origin, "pgcode", None) == "55P03":
            raise SessionBusyError("This chat already has a response in progress.") from exc
        raise
    if session is None:
        raise ConversationSessionNotFound("Session not found")
    return session


async def _read_history(db: Any, session_id: str, limit: int) -> list[StoredConversationMessage]:
    result = await db.execute(select(ChatMessage).where(ChatMessage.session_id == uuid.UUID(str(session_id)))
        .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc()).limit(max(1, min(limit, 100))))
    rows = list(reversed(result.scalars().all()))
    return [StoredConversationMessage(role="assistant" if row.sender == "oracle" else "user",
        content=row.content, created_at=row.created_at.isoformat() if row.created_at else "",
        metadata=getattr(row, "evidence_metadata", None) or {}) for row in rows]


async def conversation_history(user_id: str, session_id: str, *, db: Any,
                               workspace: str = "student", limit: int | None = None) -> list[StoredConversationMessage]:
    await require_session(db, user_id, session_id, workspace)
    return await _read_history(db, session_id, limit or 100)


async def clear_conversation(user_id: str, session_id: str, *, db: Any, workspace: str = "student") -> None:
    await require_session(db, user_id, session_id, workspace, lock=True)
    await db.execute(delete(ChatMessage).where(ChatMessage.session_id == uuid.UUID(str(session_id))))
    await db.flush()


def source_payload(chunk: Any) -> dict:
    return {"chunkId": chunk.chunk_id, "content": chunk.content, "score": float(chunk.score or 0),
            "documentId": chunk.document_id, "documentName": chunk.document_name, "page": chunk.page,
            "headingPath": list(chunk.heading_path) if getattr(chunk, "heading_path", None) else None,
            "section": getattr(chunk, "section", None), "elementType": getattr(chunk, "element_type", None),
            "tokenCount": getattr(chunk, "token_count", None), "chunkerVersion": getattr(chunk, "chunker_version", None),
            "retrievalPath": getattr(chunk, "retrieval_path", None), "fusionScore": getattr(chunk, "fusion_score", None),
            "structuralHops": getattr(chunk, "structural_hops", None), "evidenceKind": getattr(chunk, "evidence_kind", None),
            "tableElementId": getattr(chunk, "table_element_id", None), "rowIndex": getattr(chunk, "row_index", None),
            "headerRepeated": getattr(chunk, "header_repeated", None),
            "knowledgeGraphPath": getattr(chunk, "knowledge_graph_path", None),
            "knowledgeGraphHops": getattr(chunk, "knowledge_graph_hops", None),
            "knowledgeGraphPredicate": getattr(chunk, "knowledge_graph_predicate", None),
            "knowledgeGraphQuote": getattr(chunk, "knowledge_graph_quote", None),
            "spatialRegions": getattr(chunk, "spatial_regions", None)}


async def stream_with_memory(db: Any, *, user_id: str, session_id: str, question: str,
                             top_k: int = 5, answer_format: AnswerFormat | str | int | None = None,
                             workspace: str = "student", task: str = "answer",
                             answer_mode: str = "original", document_ids: list[str] | None = None) -> AsyncIterator[dict]:
    """Events: meta, provisional delta, final (ConversationAnswer). Errors propagate."""
    from config import get_settings
    from generation.service import retrieve_evidence, verified_supported_claims
    from generation.diagnostic_capture import enabled, record, sources as diagnostic_sources
    from generation.visual_quantities import (
        assemble_text_quantity, has_text_quantity, is_image_evidence, is_tabular_quantity_evidence, quantity_request,
        resolve_visual_quantity, unavailable_visual_quantity,
    )
    from graph.service import requested_knowledge_graph_path

    if answer_mode not in ("original", "simple"):
        raise ValueError("answerMode must be original or simple.")
    started = time.perf_counter()
    workspace, task = validate_intent(workspace, task)
    question = question.strip()
    if not question or len(question) > 2000:
        raise ValueError("Question must contain 1 to 2000 characters.")
    if not 1 <= int(top_k) <= 20:
        raise ValueError("topK must be between 1 and 20.")
    fmt = AnswerFormat.coerce(answer_format)
    await require_session(db, user_id, session_id, workspace, lock=True)
    settings = get_settings()
    history = await _read_history(db, session_id, int(settings.conversation_history_limit))
    history_data = [m.as_dict() for m in history]
    query, resolved = resolve_followup(question, history_data)
    if enabled():
        record("request", question=question, retrieval_query=query, followup_resolved=resolved,
               history=history_data, session_id=session_id, workspace=workspace, task=task,
               marks=fmt.marks, top_k=top_k)
    student_answer = workspace == "student" and task in ("answer", "explain")
    diagram_requested = student_answer and asks_for_diagram(question)
    # A named path is the task even if an entity name also has quantity cues.
    visual_request = None if requested_knowledge_graph_path(query) else quantity_request(question)
    status = ({"provider": "source", "model": "source-assembly-v1", "hosted": False}
              if answer_mode == "original" or (visual_request and visual_request.explicit) else provider_status(settings))
    yield {"event": "meta", "data": {"provider": status["provider"], "model": status["model"],
        "hosted": status["hosted"], "fallbackConfigured": status.get("fallbackConfigured", False),
        "workspace": workspace, "provisional": True}}
    retrieval_started = time.perf_counter()
    visual_answer = None
    text_quantity_answer = None
    if visual_request is not None and visual_request.explicit:
        try:
            async with db.begin_nested():
                visual_answer = await resolve_visual_quantity(db, user_id, document_ids, settings, visual_request)
        except DBAPIError:
            visual_answer = unavailable_visual_quantity("unavailable")
    if visual_answer is None:
        chunks = await retrieve_evidence(db, user_id, query, top_k=top_k,
                                        answer_format=fmt if workspace == "student" else AnswerFormat.FIFTEEN,
                                        query_routing=True, allow_router_model=False,
                                        **({"document_ids": document_ids} if document_ids is not None else {}))
        graph_rag_status = getattr(chunks, "knowledge_graph_status", "not_reported")
        routing = getattr(chunks, "routing", {})
        spatial_status = getattr(chunks, "spatial_status", "not_reported")
        if visual_request:
            text_chunks = [chunk for chunk in chunks if not is_image_evidence(chunk)]
            text_quantity_answer = assemble_text_quantity(
                question, text_chunks, fmt.marks if workspace == "student" else 15,
            )
            unlinked = (text_quantity_answer is not None
                        and text_quantity_answer.selection.get("textQuantityReason") == "unlinked")
            if unlinked and has_text_quantity(
                [chunk for chunk in text_chunks if is_tabular_quantity_evidence(chunk)], visual_request,
            ):
                # A structured table can answer even when prose mentions an
                # unrelated number. Preserve table-based answer assembly.
                text_quantity_answer, unlinked = None, False
            if not unlinked and (text_quantity_answer is not None or has_text_quantity(text_chunks, visual_request)):
                chunks = text_chunks
            else:
                try:
                    async with db.begin_nested():
                        visual_answer = await resolve_visual_quantity(db, user_id, document_ids, settings, visual_request)
                        if visual_answer is None and visual_request.targets and document_ids:
                            visual_answer = await resolve_visual_quantity(
                                db, user_id, document_ids, settings, visual_request, pdf_fallback=True,
                            )
                except DBAPIError:
                    visual_answer = unavailable_visual_quantity("unavailable")
    if visual_answer is not None:
        chunks = []
        graph_rag_status = "not_requested"
        routing = {"path": "visual_quantity", "source": "local-rules", "hosted": False, "latencyMs": 0}
        spatial_status = "available" if visual_answer.sources else "not_recorded"
    learned_visual = False
    # Topic retrieval already ranks seeds and preserves expanded source order.
    # Do not prune children again with generation-oriented selection.
    chunks = list(chunks)
    rerank = {"signal": "source-topic-order", "applied": False, "scored": 0}
    if enabled():
        record("selection", selected=diagnostic_sources(chunks), selection=rerank, routing=routing)
    if routing.get("reranker"):
        rerank = {**rerank, **routing["reranker"], "selectionSignal": rerank["signal"],
                  "applied": routing["reranker"]["status"] == "ready",
                  "scored": routing["reranker"]["candidates"] if routing["reranker"]["status"] == "ready" else 0}
    retrieval_ms = int((time.perf_counter() - retrieval_started) * 1000)
    sources, blocks, warnings = [], [], []
    answer = ""
    model = status["model"]
    provider_used = status["provider"]
    hosted_used = status["hosted"]
    fallback_used = False
    first_token_ms = None
    abstained = not chunks
    verification = {"verified": False, "method": "lexical-attribution", "citationReferencesValid": False,
                    "note": "Lexical checks do not establish factual correctness or academic completeness."}
    finish_reason = ""
    original_answer = ""
    simplification_status = "no_evidence" if answer_mode == "simple" else "not_requested"
    evidence_selection = {"documentIds": document_ids, "documentScope": "all_owned" if document_ids is None else "selected"}
    if visual_answer is not None:
        answer = original_answer = visual_answer.answer
        sources = visual_answer.sources
        evidence_selection.update(visual_answer.selection)
        warnings.extend(visual_answer.warnings)
        abstained = not answer
        provider_used, model, hosted_used = "source", "visual-quantity-v1", False
        if answer:
            simplification_status = "not_needed" if answer_mode == "simple" else "not_requested"
            verification = {"verified": True, "method": evidence_selection["visualQuantityMethod"],
                            "citationReferencesValid": True,
                            "note": "Local image measurements are based on the cited source crop."}
    elif chunks:
        from generation.simplification import check_simplification, simplification_messages
        from generation.source_answers import assemble_source_answer
        assembled = text_quantity_answer if text_quantity_answer is not None else assemble_source_answer(
            query, chunks, fmt.marks if workspace == "student" else 15,
        )
        sources, blocks = assembled.sources, assembled.blocks
        learned_visual = any(getattr(source, "evidence_kind", "") == "visual_patch" for source in sources)
        original_answer = answer = assembled.answer
        evidence_selection = {**assembled.selection, **evidence_selection}
        if enabled():
            record("source_selection", answer_mode=answer_mode, selection=evidence_selection,
                   sources=diagnostic_sources(sources), blocks=diagnostic_sources(blocks))
        warnings.extend(assembled.warnings)
        abstained = not answer
        provider_used, model, hosted_used = "source", "source-assembly-v1", False
        verification = {"verified": bool(answer), "method": "stored-source-spans",
                        "citationReferencesValid": bool(answer),
                        "note": "Text matches stored source spans or extracted headings; this does not establish OCR fidelity or complete coverage."}
        if answer_mode == "simple" and answer:
            draft = ""
            simplification_status = "unavailable"
            rewrite_max_tokens = 1024
            simple_messages = simplification_messages(
                query, fmt.marks if workspace == "student" else 15,
                assembled.selection["answerWordTarget"], assembled.selection["units"],
            )
            if enabled():
                record("model_context", messages=simple_messages, blocks=diagnostic_sources(blocks),
                       sources=diagnostic_sources(sources), max_tokens=rewrite_max_tokens, warnings=warnings)
            try:
                async for delta in stream_answer(simple_messages, max_tokens=rewrite_max_tokens,
                                                 settings=settings, json_mode=True, purpose="simplification"):
                    hosted_used = True
                    if delta.text:
                        draft += delta.text
                    if delta.done:
                        finish_reason = delta.finish_reason
                if enabled():
                    record("provider_draft", status="complete", text=draft, finish_reason=finish_reason, model=status["model"])
                simplified = check_simplification(
                    draft if finish_reason not in ("length", "max_tokens") else "",
                    assembled.selection["units"],
                )
                simplification_status = simplified.status
                if simplified.answer:
                    answer = simplified.answer
                    model, provider_used = status["model"], status["provider"]
                    verification = {
                        "verified": True, "method": "lexical-simplification-check", "citationReferencesValid": True,
                        "rewrittenSpanCount": simplified.rewritten, "retainedSpanCount": simplified.retained,
                        "note": "Automated checks compared each rewrite with its selected source. Compare the original excerpts to confirm meaning.",
                    }
                    if simplified.retained:
                        warnings.append("Some passages kept their original wording to preserve source details.")
                elif simplification_status == "unchanged":
                    warnings.append("The rewrite kept the original wording; original excerpts are shown.")
                else:
                    warnings.append("The simplified wording did not pass checks; original excerpts are shown instead.")
            except GenerationUnavailableError as exc:
                if enabled():
                    record("provider_error", error_type=type(exc).__name__, status_code=getattr(exc, "status_code", None))
                    record("provider_draft", status="incomplete", text=draft, finish_reason=finish_reason, model=status["model"])
                hosted_used = hosted_used or bool(getattr(exc, "hosted_attempted", False))
                warnings.append("Simplification was unavailable; original excerpts are shown instead.")
        elif answer_mode == "simple":
            simplification_status = "no_evidence"
    if document_ids == []:
        warnings.append("No documents are selected. Select one or more documents to search.")
    if abstained and visual_answer is not None:
        reason = evidence_selection.get("visualQuantityReason")
        if reason == "multiple_images":
            answer = "More than one source image could match. Select the document and specify the page or figure."
        elif reason == "unavailable":
            answer = "I couldn't check image quantities right now. Try again."
        else:
            answer = "I couldn't read a reliable quantity or count from the selected source image."
    elif evidence_selection.get("answerStatus") == "insufficient_text_quantity":
        answer = ("The retrieved passages give different quantities. Could you specify which time, location, or version you mean?"
                  if evidence_selection.get("textQuantityReason") == "conflicting" else
                  "I couldn't find a number that the retrieved passages identify as the requested quantity.")
    elif abstained:
        answer = "I don't have enough supported evidence to answer this reliably. Try a more specific question or add relevant documents."
    if graph_rag_status == "unavailable":
        warnings.append("Entity-relation graph retrieval was unavailable; this answer used the available dense and document-structure evidence only.")
    elif graph_rag_status == "available_no_match":
        warnings.append(
            "The graph search did not find a complete source-supported path. Text retrieval supplied the available evidence."
            if routing.get("knowledgeGraphChainStatus") == "no_complete_path"
            else "No matching graph evidence was found. Text retrieval supplied the available evidence."
        )
    elif graph_rag_status == "pending":
        warnings.append("Entity-relation extraction is still pending for this account's documents; dense and document-structure evidence was used.")
    elif graph_rag_status == "empty":
        warnings.append("No entity-relation graph has been built for this account's documents yet; dense and document-structure evidence was used.")
    if hosted_used:
        warnings.append("Groq was used or attempted for this answer. The rewrite received the resolved question and selected evidence.")
    if fallback_used:
        warnings.append("Local Ollama inference failed or timed out; Groq generated the replacement draft.")
    if routing.get("hosted"):
        warnings.append("The query router used or attempted Groq to classify this question; routing sends the question, not document passages.")
    if enabled():
        record("final_decision", answer=answer, abstained=abstained, verification=verification,
               model=model, warnings=warnings, sources=diagnostic_sources(sources))
    latency_ms = int((time.perf_counter() - started) * 1000)
    metadata = {"sources": [source_payload(chunk) for chunk in sources], "verification": verification,
                "engine": provider_used, "model": model, "workspace": workspace, "task": task,
                "answerMode": answer_mode, "originalAnswer": original_answer,
                "simplificationStatus": simplification_status, "evidenceSelection": evidence_selection,
                "marks": fmt.marks if workspace == "student" else 0, "warnings": warnings,
                "insufficientContext": abstained, "abstained": abstained, "latencyMs": latency_ms,
                "firstTokenMs": first_token_ms, "fallbackUsed": fallback_used,
                "retrievalRouting": routing, "spatialContext": {"status": spatial_status, "learnedVisualEmbeddings": learned_visual},
                "knowledgeGraph": {"status": graph_rag_status, "maxHops": 3,
                                   "sourceCountInPrompt": sum(1 for source in sources
                                       if getattr(source, "knowledge_graph_path", None))}}
    created = datetime.now(timezone.utc)
    user_message = ChatMessage(session_id=uuid.UUID(str(session_id)), sender="user", content=question, created_at=created)
    assistant_message = ChatMessage(session_id=uuid.UUID(str(session_id)), sender="oracle", content=answer, created_at=created + timedelta(microseconds=1))
    if hasattr(ChatMessage, "evidence_metadata"):
        assistant_message.evidence_metadata = metadata
    db.add_all([user_message, assistant_message])
    await db.flush()
    history = await _read_history(db, session_id, max(12, int(settings.conversation_history_limit)))
    from reliability.routes import store_query_reliability
    scores = [float(getattr(chunk, "score", 0) or 0) for chunk in sources]
    await store_query_reliability(user_id, {"question": question, "answer": answer,
        "retrievalScore": max(scores, default=0), "avgRetrievalScore": sum(scores) / len(scores) if scores else 0,
        "sourceCount": len(sources), "uniqueDocuments": len({s.document_id for s in sources}),
        "factualGrounded": False, "insufficientContext": abstained,
        "sources": [{**source_payload(s), "id": s.chunk_id,
                     "relevanceScore": s.score, "status": "UNVERIFIED"} for s in sources],
        "generation": metadata, "pipelineVersion": PIPELINE_VERSION}, db=db)
    result = ConversationAnswer(session_id=str(session_id), question=question, retrieval_query=query,
        followup_resolved=resolved, answer=answer, engine=provider_used, model=model,
        marks=fmt.marks if workspace == "student" else 0, verification=verification, warnings=warnings,
        sources=sources, history=[m.as_dict() for m in history], rerank=rerank,
        insufficient_context=abstained, abstained=abstained, latency_ms=latency_ms,
        answer_mode=answer_mode, original_answer=original_answer, simplification_status=simplification_status,
        evidence_selection=evidence_selection, workspace=workspace, task=task, first_token_ms=first_token_ms, hosted=hosted_used or bool(routing.get("hosted")),
        timings={"retrievalMs": retrieval_ms, "routingMs": routing.get("latencyMs", 0),
                 "firstTokenMs": first_token_ms, "totalMs": latency_ms})
    # Do not expose unverified provider text to the chat or voice client. The
    # validated answer is emitted as one final delta; token-level streaming
    # would leak hallucinated claims before the evidence gate can run.
    if not abstained:
        yield {"event": "delta", "data": {"text": answer, "provisional": False}}
    yield {"event": "final", "data": result}


async def answer_with_memory(db: Any, **kwargs) -> ConversationAnswer:
    async for event in stream_with_memory(db, **kwargs):
        if event["event"] == "final":
            return event["data"]
    raise GenerationUnavailableError("The conversation ended without a final answer.")


async def conversation_status() -> dict:
    return {"memory": {"backend": "postgresql", "available": None, "error": None},
            "conversationModel": provider_status(), "pipelineVersion": PIPELINE_VERSION}


__all__ = ["ConversationAnswer", "ConversationSessionNotFound", "SessionBusyError", "PIPELINE_VERSION",
           "answer_with_memory", "stream_with_memory", "require_session", "conversation_history",
           "clear_conversation", "conversation_status", "source_payload"]
