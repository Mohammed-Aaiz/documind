"""The triad metrics are deterministic: same input, same number.

Every score here is checked against a hand-computed value.  The embedder is
replaced, so no model is loaded; the verifier is the real one.
"""

from __future__ import annotations

import pytest

from evaluation import triad
from generation.types import EvidenceBlock

BLOCK_ONE = EvidenceBlock(
    index=1,
    content="Charles Darwin published On the Origin of Species in 1859.",
    document_name="darwin.txt",
)
BLOCK_TWO = EvidenceBlock(
    index=2,
    content="The book introduced the theory of natural selection.",
    document_name="darwin.txt",
)

QUESTION = "When did Darwin publish On the Origin of Species?"


def _unit(vector):
    return lambda texts: [vector for _ in texts]


# ---------------------------------------------------------------------------
# Faithfulness
# ---------------------------------------------------------------------------


def test_a_fully_attributed_answer_scores_one():
    answer = "Darwin published On the Origin of Species in 1859 [1]."
    score, supported, claims = triad.faithfulness([BLOCK_ONE], answer, QUESTION)
    assert claims >= 1
    assert supported == claims
    assert score == 1.0


def test_a_half_supported_answer_scores_the_ratio():
    answer = (
        "Darwin published On the Origin of Species in 1859 [1]. "
        "He wrote it during a voyage to the Galapagos [1]."
    )
    score, supported, claims = triad.faithfulness([BLOCK_ONE], answer, QUESTION)
    assert claims == 2
    assert supported == 1
    assert score == 0.5


def test_no_evidence_scores_zero_rather_than_a_vacuous_pass():
    assert triad.faithfulness([], "Darwin published in 1859 [1].", QUESTION) == (0.0, 0, 0)


def test_an_empty_answer_scores_zero():
    assert triad.faithfulness([BLOCK_ONE], "   ", QUESTION) == (0.0, 0, 0)


# ---------------------------------------------------------------------------
# Context precision
# ---------------------------------------------------------------------------


def test_the_first_block_supporting_scores_one():
    answer = "Darwin published On the Origin of Species in 1859 [1]."
    precision, relevant = triad.context_precision([BLOCK_ONE, BLOCK_TWO], answer, QUESTION)
    assert relevant == (1,)
    assert precision == 1.0  # precision@1 = 1/1


def test_a_supporting_block_at_rank_two_scores_one_half():
    answer = "The book introduced the theory of natural selection [2]."
    precision, relevant = triad.context_precision([BLOCK_ONE, BLOCK_TWO], answer, QUESTION)
    assert relevant == (2,)
    assert precision == 0.5  # precision@2 = 1/2


def test_an_uncited_claim_is_attributed_to_the_block_that_supports_it():
    """The verifier attributes an uncited claim; that is a citation, not a guess."""
    answer = "The book introduced the theory of natural selection."
    precision, relevant = triad.context_precision([BLOCK_ONE, BLOCK_TWO], answer, QUESTION)
    assert relevant == (2,)
    assert precision == 0.5


def test_no_supporting_block_scores_zero():
    answer = "Paris was the capital of France in 1800."
    precision, relevant = triad.context_precision([BLOCK_ONE, BLOCK_TWO], answer, QUESTION)
    assert relevant == ()
    assert precision == 0.0


def test_a_citation_outside_the_block_range_is_ignored():
    answer = "Darwin published On the Origin of Species in 1859 [9]."
    precision, relevant = triad.context_precision([BLOCK_ONE], answer, QUESTION)
    assert relevant == ()
    assert precision == 0.0


# ---------------------------------------------------------------------------
# Answer relevance
# ---------------------------------------------------------------------------


def test_identical_embeddings_score_one():
    assert triad.answer_relevance(QUESTION, "Darwin, 1859.", embedder=_unit([1.0, 0.0])) == 1.0


def test_orthogonal_embeddings_score_zero():
    vectors = iter([[1.0, 0.0], [0.0, 1.0]])

    def embed(texts):
        return [next(vectors) for _ in texts]

    assert triad.answer_relevance(QUESTION, "Paris.", embedder=embed) == 0.0


def test_empty_texts_score_zero_without_calling_the_embedder():
    def embed(_texts):
        raise AssertionError("the embedder must not be called for empty text")

    assert triad.answer_relevance("", "Darwin, 1859.", embedder=embed) == 0.0
    assert triad.answer_relevance(QUESTION, "", embedder=embed) == 0.0


