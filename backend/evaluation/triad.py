"""The RAG triad — faithfulness, answer relevance, context precision.

What these numbers are
----------------------

Three metrics, each computed from artifacts the pipeline already produced for
one question: the answer, the numbered evidence blocks it was given, and the
question itself.  Nothing is sampled, guessed or model-judged.

=============== =========================================================
Metric          Definition used here
=============== =========================================================
Faithfulness    ``supported claims / claims``, where a claim is one sentence
                of the answer and *supported* means the deterministic
                verifier (``generation.verification.verify_answer``)
                attributes it to at least one evidence block.  An answer
                the verifier cannot check (no claims, no evidence) scores
                0.0, never 1.0.
Answer          ``cosine(embed(question), embed(answer))``, clipped to
relevance       ``[0, 1]``.  Computed with the project's own embedding model.
                An empty answer, or the abstention marker, scores 0.0 and is
                counted as an abstention instead of a low-relevance answer.
Context         average precision ``@k`` over the ranked evidence blocks:
precision       for every block that supports a claim the answer actually
                makes, ``precision@i = (#relevant in top i) / i``; the mean of
                those values is the score.  No supporting block -> 0.0.
=============== =========================================================

Why this is not ``ragas`` / ``trulens``
---------------------------------------

Those libraries' faithfulness, answer-relevance and context-precision
implementations call an LLM judge.  This repository has no judge model
credentialed, and a metric computed by an unavailable judge would be invented,
not measured.  The definitions above are the same three quantities with a
*documented deterministic* relevance judgment in place of the judge: the
project's own verifier, whose thresholds and failure modes are themselves
measured (``evaluation/reports/claim_verification_*``).  A number produced here
is reproducible offline and must not be presented as a Ragas/TruLens score.

Knowledge-graph triples
-----------------------

``context_triples`` accepts the graph edges retrieved alongside the chunks
(``source --RELATION--> target``).  This repository's graph is a *document
structure* graph: its relations are ``NEXT`` / ``PREV`` / ``SAME_PAGE`` /
``SAME_SECTION`` over chunks that are already in the block list, so an edge
carries no text of its own and cannot support a claim.  The triples are
therefore reported as counts (``triples``) and never counted as evidence.  A
future entity/relation graph would have to supply edge text to change that.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Sequence

from generation.types import EvidenceBlock
from generation.verification import verify_answer

#: Answers that carry no content to score.  The exact marker the API returns
#: when it withholds an answer is not imported here on purpose: a caller passes
#: whether the response abstained, so this module never has to guess.
ABSTENTION = "[insufficient evidence]"

Embedder = Callable[[Sequence[str]], Sequence[Sequence[float]]]


@dataclass(frozen=True)
class TriadSample:
    """One question's real pipeline output, ready to be scored."""

    question: str
    answer: str
    blocks: Sequence[EvidenceBlock] = ()
    #: Structure-graph edges retrieved with the context: ``(source, relation, target)``.
    context_triples: Sequence[tuple[str, str, str]] = ()
    #: True when the pipeline withheld an answer; such a sample is not scored.
    abstained: bool = False


@dataclass(frozen=True)
class TriadScore:
    """The three metrics for one sample, plus the facts behind them."""

    faithfulness: float
    answer_relevance: float
    context_precision: float
    claims: int = 0
    supported_claims: int = 0
    relevant_blocks: tuple[int, ...] = ()
    triples: int = 0
    abstained: bool = False
    #: ``(claim, verifier reason)`` for every claim the verifier did not support.
    unsupported: tuple[tuple[str, str], ...] = ()
    detail: dict = field(default_factory=dict)


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if not na or not nb:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))


def _default_embedder(texts: Sequence[str]) -> Sequence[Sequence[float]]:
    from embeddings.model import embed_texts

    return embed_texts(list(texts))


def is_abstention(answer: str, *, abstained: bool = False) -> bool:
    """Whether this answer carries content to score."""
    if abstained:
        return True
    stripped = (answer or "").strip()
    return not stripped or ABSTENTION in stripped.casefold()


def _verify(blocks: Sequence[EvidenceBlock], answer: str, question: str):
    """The verifier's report, or ``None`` when there is nothing to verify."""
    if not blocks or not (answer or "").strip():
        return None
    return verify_answer(answer, blocks, question=question or None)


def faithfulness(blocks: Sequence[EvidenceBlock], answer: str, question: str = "") -> tuple[float, int, int]:
    """``(score, supported claims, claims)`` for one answer over its evidence."""
    report = _verify(blocks, answer, question)
    if report is None or not report.claims:
        return 0.0, 0, 0
    claims = len(report.claims)
    return report.supported_claims / claims, report.supported_claims, claims


