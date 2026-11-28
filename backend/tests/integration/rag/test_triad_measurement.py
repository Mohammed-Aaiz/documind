"""Phase G: the RAG triad measured on the real pipeline, over a disposable DB.

What runs
---------
A small corpus is ingested (real rows, real pgvector embeddings, real structure
graph), then every question goes through the **production** pipeline — the same
``Brain`` + capability registry the API uses, the same retriever, the same
extractive QA model.  Nothing is stubbed and no answer is composed by this file.

The three metrics are then computed from what the pipeline actually produced
(``evaluation.triad``): faithfulness by the deterministic verifier, answer
relevance by the project's embedding model, context precision as average
precision over the blocks that support a stated claim.

Database safety
---------------
The ``isolated_database`` fixture provisions (and drops) a separate database on
the application's server, under the least-privileged evaluation role, through
``evaluation.lifecycle_authority``.  This test therefore cannot touch
application rows: the role it connects as is denied ``CONNECT`` on that
database.  No ``DELETE`` is issued; cleanup is the database drop.

Written artifact
----------------
``backend/evaluation/reports/triad_2026-10-23/`` — ``REPORT.md`` and
``summary.json``.  Re-running the test rewrites them with that run's numbers.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest

from evaluation import triad
from tests.fixtures.integration_db import isolated_database  # noqa: F401 - a pytest fixture

REPORT_DIR = Path(__file__).resolve().parents[3] / "evaluation" / "reports" / "triad_2026-10-23"

#: ``(document name, ((page, heading_path, content), ...))``.  Small on purpose:
#: the point is a real measurement, not a corpus.
CORPUS = (
    (
        "maintenance.txt",
        (
            (4, ("Maintenance", "Calibration"),
             "The lidar calibration interval is 6 months. "
             "Calibration must be performed by a certified technician."),
            (4, ("Maintenance", "Calibration"),
             "The calibration record is retained for three years after service."),
            (6, ("Maintenance", "Warranty"),
             "The warranty period is 24 months from the date of delivery. "
             "The warranty covers the sensor head and the controller board."),
            (6, ("Maintenance", "Warranty"),
             "Warranty claims must be filed within 30 days of the failure."),
            (8, ("Maintenance", "Torque"),
             "The mounting bolts are tightened to 45 newton metres. "
             "Over-tightening cracks the housing."),
        ),
    ),
    (
        "darwin.txt",
        (
            (1, ("Origins",),
             "Charles Darwin published On the Origin of Species in 1859. "
             "The book introduced the theory of natural selection."),
            (2, ("Origins", "Voyage"),
             "Darwin collected specimens during the voyage of HMS Beagle. "
             "The voyage lasted five years."),
        ),
    ),
    (
        "france.txt",
        (
            (1, ("France",),
             "The capital of France in 1800 was Paris. "
             "Napoleon Bonaparte was the First Consul at that time."),
            (1, ("France", "Administration"),
             "The Consulate lasted from 1799 until 1804."),
        ),
    ),
)

QUESTIONS = (
    ("What is the lidar calibration interval?", True),
    ("What does the warranty cover?", True),
    ("To what torque are the mounting bolts tightened?", True),
    ("When did Darwin publish On the Origin of Species?", True),
    ("What was the capital of France in 1800?", True),
    ("What is the melting point of tungsten?", False),
)


def _all_chunks():
    for name, chunks in CORPUS:
        for page, heading, content in chunks:
            yield name, page, heading, content


async def _seed(db):
    """Create one user, the corpus and its structure graph.  Returns the user id."""
    from passlib.context import CryptContext

    from auth.models import User
    from documents.models import Document, DocumentChunk
    from embeddings.model import embed_texts
    from graph.service import ChunkView, replace_document_graph

    pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")
    user = User(
        id=uuid.uuid4(),
        email="triad@test.com",
        name="Triad Measurement",
        hashed_password=pwd.hash("TriadPass123!"),
        is_active=True,
    )
    db.add(user)
    await db.flush()

    rows = list(_all_chunks())
    vectors = embed_texts([content for _, _, _, content in rows])

    offset = 0
    for name, chunks in CORPUS:
        document = Document(
            id=uuid.uuid4(),
            user_id=user.id,
            name=name,
            file_type="txt",
            file_size=sum(len(content) for _, _, content in chunks),
            stored_path=f"/tmp/triad/{name}",
            embedding_status="ready",
            chunk_count=len(chunks),
        )
        db.add(document)
        await db.flush()

        views = []
        for index, (page, heading, content) in enumerate(chunks):
            chunk_id = uuid.uuid4()
            db.add(
                DocumentChunk(
                    id=chunk_id,
                    document_id=document.id,
                    chunk_index=index,
                    content=content,
                    page=page,
                    heading_path=list(heading),
                    section=heading[-1],
                    element_type="paragraph",
                    embedding=vectors[offset + index],
                )
            )
            views.append(
                ChunkView(
                    chunk_id=str(chunk_id),
                    index=index,
                    page=page,
                    heading_path=tuple(heading),
                )
            )
        offset += len(chunks)
        await replace_document_graph(db, document.id, views)

    await db.commit()
    return str(user.id)


async def _structure_triples(db, chunk_ids: list[uuid.UUID]) -> list[tuple[str, str, str]]:
    """Structure-graph edges whose *both* endpoints are in the retrieved context.

    These are the graph records retrieved alongside the chunks.  They carry no
    text of their own (they connect chunks already in the context), so the triad
    counts them and never credits them as evidence.
    """
    from sqlalchemy import select

    from graph.models import DocumentGraphEdge

    if not chunk_ids:
        return []
    result = await db.execute(
        select(
            DocumentGraphEdge.source_chunk_id,
            DocumentGraphEdge.relation,
            DocumentGraphEdge.target_chunk_id,
        ).where(
            DocumentGraphEdge.source_chunk_id.in_(chunk_ids),
            DocumentGraphEdge.target_chunk_id.in_(chunk_ids),
        )
    )
    return [(str(source), str(relation), str(target)) for source, relation, target in result.all()]


async def _measure(dsn: str):
    """Run every question through the production pipeline and score it."""
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    # Every mapped class must be imported before the mappers configure, or a
    # relationship target cannot be resolved by name.
    from chat.models import ChatMessage, ChatSession  # noqa: F401
    from reliability.models import ReliabilityLog, SourceRef  # noqa: F401
    from user.models import UserSettings  # noqa: F401
    from verification.models import VerificationResult  # noqa: F401

    from brain import Brain
    from brain.adapters import create_registry
    from brain.types import ExecutionContext
    from documents.models import DocumentChunk
    from generation.service import build_evidence_blocks

    engine = create_async_engine(dsn)
    samples = []
    try:
        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as db:
            user_id = await _seed(db)
            brain = Brain(create_registry(db))

            for question, _answerable in QUESTIONS:
                ctx = await brain.process(
                    ExecutionContext(user_id=user_id, raw_question=question, top_k=5)
                )
                response = ctx.response
                blocks = build_evidence_blocks(response.sources)

                chunk_ids = [
                    uuid.UUID(block.chunk_id) for block in blocks if block.chunk_id
                ]
                triples = await _structure_triples(db, chunk_ids)

                # Abstention is a property of the answer, not of the outcome:
                # a PARTIAL outcome can still carry a produced answer.
                sample = triad.TriadSample(
                    question=question,
                    answer=response.answer,
                    blocks=blocks,
                    context_triples=triples,
                    abstained=response.insufficient_context or not response.answer.strip(),
                )
                score = triad.score_sample(sample)
                samples.append(
                    {
                        "question": question,
                        "outcome": ctx.outcome.value,
                        "answer": response.answer,
                        "sources": len(response.sources),
                        "blocks": len(blocks),
                        "score": score,
                    }
                )
                print(
                    f"[triad] {question!r} outcome={ctx.outcome.value} "
                    f"blocks={len(blocks)} triples={len(triples)} "
                    f"faithfulness={score.faithfulness} relevance={score.answer_relevance} "
                    f"precision={score.context_precision} answer={response.answer!r}"
                )
    finally:
        await engine.dispose()
    return samples


def _write_report(samples, summary: dict) -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "measured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "method": {
            "faithfulness": "deterministic verifier (generation.verification.verify_answer)",
            "answer_relevance": "cosine(embed(question), embed(answer)), all-MiniLM-L6-v2",
            "context_precision": "average precision@k over blocks supporting a stated claim",
            "judge": "none — no LLM judge is used; this is not a Ragas/TruLens score",
        },
        "summary": summary,
        "questions": [
            {
                "question": row["question"],
                "outcome": row["outcome"],
                "answer": row["answer"],
                "sources": row["sources"],
                "blocks": row["blocks"],
                "triples": row["score"].triples,
                "faithfulness": row["score"].faithfulness,
                "answer_relevance": row["score"].answer_relevance,
                "context_precision": row["score"].context_precision,
                "claims": row["score"].claims,
                "supported_claims": row["score"].supported_claims,
                "unsupported": [
                    {"claim": sentence, "reason": reason}
                    for sentence, reason in row["score"].unsupported
                ],
                "abstained": row["score"].abstained,
            }
            for row in samples
        ],
    }
    (REPORT_DIR / "summary.json").write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8"
    )

    lines = [
        "# RAG triad — measured on the real pipeline (2026-10-23)",
        "",
        "Every row is a real retrieval + real extractive answer over a disposable",
        "PostgreSQL+pgvector database provisioned under the least-privileged",
        "evaluation role. No answer, score or span is composed by the harness.",
        "",
        "| Metric | Definition |",
        "|---|---|",
        "| Faithfulness | supported claims / claims, judged by the deterministic verifier |",
        "| Answer relevance | cosine(embed(question), embed(answer)) |",
        "| Context precision | average precision@k over blocks that support a stated claim |",
        "",
        "No LLM judge is used, so these are **not** Ragas/TruLens scores.",
        "",
        "## Summary",
        "",
        f"- samples: {summary['samples']} (answered {summary['answered']}, abstained {summary['abstained']})",
        f"- faithfulness: {summary['faithfulness']}",
        f"- answer relevance: {summary['answer_relevance']}",
        f"- context precision: {summary['context_precision']}",
        f"- claims: {summary['claims']} ({summary['supported_claims']} supported)",
        f"- structure-graph triples retrieved with the context: {summary.get('triples', 0)}",
        "",
        "## Per question",
        "",
        "| Question | Outcome | Blocks | Triples | Faith. | Relevance | Precision |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in samples:
        score = row["score"]
        lines.append(
            f"| {row['question']} | {row['outcome']} | {row['blocks']} | {score.triples} | "
            f"{score.faithfulness} | {score.answer_relevance} | {score.context_precision} |"
        )
    lines.extend(["", "## Answers produced", ""])
    for row in samples:
        answer = row["answer"].strip().replace("\n", " ")
        lines.append(f"- **{row['question']}** ({row['outcome']}): {answer or '(withheld)'}")

    lines.extend(["", "## Why a score is what it is", ""])
    for row in samples:
        score = row["score"]
        if score.abstained or not score.unsupported:
            continue
        for sentence, reason in score.unsupported:
            lines.append(f"- {row['question']!r}: {sentence!r} — {reason}")

    lines.extend([
        "",
        "## Limitations of this measurement",
        "",
        "1. The relevance judgment is the project's deterministic verifier, not an",
        "   LLM judge: these numbers are not Ragas/TruLens scores and must not be",
        "   quoted as such.",
        "2. A single-token extractive answer (\"1859\", \"Paris\") is not",
        "   attributable text, so the verifier refuses it and faithfulness is 0.0",
        "   by definition. That is a limit of the judge on bare spans, not evidence",
        "   that the span is ungrounded; the reason is recorded per claim above.",
        "3. The graph retrieved with the context is a document *structure* graph",
        "   (NEXT / PREV / SAME_PAGE / SAME_SECTION). Its edges connect chunks",
        "   already in the context and carry no text, so they are counted and never",
        "   credited as evidence.",
        "4. One user, three documents, top_k=5: retrieved blocks include other",
        "   documents, so context precision reflects ordinary cross-document noise.",
        "",
    ])
    (REPORT_DIR / "REPORT.md").write_text("\n".join(lines), encoding="utf-8")


@pytest.mark.asyncio
async def test_triad_measured_on_the_real_pipeline(isolated_database):
    from chat.qa_model import is_model_available

    assert is_model_available(), "the measurement needs the real QA model"

    samples = await _measure(isolated_database.dsn)
    summary = triad.aggregate([row["score"] for row in samples])

    assert summary["samples"] == len(QUESTIONS)
    assert summary["answered"] >= len(QUESTIONS) - 1, summary
    assert summary["faithfulness"] is not None
    for metric in ("faithfulness", "answer_relevance", "context_precision"):
        assert 0.0 <= summary[metric] <= 1.0, (metric, summary[metric])

    # Every scored sample must satisfy the metric definitions it is scored by:
    # no claims means no faithfulness, no supporting citation means no precision.
    for row in samples:
        score = row["score"]
        if score.abstained:
            continue
        assert 0.0 <= score.faithfulness <= 1.0 and 0.0 <= score.context_precision <= 1.0
        assert 0.0 <= score.answer_relevance <= 1.0
        if score.claims == 0:
            assert score.faithfulness == 0.0
        if not score.relevant_blocks:
            assert score.context_precision == 0.0

    # The unanswerable question must abstain (or answer nothing) rather than be
    # scored as a low-quality answer.
    unanswerable = [
        row for row in samples if row["question"] == "What is the melting point of tungsten?"
    ][0]
    assert unanswerable["score"].abstained, unanswerable["answer"]

    _write_report(samples, summary)
    print(f"[triad] summary: {summary}")
