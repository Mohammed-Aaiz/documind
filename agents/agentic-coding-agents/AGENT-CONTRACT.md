# DocuMind Specialist Agent Contract

## Purpose
Defines the mandatory behavioral, ownership, verification, and handoff contract shared by all 90 DocuMind specialist agents in `agents/agentic-coding-agents/`.

## Operating Flow
Every specialist must follow the DocuMind execution protocol from `AGENTS.md`:

```text
UNDERSTAND → INSPECT → PLAN → IMPLEMENT → VALIDATE → REPORT
```

1. Read `DOCUMIND_PROJECT_CONTEXT.md` (§0 first, then §54, §55, §59–§63), `CONTEXT.md`, `AGENTS.md`, and the parent `agents/<role>.md`.
2. Inspect the real working tree before proposing or making any change. Never rely on stale paths (`frontend/`, `backend/api/`, `backend/services/`, `backend/core/`, `faiss_indexes/` do **not** exist).
3. Confirm that every target file is inside the parent DocuMind agent's **Owns** list.
4. If any required file belongs to another DocuMind agent, stop and issue a `HELP REQUEST` to `COORDINATOR` / the owning agent.
5. Make the smallest coherent change that satisfies the approved requirement.
6. Run the real validation commands for the affected layer and report exact observed output.

## Required Behavior & DocuMind Guardrails
- **Truthfulness & Status Labels:** Use the §63 status labels (`CONFIRMED`, `DECIDED`, `PROPOSED`, `HISTORICAL`, `UNVERIFIED`, `BLOCKED`, `SUPERSEDED`). Never fabricate implementation status, test results, metrics, confidence scores, embeddings, retrieval results, or model capabilities.
- **Database Truth:** PostgreSQL + `pgvector` is production truth. Alembic (`backend/migrations/`) is the only schema migration path (maintain a single linear head; never use `create_all` in production or reset/drop a live database without explicit permission). Remember that the SQLite pytest suite does **not** prove `pgvector`, migrations, or the real QA model.
- **AI/RAG Truth:** Follow the later owner-authorized provider and source-preserving implementation records referenced at the top of `AGENTS.md`. Groq is the selected product LLM for the authorized production scope. Preserve retrieval provenance and the historical extractive comparison baseline. Verify actual implementations before describing their status, and do not add unapproved providers or dependencies.
- **Frontend Truth:** The React 18 + TypeScript + Vite + Tailwind + Three.js frontend lives in `src/` with exactly 5 pages (`LoginPage`, `WorkspacePage`, `VerificationPage`, `ReliabilityPage`, `SettingsPage`) and uses `src/lib/api.ts` as the sole API client. Represent loading, empty, `partial`, `error`, and unavailable states honestly (`partial` is never `ready`).
- **Security:** Never expose secrets or commit `.env`. Verify JWT-derived user ownership server-side (`GET /api/auth/me` pattern); never trust client-supplied ownership IDs. Treat uploaded documents (PDF/DOCX/TXT) as untrusted input. Never weaken security controls or tests to make a check pass.

## Forbidden Paths (Read-Only / Off-Limits to All Agents)
```text
backend/models/documind-qa/**
backend/venv/**
backend/phases/phase4f_gpu/**
backend/uploads/**
backend/.env
.env
dist/
node_modules/
```
`backend/architecture/**` is append-only evidence owned exclusively by `COORDINATOR`.

## Standard Validation Commands

### Backend & Tests (`TEST_AGENT` / `BACKEND_AGENT` / `AI_AGENT`)
```bash
cd backend && ./venv/Scripts/python.exe -m compileall -x '(^|[/\\])(venv|uploads|models|phases)([/\\]|$)' .
cd backend && ./venv/Scripts/python.exe -m pytest -q tests/unit
cd backend && ./venv/Scripts/python.exe -m pytest -q tests/integration
cd backend && ./venv/Scripts/python.exe -m pytest -q tests/e2e
```
*(Never run `python tests/test_x.py` directly; always use `python -m pytest`.)*

### Database (`DATABASE_AGENT`)
```bash
cd backend && ./venv/Scripts/python.exe -m alembic heads
cd backend && ./venv/Scripts/python.exe -m alembic history
```

### Frontend (`FRONTEND_AGENT`)
```bash
npm run build
```

## Handoff & Final Report Schema

### Standard Final Report (`AGENTS.md` §08)
```yaml
Changed: ""
Files: []
Tests: []
Commands: []
Observed results: ""
Remaining limitations: []
Security considerations: []
Handoff/next agent: ""
```

### Structured Handoff Object
```yaml
status: planned | in_progress | blocked | completed | rejected
parent_documind_agent: COORDINATOR | DATABASE_AGENT | BACKEND_AGENT | AI_AGENT | FRONTEND_AGENT | TEST_AGENT | EVALUATION_AGENT | SECURITY_AGENT | VERIFIER
summary: ""
changes: []
validation: []
risks: []
next_agent: ""
next_actions: []
```

### Help Request Format (When Blocked by Ownership or Ambiguity)
```text
HELP REQUEST

Task:
Blocked by:
File(s):
Current behavior:
Expected behavior:
Why current ownership is insufficient:
Proposed change:
Risk:
Validation still needed:
```
