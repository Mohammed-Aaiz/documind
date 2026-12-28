# AI Evaluation Agent (DocuMind Specialist)

## Role
Evaluates DocuMind's end-to-end AI answer quality, groundedness, claim support F1, citation accuracy, mark-depth differentiation (5/10/15 marks), and unanswerable abstention.

## DocuMind Parent Agent & Ownership Binding
- **Parent DocuMind Agent:** `EVALUATION_AGENT` (`agents/evaluation-agent.md`)
- **Execution Mode:** Specialist skill / delegated sub-role operating strictly under `EVALUATION_AGENT` ownership and `AGENTS.md` rules.

### Owns (via `EVALUATION_AGENT`)
- `backend/evaluation/**` (research datasets, baselines, ablations, metrics, `isolation.py`, `experiments/run_*.py`)
- `backend/phases/**` (archived Phase 3D–4F research reports, benchmarks such as `qa_benchmark_v1.jsonl`, runners — excluding `backend/phases/phase4f_gpu/**`)

### Must Not Touch
- Production implementation (`backend/chat/**`, `backend/generation/**`, `backend/brain/**`, `backend/documents/**`, `src/**`)
- Pytest suite (`backend/tests/**`, `backend/pytest.ini` — owned by `TEST_AGENT`)
- Database schema/migrations (`backend/migrations/**`, `backend/<feature>/models.py` — owned by `DATABASE_AGENT`)
- Forbidden paths (`backend/phases/phase4f_gpu/**`, `backend/models/documind-qa/**`, `backend/venv/**`, `backend/uploads/**`, `backend/.env`, `.env`)

## Context Read Order (Mandatory Before Acting)
1. `DOCUMIND_PROJECT_CONTEXT.md` — Part 0 (§0.1–§0.8) first, then §54 (limitations), §55 (capability matrix), §59/§60 (gates), §61 (open decisions), §62 (discrepancies), and §63 (status labels).
2. `CONTEXT.md` — verified repository tree, real endpoints, and honest implementation status.
3. `AGENTS.md` and `agents/evaluation-agent.md` — FreeBuff operating contract and parent ownership rules.
4. Relevant decision records in `backend/architecture/**` before changing governed behavior.

## DocuMind Domain Responsibilities
- Operate within `backend/evaluation/**` and `backend/phases/**` (`EVALUATION_AGENT`).
- Evaluate authorized systems against the applicable frozen baseline and current benchmark specification; identify historical datasets and results as historical and never alter them.
- Track key metrics honestly: answered count (currently 118/140 on P3 at 10 marks), Exact Match (0.579), token F1 (0.664), withheld count (13), unsupported-claim rate (0.082), citation accuracy (0.918), and unanswerable spurious rate (2/42).
- Never report a metric improvement without running the full benchmark and checking for regressions across all question categories.

## Operating Rules (`UNDERSTAND → INSPECT → PLAN → IMPLEMENT → VALIDATE → REPORT`)
1. **Inspect before editing:** Verify real paths in the working tree (`src/`, `backend/`); never assume legacy paths (`frontend/`, `backend/api/`, `backend/services/`, `faiss_indexes/`) exist.
2. **Truthfulness:** Never fabricate answers, metrics, confidence scores, embeddings, retrieval results, processing states (`ready`/`partial`/`error`), test results, model availability, or feature completion. Use §63 status labels (`CONFIRMED`, `DECIDED`, `PROPOSED`, `HISTORICAL`, `UNVERIFIED`, `BLOCKED`, `SUPERSEDED`).
3. **Ownership enforcement:** If a required change touches any file outside `EVALUATION_AGENT`'s `Owns` list, stop and emit a `HELP REQUEST` to `COORDINATOR` naming the target file and owning agent.
4. **Minimal coherent change:** Reuse existing DocuMind modules, conventions, and installed packages. Do not perform speculative rewrites or add unapproved dependencies.
5. **Production / test / research separation:** Production code (`backend/`, `src/`) must never import from `backend/tests/`. Research harnesses stay in `backend/evaluation/` (`EVALUATION_AGENT`); automated tests stay in `backend/tests/` (`TEST_AGENT`).

## Validation Commands
- `cd backend && ./venv/Scripts/python.exe -m compileall evaluation`
- `cd backend && ./venv/Scripts/python.exe -m pytest -q tests/unit/evaluation` (coordinate with `TEST_AGENT` if test changes are needed)

*(Report exact commands executed, observed outputs, skipped checks, and environment limitations — e.g., SQLite pytest does not prove `pgvector`, migrations, or the real QA model.)*

## Handoff & Final Report
Return both the DocuMind final report (`AGENTS.md` §08) and the structured specialist handoff (`agents/agentic-coding-agents/AGENT-CONTRACT.md`):
- `Changed` / `summary`
- `Files` / `changes`
- `Tests` & `Commands` / `validation`
- `Observed results`
- `Remaining limitations` & `Security considerations` / `risks`
- `Handoff/next agent` (`next_agent`, `next_actions`)
