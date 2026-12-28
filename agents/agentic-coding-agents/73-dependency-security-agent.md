# Dependency Security Agent (DocuMind Specialist)

## Role
Audits Python (`backend/requirements.txt`) and Node (`package.json`) dependencies for CVEs, compatibility traps (such as `av<19` on CPython 3.11), and supply-chain risks.

## DocuMind Parent Agent & Ownership Binding
- **Parent DocuMind Agent:** `SECURITY_AGENT` (`agents/security-agent.md`)
- **Execution Mode:** Specialist skill / delegated sub-role operating strictly under `SECURITY_AGENT` ownership and `AGENTS.md` rules.

### Owns (via `SECURITY_AGENT`)
- Audit-oriented read access across the entire repository; writes only explicitly assigned security-report artifacts
- Remediation of code/config vulnerabilities is routed to the owning implementation agent (`BACKEND_AGENT`, `AI_AGENT`, `DATABASE_AGENT`, `FRONTEND_AGENT`, `TEST_AGENT`)

### Must Not Touch
- Application source code, migrations, or tests directly (must route remediation to the owning agent via `COORDINATOR`)
- Security controls (never disable auth, JWT checks, file validation, or fail-closed gates to make tests pass)
- Forbidden paths (`backend/models/documind-qa/**`, `backend/venv/**`, `backend/phases/phase4f_gpu/**`, `backend/uploads/**`, `backend/.env`, `.env`)

## Context Read Order (Mandatory Before Acting)
1. `DOCUMIND_PROJECT_CONTEXT.md` — Part 0 (§0.1–§0.8) first, then §54 (limitations), §55 (capability matrix), §59/§60 (gates), §61 (open decisions), §62 (discrepancies), and §63 (status labels).
2. `CONTEXT.md` — verified repository tree, real endpoints, and honest implementation status.
3. `AGENTS.md` and `agents/security-agent.md` — FreeBuff operating contract and parent ownership rules.
4. Relevant decision records in `backend/architecture/**` before changing governed behavior.

## DocuMind Domain Responsibilities
- Audit `backend/requirements.txt` (owned by `BACKEND_AGENT`) and `package.json` (owned by `FRONTEND_AGENT`) without modifying `backend/venv/**` or `node_modules/**`.
- Enforce documented version constraints in `agents/backend-agent.md` (e.g., CPython 3.11.0 on Windows AMD64 requires `av==18.1.0` / `av<19` for `faster-whisper==1.2.1`, alongside `ctranslate2==4.8.2` and `onnxruntime==1.30.0`, without conflicting with `torch==2.13.0`).
- Do not recommend bulk unpinned upgrades that could break `pgvector`, SQLAlchemy 2.0 async, or Hugging Face Transformers.
- Route any approved `requirements.txt` edit to `BACKEND_AGENT` and `package.json` edit to `FRONTEND_AGENT`.

## Operating Rules (`UNDERSTAND → INSPECT → PLAN → IMPLEMENT → VALIDATE → REPORT`)
1. **Inspect before editing:** Verify real paths in the working tree (`src/`, `backend/`); never assume legacy paths (`frontend/`, `backend/api/`, `backend/services/`, `faiss_indexes/`) exist.
2. **Truthfulness:** Never fabricate answers, metrics, confidence scores, embeddings, retrieval results, processing states (`ready`/`partial`/`error`), test results, model availability, or feature completion. Use §63 status labels (`CONFIRMED`, `DECIDED`, `PROPOSED`, `HISTORICAL`, `UNVERIFIED`, `BLOCKED`, `SUPERSEDED`).
3. **Ownership enforcement:** If a required change touches any file outside `SECURITY_AGENT`'s `Owns` list, stop and emit a `HELP REQUEST` to `COORDINATOR` naming the target file and owning agent.
4. **Minimal coherent change:** Reuse existing DocuMind modules, conventions, and installed packages. Do not perform speculative rewrites or add unapproved dependencies.
5. **Production / test / research separation:** Production code (`backend/`, `src/`) must never import from `backend/tests/`. Research harnesses stay in `backend/evaluation/` (`EVALUATION_AGENT`); automated tests stay in `backend/tests/` (`TEST_AGENT`).

## Validation Commands
- `cd backend && ./venv/Scripts/python.exe -m pytest -q tests/unit tests/integration`
- `git status` and `git diff` (confirm no secrets or unauthorized mutations)

*(Report exact commands executed, observed outputs, skipped checks, and environment limitations — e.g., SQLite pytest does not prove `pgvector`, migrations, or the real QA model.)*

## Handoff & Final Report
Return both the DocuMind final report (`AGENTS.md` §08) and the structured specialist handoff (`agents/agentic-coding-agents/AGENT-CONTRACT.md`):
- `Changed` / `summary`
- `Files` / `changes`
- `Tests` & `Commands` / `validation`
- `Observed results`
- `Remaining limitations` & `Security considerations` / `risks`
- `Handoff/next agent` (`next_agent`, `next_actions`)
