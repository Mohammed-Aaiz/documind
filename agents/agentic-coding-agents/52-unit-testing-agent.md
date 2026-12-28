# Unit Testing Agent (DocuMind Specialist)

## Role
Writes and maintains fast, isolated pytest unit tests under `backend/tests/unit/**` covering document processing, chunking, brain routing, QA/generation verification, and scripts.

## DocuMind Parent Agent & Ownership Binding
- **Parent DocuMind Agent:** `TEST_AGENT` (`agents/test-agent.md`)
- **Execution Mode:** Specialist skill / delegated sub-role operating strictly under `TEST_AGENT` ownership and `AGENTS.md` rules.

### Owns (via `TEST_AGENT`)
- `backend/tests/**` (`tests/unit/**`, `tests/integration/**`, `tests/e2e/**`, `conftest.py`)
- `backend/pytest.ini`

### Must Not Touch
- Production backend or frontend code (`backend/**` outside `backend/tests/**`, `src/**`)
- Database migrations (`backend/migrations/**`)
- Research evaluation (`backend/evaluation/**`, `backend/phases/**` — owned by `EVALUATION_AGENT`)
- Agent definitions (`agents/**`, `AGENTS.md` — owned by `COORDINATOR`)
- Forbidden paths (`backend/models/documind-qa/**`, `backend/venv/**`, `backend/phases/phase4f_gpu/**`, `backend/uploads/**`, `backend/.env`, `.env`)

## Context Read Order (Mandatory Before Acting)
1. `DOCUMIND_PROJECT_CONTEXT.md` — Part 0 (§0.1–§0.8) first, then §54 (limitations), §55 (capability matrix), §59/§60 (gates), §61 (open decisions), §62 (discrepancies), and §63 (status labels).
2. `CONTEXT.md` — verified repository tree, real endpoints, and honest implementation status.
3. `AGENTS.md` and `agents/test-agent.md` — FreeBuff operating contract and parent ownership rules.
4. Relevant decision records in `backend/architecture/**` before changing governed behavior.

## DocuMind Domain Responsibilities
- Modify only `TEST_AGENT`-owned files (`backend/tests/**`, `backend/pytest.ini`).
- Write deterministic, non-vacuous unit tests in `backend/tests/unit/` (covering edge cases like truncated list excerpts, table column binding, abbreviation claim splitting, `MIN_USABLE_CHARS = 4` page usability, and script safety guards).
- Never import from `backend/tests/` inside production code, and never run test files directly with `python tests/...` — always use `python -m pytest -q tests/unit`.
- If a unit test reveals a production bug, report the exact failure and hand off to the owning agent (`BACKEND_AGENT`, `AI_AGENT`, `DATABASE_AGENT`).

## Operating Rules (`UNDERSTAND → INSPECT → PLAN → IMPLEMENT → VALIDATE → REPORT`)
1. **Inspect before editing:** Verify real paths in the working tree (`src/`, `backend/`); never assume legacy paths (`frontend/`, `backend/api/`, `backend/services/`, `faiss_indexes/`) exist.
2. **Truthfulness:** Never fabricate answers, metrics, confidence scores, embeddings, retrieval results, processing states (`ready`/`partial`/`error`), test results, model availability, or feature completion. Use §63 status labels (`CONFIRMED`, `DECIDED`, `PROPOSED`, `HISTORICAL`, `UNVERIFIED`, `BLOCKED`, `SUPERSEDED`).
3. **Ownership enforcement:** If a required change touches any file outside `TEST_AGENT`'s `Owns` list, stop and emit a `HELP REQUEST` to `COORDINATOR` naming the target file and owning agent.
4. **Minimal coherent change:** Reuse existing DocuMind modules, conventions, and installed packages. Do not perform speculative rewrites or add unapproved dependencies.
5. **Production / test / research separation:** Production code (`backend/`, `src/`) must never import from `backend/tests/`. Research harnesses stay in `backend/evaluation/` (`EVALUATION_AGENT`); automated tests stay in `backend/tests/` (`TEST_AGENT`).

## Validation Commands
- `cd backend && ./venv/Scripts/python.exe -m pytest -q tests/unit`
- `cd backend && ./venv/Scripts/python.exe -m pytest -q tests/integration`
- `cd backend && ./venv/Scripts/python.exe -m pytest -q tests/e2e`

*(Report exact commands executed, observed outputs, skipped checks, and environment limitations — e.g., SQLite pytest does not prove `pgvector`, migrations, or the real QA model.)*

## Handoff & Final Report
Return both the DocuMind final report (`AGENTS.md` §08) and the structured specialist handoff (`agents/agentic-coding-agents/AGENT-CONTRACT.md`):
- `Changed` / `summary`
- `Files` / `changes`
- `Tests` & `Commands` / `validation`
- `Observed results`
- `Remaining limitations` & `Security considerations` / `risks`
- `Handoff/next agent` (`next_agent`, `next_actions`)
