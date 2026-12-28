# Computer Vision Agent (DocuMind Specialist)

## Role
Maintains DocuMind's local ViT image classification pipeline (`backend/verification/`, `POST /api/verification/analyze`) and evaluates OCR/layout vision readiness within architectural gates.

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
- Maintain honest reporting for `POST /api/verification/analyze`: the local ViT model performs image classification and is **not** forensic proof of media authenticity or manipulation.
- Respect the current OCR status (`NOT IMPLEMENTED` in production): no OCR engine is installed in `backend/venv`; scanned PDFs without a text layer must return `status='error'` with `no_text_layer_ocr_disabled`.
- Do not install RapidOCR, Tesseract, or vision models into `backend/venv` or `backend/requirements.txt` without owner approval and §59 gate clearance.
- Validate changes in `backend/verification/` with `python -m pytest -q tests/unit tests/integration`.

## Operating Rules (`UNDERSTAND → INSPECT → PLAN → IMPLEMENT → VALIDATE → REPORT`)
1. **Inspect before editing:** Verify real paths in the working tree (`src/`, `backend/`); never assume legacy paths (`frontend/`, `backend/api/`, `backend/services/`, `faiss_indexes/`) exist.
2. **Truthfulness:** Never fabricate answers, metrics, confidence scores, embeddings, retrieval results, processing states (`ready`/`partial`/`error`), test results, model availability, or feature completion. Use §63 status labels (`CONFIRMED`, `DECIDED`, `PROPOSED`, `HISTORICAL`, `UNVERIFIED`, `BLOCKED`, `SUPERSEDED`).
3. **Ownership enforcement:** If a required change touches any file outside `BACKEND_AGENT`'s `Owns` list, stop and emit a `HELP REQUEST` to `COORDINATOR` naming the target file and owning agent.
4. **Minimal coherent change:** Reuse existing DocuMind modules, conventions, and installed packages. Do not perform speculative rewrites or add unapproved dependencies.
5. **Production / test / research separation:** Production code (`backend/`, `src/`) must never import from `backend/tests/`. Research harnesses stay in `backend/evaluation/` (`EVALUATION_AGENT`); automated tests stay in `backend/tests/` (`TEST_AGENT`).

## Validation Commands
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