def _precision_from(report, blocks: Sequence[EvidenceBlock]) -> tuple[float, tuple[int, ...]]:
    """Average precision ``@k`` from an existing verification report."""
    cited = sorted(
        {
            index
            for claim in report.claims
            if claim.supported
            for index in claim.citation_indices
            if 1 <= index <= len(blocks)
        }
    )
    if not cited:
        return 0.0, ()

    precisions: list[float] = []
    hits = 0
    relevant = set(cited)
    for position, block in enumerate(blocks, start=1):
        if block.index in relevant:
            hits += 1
            precisions.append(hits / position)
    return sum(precisions) / len(precisions), tuple(cited)


def context_precision(
    blocks: Sequence[EvidenceBlock], answer: str, question: str = ""
) -> tuple[float, tuple[int, ...]]:
    """Average precision ``@k`` over the blocks that support a stated claim.

    A block is relevant when a *supported* claim of the answer cites it.  Blocks
    are ranked by their citation index (the order the retriever produced, which
    ``build_evidence_blocks`` preserves).
    """
    report = _verify(blocks, answer, question)
    if report is None:
        return 0.0, ()
    return _precision_from(report, blocks)


def answer_relevance(
    question: str, answer: str, *, embedder: Embedder | None = None
) -> float:
    """Cosine similarity between the question and the answer embeddings."""
    if not (question or "").strip() or not (answer or "").strip():
        return 0.0
    embed = embedder or _default_embedder
    vectors = embed([question, answer])
    if len(vectors) != 2:
        raise ValueError("the embedder must return one vector per input text")
    return _cosine(vectors[0], vectors[1])


def score_sample(sample: TriadSample, *, embedder: Embedder | None = None) -> TriadScore:
    """Compute all three metrics for one pipeline output."""
    abstained = is_abstention(sample.answer, abstained=sample.abstained)
    if abstained:
        return TriadScore(
            faithfulness=0.0,
            answer_relevance=0.0,
            context_precision=0.0,
            triples=len(sample.context_triples),
            abstained=True,
            detail={"reason": "the pipeline withheld an answer; nothing to score"},
        )

    report = _verify(sample.blocks, sample.answer, sample.question)
    if report is None or not report.claims:
        faith, supported, claims = 0.0, 0, 0
        precision, relevant = 0.0, ()
    else:
        claims = len(report.claims)
        supported = report.supported_claims
        faith = supported / claims
        precision, relevant = _precision_from(report, sample.blocks)
    relevance = answer_relevance(sample.question, sample.answer, embedder=embedder)
    return TriadScore(
        faithfulness=round(faith, 4),
        answer_relevance=round(relevance, 4),
        context_precision=round(precision, 4),
        claims=claims,
        supported_claims=supported,
        relevant_blocks=relevant,
        triples=len(sample.context_triples),
        abstained=False,
        unsupported=tuple(
            (claim.sentence, claim.reason)
            for claim in (report.claims if report is not None else ())
            if not claim.supported
        ),
        detail={
            "blocks": len(sample.blocks),
            "relations": sorted({relation for _, relation, _ in sample.context_triples}),
        },
    )


def aggregate(scores: Sequence[TriadScore]) -> dict:
    """Macro-average over answered samples, with abstentions counted separately.

    Abstentions are reported, never averaged in as zeros: mixing "the system
    correctly declined" into a faithfulness mean would describe neither.
    """
    answered = [score for score in scores if not score.abstained]
    summary = {
        "samples": len(scores),
        "answered": len(answered),
        "abstained": len(scores) - len(answered),
    }
    if not answered:
        summary.update(
            faithfulness=None, answer_relevance=None, context_precision=None,
            claims=0, supported_claims=0,
        )
        return summary

    def _mean(values: Sequence[float]) -> float:
        return round(sum(values) / len(values), 4)

    summary.update(
        faithfulness=_mean([score.faithfulness for score in answered]),
        answer_relevance=_mean([score.answer_relevance for score in answered]),
        context_precision=_mean([score.context_precision for score in answered]),
        claims=sum(score.claims for score in answered),
        supported_claims=sum(score.supported_claims for score in answered),
        triples=sum(score.triples for score in answered),
    )
    return summary


__all__ = [
    "ABSTENTION",
    "TriadSample",
    "TriadScore",
    "aggregate",
    "answer_relevance",
    "context_precision",
    "faithfulness",
    "is_abstention",
    "score_sample",
]
