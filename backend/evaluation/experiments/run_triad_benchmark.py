"""Triad at benchmark scale — the frozen benchmark's gold contexts.

What this measures, and what it does not
----------------------------------------

Every example in ``qa_benchmark_v1.jsonl`` carries a question, a gold context
and a gold answer (SQuAD-style).  This runner puts the **production extractive
QA model** (``chat.qa_model.answer_question``) over each gold context and scores
what it produced with ``evaluation.triad`` — the same deterministic metrics used
on the end-to-end path.

What is genuinely measured:

* faithfulness — the deterministic verifier's attribution of the model's answer
  to the gold context;
* answer relevance — cosine(question, answer) with the project's embedding model;
* abstention behaviour, including on the ``is_impossible`` subset.

What is **not** measured:

* retrieval.  The gold context is supplied, so no chunking, pgvector search,
  reranking or evidence fusion runs.  This is deliberately not a retrieval
  evaluation and must not be reported as one.
* context precision as a *retrieval* metric.  The context is split into
  sentences in document order; ``context_precision`` is therefore average
  precision over that given order, reported for completeness only.

Usage (from ``backend/``)::

    ./venv/Scripts/python.exe evaluation/experiments/run_triad_benchmark.py
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from chat.qa_model import answer_question  # noqa: E402
from evaluation import triad  # noqa: E402
from generation.types import EvidenceBlock  # noqa: E402

BENCHMARK = (
    BACKEND_DIR / "phases" / "phase4f" / "phase4f_5d" / "benchmark" / "qa_benchmark_v1.jsonl"
)
REPORT_DIR = BACKEND_DIR / "evaluation" / "reports" / "triad_benchmark_2026-10-24"

_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def _blocks(example_id: str, context: str) -> list[EvidenceBlock]:
    sentences = [part.strip() for part in _SENTENCE.split(context) if part.strip()]
    return [
        EvidenceBlock(index=index, content=text, document_name=example_id)
        for index, text in enumerate(sentences, start=1)
    ]


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().casefold())


def main() -> int:
    examples = [
        json.loads(line)
        for line in BENCHMARK.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    rows: list[dict] = []
    for example in examples:
        question = str(example.get("question") or "").strip()
        context = str(example.get("context") or "").strip()
        if not question or not context:
            continue

        result = answer_question(question, context)
        answer = str(result.get("answer") or "").strip()
        blocks = _blocks(str(example.get("example_id") or ""), context)

        score = triad.score_sample(
            triad.TriadSample(question=question, answer=answer, blocks=blocks)
        )
        gold = str(example.get("answer") or "")
        rows.append(
            {
                "example_id": example.get("example_id"),
                "question": question,
                "gold": gold,
                "answer": answer,
                "qa_score": round(float(result.get("score") or 0.0), 4),
                "impossible": bool(
                    (example.get("metadata") or {}).get("is_impossible")
                ),
                "faithfulness": score.faithfulness,
                "answer_relevance": score.answer_relevance,
                "context_precision": score.context_precision,
                "claims": score.claims,
                "supported_claims": score.supported_claims,
                "abstained": score.abstained,
                "gold_match": bool(gold) and _normalise(gold) in _normalise(answer),
            }
        )

    def mean(values: list[float]) -> float | None:
        return round(sum(values) / len(values), 4) if values else None

    scored = [row for row in rows if not row["abstained"]]
    impossible = [row for row in rows if row["impossible"]]
    answerable = [row for row in rows if not row["impossible"]]

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "benchmark": str(BENCHMARK.relative_to(BACKEND_DIR)),
        "benchmark_examples_scored": len(rows),
        "scope": "gold context + production extractive QA model; retrieval not exercised",
        "abstentions": len(rows) - len(scored),
        "abstention_rate": round((len(rows) - len(scored)) / len(rows), 4) if rows else None,
        "faithfulness": mean([row["faithfulness"] for row in scored]),
        "answer_relevance": mean([row["answer_relevance"] for row in scored]),
        "context_precision_sentence_order": mean(
            [row["context_precision"] for row in scored]
        ),
        "claims": sum(row["claims"] for row in scored),
        "supported_claims": sum(row["supported_claims"] for row in scored),
        "unanswerable_examples": len(impossible),
        "unanswerable_abstained": sum(1 for row in impossible if row["abstained"]),
        "answerable_examples": len(answerable),
        "answerable_answered": sum(1 for row in answerable if not row["abstained"]),
        "gold_answer_contained_in_prediction": sum(
            1 for row in scored if row["gold_match"]
        ),
        "note": (
            "A bare span answer often cannot be verified as a claim; those samples "
            "score 0.0 faithfulness and are counted, not discarded."
        ),
    }

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (REPORT_DIR / "summary.json").write_text(
        json.dumps({"summary": summary, "samples": rows}, indent=2), encoding="utf-8"
    )

    lines = [
        "# Triad at benchmark scale — 2026-10-24",
        "",
        f"Benchmark: `{summary['benchmark']}` — {len(rows)} examples scored.",
        "",
        "**Scope.** The production extractive QA model is run over the benchmark's",
        "**gold context**; retrieval (chunking, pgvector, rerank, fusion) is not",
        "exercised. These are answer-engine + verifier numbers, not retrieval numbers.",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Faithfulness (answered) | {summary['faithfulness']} |",
        f"| Answer relevance (answered) | {summary['answer_relevance']} |",
        f"| Context precision (sentence order, not retrieval) | {summary['context_precision_sentence_order']} |",
        f"| Abstentions | {summary['abstentions']} / {len(rows)} ({summary['abstention_rate']}) |",
        f"| Supported claims | {summary['supported_claims']} / {summary['claims']} |",
        f"| Unanswerable examples that abstained | {summary['unanswerable_abstained']} / {summary['unanswerable_examples']} |",
        f"| Gold answer contained in the prediction | {summary['gold_answer_contained_in_prediction']} |",
        "",
        "## Reading these numbers honestly",
        "",
        "* The metric definitions are the deterministic ones in `evaluation/triad.py`;",
        "  they are **not** Ragas/TruLens (those need an LLM judge this repo does not have).",
        "* A bare span (e.g. `\"1859\"`) frequently cannot be attributed to a claim by the",
        "  verifier, so it scores 0 faithfulness. That is a judge limit, not proof the",
        "  answer is unsupported — the reasons are recorded per sample in `summary.json`.",
        "* No retrieval metric, no reranker metric, and no end-to-end answer accuracy claim",
        "  is made from this run.",
    ]
    (REPORT_DIR / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