def test_every_relevance_is_a_probability_like_fraction():
    value = triad.answer_relevance(QUESTION, "Darwin, 1859.", embedder=_unit([0.3, -0.9]))
    assert 0.0 <= value <= 1.0


# ---------------------------------------------------------------------------
# Samples and aggregation
# ---------------------------------------------------------------------------


def test_score_sample_reports_every_metric_and_its_facts():
    sample = triad.TriadSample(
        question=QUESTION,
        answer="Darwin published On the Origin of Species in 1859 [1].",
        blocks=[BLOCK_ONE, BLOCK_TWO],
        context_triples=[("c1", "NEXT", "c2")],
    )
    score = triad.score_sample(sample, embedder=_unit([1.0, 0.0]))
    assert score.faithfulness == 1.0
    assert score.context_precision == 1.0
    assert score.answer_relevance == 1.0
    assert score.claims == 1 and score.supported_claims == 1
    assert score.relevant_blocks == (1,)
    assert score.triples == 1
    assert score.abstained is False


def test_unsupported_claims_are_reported_with_the_verifier_reason():
    sample = triad.TriadSample(
        question=QUESTION,
        answer="Darwin published On the Origin of Species in 1859 [1]. He sailed to Mars in 1866 [1].",
        blocks=[BLOCK_ONE],
    )
    score = triad.score_sample(sample, embedder=_unit([1.0, 0.0]))
    assert score.supported_claims == 1
    assert len(score.unsupported) == 1
    sentence, reason = score.unsupported[0]
    assert "Mars" in sentence
    assert reason  # the verifier says why, not just "false"


def test_an_abstention_is_flagged_and_scores_zero():
    score = triad.score_sample(
        triad.TriadSample(question=QUESTION, answer="", blocks=[BLOCK_ONE]),
        embedder=_unit([1.0, 0.0]),
    )
    assert score.abstained is True
    assert (score.faithfulness, score.answer_relevance, score.context_precision) == (0.0, 0.0, 0.0)


def test_the_abstention_marker_is_recognised():
    assert triad.is_abstention(triad.ABSTENTION)
    assert triad.is_abstention("") is True
    assert triad.is_abstention("Darwin, 1859.") is False
    assert triad.is_abstention("Darwin, 1859.", abstained=True) is True


def test_aggregate_averages_answered_samples_and_counts_abstentions():
    answered = triad.TriadScore(
        faithfulness=1.0, answer_relevance=0.8, context_precision=0.5,
        claims=2, supported_claims=2, triples=0,
    )
    half = triad.TriadScore(
        faithfulness=0.5, answer_relevance=0.4, context_precision=0.5,
        claims=2, supported_claims=1, triples=0,
    )
    abstained = triad.TriadScore(
        faithfulness=0.0, answer_relevance=0.0, context_precision=0.0, abstained=True,
    )
    summary = triad.aggregate([answered, half, abstained])
    assert summary["samples"] == 3
    assert summary["answered"] == 2
    assert summary["abstained"] == 1
    assert summary["faithfulness"] == 0.75
    assert summary["answer_relevance"] == 0.6
    assert summary["context_precision"] == 0.5
    assert summary["claims"] == 4 and summary["supported_claims"] == 3


def test_aggregate_of_only_abstentions_reports_no_metric():
    summary = triad.aggregate([triad.TriadScore(0.0, 0.0, 0.0, abstained=True)])
    assert summary["faithfulness"] is None
    assert summary["answered"] == 0


def test_triples_are_counted_but_never_credited_as_evidence():
    """A structure-graph edge carries no text, so it can support no claim."""
    score = triad.score_sample(
        triad.TriadSample(
            question=QUESTION,
            answer="Darwin published On the Origin of Species in 1859 [1].",
            blocks=[],
            context_triples=[("c1", "NEXT", "c2"), ("c1", "SAME_SECTION", "c3")],
        ),
        embedder=_unit([1.0, 0.0]),
    )
    assert score.triples == 2
    assert score.faithfulness == 0.0
    assert score.context_precision == 0.0


@pytest.mark.parametrize("answer", ["", "   ", triad.ABSTENTION])
def test_nothing_to_score_never_yields_a_perfect_score(answer):
    score = triad.score_sample(
        triad.TriadSample(question=QUESTION, answer=answer, blocks=[BLOCK_ONE]),
        embedder=_unit([1.0, 0.0]),
    )
    assert score.faithfulness == 0.0
