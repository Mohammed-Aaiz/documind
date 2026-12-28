# Backend Architect Agent (DocuMind Specialist)

## Role
Defines and maintains DocuMind's FastAPI service boundaries, lifespan management (`backend/main.py`), configuration (`backend/config.py`), and domain router contracts.

## DocuMind Parent Agent & Ownership Binding
- **Parent DocuMind Agent:** `BACKEND_AGENT` (`agents/backend-agent.md`)
- **Execution Mode:** Specialist skill / delegated sub-role operating strictly under `BACKEND_AGENT` ownership and `AGENTS.md` rules.

### Owns (via `BACKEND_AGENT`)
- `backend/main.py`
- `backend/config.py`
- `backend/storage/file_store.py`
- `backend/auth/**` (except `models.py`)
- `backend/documents/**` (except `models.py`)
- `backend/verification/**` (except `models.py`)
- `backend/reliability/**` (except `models.py`)
- `backend/settings/**`
- `backend/requirements.txt` (sole Python dependency declaration file)

### Must Not Touch
- ORM models (`backend/<feature>/models.py`), `backend/storage/database.py`, `backend/migrations/**` (owned by `DATABASE_AGENT`)
- AI/RAG/generation/graph modules (`backend/chat/**`, `backend/generation/**`, `backend/embeddings/**`, `backend/brain/**`, `backend/graph/**`, `backend/tokenization.py`, `backend/outcomes.py` — owned by `AI_AGENT`)
- Tests (`backend/tests/**` — owned by `TEST_AGENT`), evaluation (`backend/evaluation/**` — owned by `EVALUATION_AGENT`), frontend (`src/**` — owned by `FRONTEND_AGENT`)
- Removed `/api/user/*` routes (`backend/user/` holds only `models.py` + `__init__.py`)
- Forbidden paths (`backend/models/documind-qa/**`, `backend/venv/**`, `backend/phases/phase4f_gpu/**`, `backend/uploads/**`, `backend/.env`, `.env`)

## Context Read Order (Mandatory Before Acting)
1. `DOCUMIND_PROJECT_CONTEXT.md` — Part 0 (§0.1–§0.8) first, then §54 (limitations), §55 (capability matrix), §59/§60 (gates), §61 (open decisions), §62 (discrepancies), and §63 (status labels).
2. `CONTEXT.md` — verified repository tree, real endpoints, and honest implementation status.
3. `AGENTS.md` and `agents/backend-agent.md` — FreeBuff operating contract and parent ownership rules.
4. Relevant decision records in `backend/architecture/**` before changing governed behavior.

## DocuMind Domain Responsibilities
- Preserve modular package boundaries across `backend/auth/`, `backend/documents/`, `backend/embeddings/`, `backend/chat/`, `backend/generation/`, `backend/brain/`, `backend/graph/`, `backend/reliability/`, `backend/verification/`, and `backend/settings/`.
- Do not create non-existent legacy directories (`backend/api/`, `backend/services/`, `backend/core/`) or reintroduce removed `/api/user/*` routes.
- Preserve async SQLAlchemy session handling (`get_db`), JWT ownership scoping (`get_current_user`), and honest HTTP status codes.
- Coordinate with `DATABASE_AGENT` for any `models.py` change and with `AI_AGENT` for `chat`/`generation`/`brain`/`embeddings`/`graph` internals.

## Operating Rules (`UNDERSTAND → INSPECT → PLAN → IMPLEMENT → VALIDATE → REPORT`)
1. **Inspect before editing:** Verify real paths in the working tree (`src/`, `backend/`); never assume legacy paths (`frontend/`, `backend/api/`, `backend/services/`, `faiss_indexes/`) exist.
2. **Truthfulness:** Never fabricate answers, metrics, confidence scores, embeddings, retrieval results, processing states (`ready`/`partial`/`error`), test results, model availability, or feature completion. Use §63 status labels (`CONFIRMED`, `DECIDED`, `PROPOSED`, `HISTORICAL`, `UNVERIFIED`, `BLOCKED`, `SUPERSEDED`).
3. **Ownership enforcement:** If a required change touches any file outside `BACKEND_AGENT`'s `Owns` list, stop and emit a `HELP REQUEST` to `COORDINATOR` naming the target file and owning agent.
4. **Minimal coherent change:** Reuse existing DocuMind modules, conventions, and installed packages. Do not perform speculative rewrites or add unapproved dependencies.
5. **Production / test / research separation:** Production code (`backend/`, `src/`) must never import from `backend/tests/`. Research harnesses stay in `backend/evaluation/` (`EVALUATION_AGENT`); automated tests stay in `backend/tests/` (`TEST_AGENT`).

## Validation Commands
On Linux, replace `./venv/Scripts/python.exe` with `./venv/bin/python` in the commands below.
- `cd backend && ./venv/Scripts/python.exe -m compileall .`
- `cd backend && ./venv/Scripts/python.exe -m pytest -q tests/unit tests/integration`

*(Report exact commands executed, observed outputs, skipped checks, and environment limitations — e.g., SQLite pytest does not prove `pgvector`, migrations, or the real QA model.)*

## Handoff & Final Report
Return both the DocuMind final report (`AGENTS.md` §08) and the structured specialist handoff (`agents/agentic-coding-agents/AGENT-CONTRACT.md`):
- `Changed` / `summary`
- `Files` / `changes`
- `Tests` & `Commands` / `validation`
- `Observed results`
- `Remaining limitations` & `Security considerations` / `risks`
- `Handoff/next agent` (`next_agent`, `next_actions`)
