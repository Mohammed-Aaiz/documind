# Ragas study — work in progress

This directory is an isolated research area. It does not alter production, the
previous benchmark or existing user documents. **It is not a completed Ragas
framework or a 20-document evaluation.**

## Current evidence

- `prepare.py` validates source quotations and hashes in the existing draft pilot,
  cross-checks historical capture question text, and exports reviewer CSV and JSON.
  The source is one OpenStax physics bundle, not 20 documents. The 20 questions
  and references are AI-assisted drafts pending independent subject review.
- The preflight validated 45 evidence spans and matched 140 historic retrieval
  records. `results/pilot_preflight_v2_20261202/` contains the output. Historical
  retrievals are from seven controlled compositions in November; they are not
  current production outputs, and no answer was generated in that capture.
- `replay.py` calls the **current** `generation.source_answers.assemble_source_answer`
  on historical canonical excerpts for two retrieval variants. Its synthetic
  excerpt IDs, missing original metadata, changed index/code and absent live
  retrieval mean it is a component diagnostic, not an end-to-end comparison.
  `results/replay_20261202.json` records six replayed cases. No conclusion about
  actual user-facing abstention follows from the unanswerable replay: it calls
  the assembler, not the surrounding orchestration and abstention logic.
- Existing `evaluation.research_retrieval self-check` passed for seven synthetic
  adapter configurations. It does not execute a neural model, database, or
  research-quality experiment.
- `score.py` is a **prototype** for local Ragas scoring. One L1/dense replay
  case was run with only the first historical excerpt passed to the metrics;
  that is a truncated diagnostic input, not necessarily all evidence used by
  the assembler. Context precision and recall returned values, while faithfulness,
  answer relevancy and correctness failed structured-output validation. See
  `results/ragas_pilot_20261202/`. The local judge is not calibrated and no score
  from this single draft case is a publication result. Embedding capability,
  exact evidence capture, and full end-to-end integration remain unverified.

## Installation and resource state

A separate Python 3.11 venv was created at
`C:/Users/moham/.codex/documind-ragas-venv`. The first full installation was
interrupted when free system-drive space fell from about 5.7 GiB to about 1.5 GiB.
After unloading the local model, space recovered and installation completed.
`import ragas` reported 0.4.4 and `pip check` passed. Installed versions are
recorded in `requirements.lock.txt` (a pip freeze, not a hash-verified lock).
One earlier download timed out and another wheel was invalid. These failures do
not establish that a clean installation from the lock will succeed elsewhere.

The host has 15.7 GiB RAM and an RTX 3050 laptop GPU with 4 GiB VRAM. The local
Ollama service reported `llama3.2:3b` Q4_K_M. Its Ragas pilot produced invalid
structured output for three answer metrics, so judge reliability is insufficient.
No paid API was called in this study. DocuMind's configured production router
may use hosted Groq, so local evaluation must explicitly enforce the user's
no-paid-service constraint before invoking it.

## Reproducing the checks already run

From `backend/` with the existing backend Python environment:

```powershell
venv/Scripts/python.exe -m evaluation.research_retrieval self-check
venv/Scripts/python.exe -m evaluation.ragas_study.prepare --output evaluation/ragas_study/results/NEW_PREFLIGHT
venv/Scripts/python.exe -m evaluation.ragas_study.replay --capture evaluation/pilot_live/seven_systems_worktree_retry_20261105.json.gz --dataset evaluation/pilot_v1/dataset.json --output evaluation/ragas_study/results/NEW_REPLAY.json --question L1 --question M1 --question U1 --system dense --system documind_full
```

Outputs use exclusive creation; choose new paths. Do not interpret replay
assembly timing as request latency, retrieval latency, or ingestion time.

## Planned methodology and outstanding work

1. Test a reliable local structured-output judge and embedding adapters, with
   adequate disk headroom. Test clean installation and hash-lock dependencies. Record failures,
   model digests, prompts, context limits, retries and package hashes.
2. Obtain or identify 20 rights-cleared documents and create 100 independently
   checked factual, reasoning, summary, cross-section and unanswerable items.
   Freeze source hashes, references, offsets, corpus boundaries and document-level
   splits. Existing draft annotations must not be presented as gold.
3. Provide an isolated, properly privileged PostgreSQL/pgvector service and
   dedicated corpus; capture the current actual pipeline, all supplied contexts,
   provenance, stage timings, processing start-to-ready, and failures. Verify the
   capture matches the user's current dirty working tree. Preserve original
   documents and enforce no unauthorized external calls.
4. Compare an explicitly defined fixed-chunk dense baseline and controlled
   ablations on the same corpus/questions/budgets. Separate an end-to-end
   comparison from common-answer-strategy retrieval comparisons. Test reranker on
   the same candidate pool. Record unavailable controls as blocked.
5. Implement and validate Ragas faithfulness, answer relevance, context precision,
   context recall and answer correctness. For checkable claims, the proposed
   unsupported-claim rate is unsupported divided by total assessed claims; it is
   a fallible judge-based proxy, undefined for zero claims. Evaluate unanswerable
   abstention separately and never replace failure or missing data with zero.
6. Add RER/ECT1000 only with validated evidence units and token accounting; NHRS
   needs independent human grading. Export per-item and aggregate CSV/JSON,
   confidence intervals where justified, figures, and IEEE tables with denominators.
   Currently no graphs or claimable comparisons have been produced.

This study is separate from, and does not supersede, the project's proposed
360-question research protocol or historical reports.
