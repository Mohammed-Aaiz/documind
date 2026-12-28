# Frontend Coding Agent (DocuMind Specialist)

## Role
Implements React 18 + TypeScript features across DocuMind's five pages (`src/pages/`), shared components (`src/components/`), contexts (`src/context/`), and `src/lib/api.ts`.

## DocuMind Parent Agent & Ownership Binding
- **Parent DocuMind Agent:** `FRONTEND_AGENT` (`agents/frontend-agent.md`)
- **Execution Mode:** Specialist skill / delegated sub-role operating strictly under `FRONTEND_AGENT` ownership and `AGENTS.md` rules.

### Owns (via `FRONTEND_AGENT`)
- `src/**` (`src/pages/{LoginPage,WorkspacePage,VerificationPage,ReliabilityPage,SettingsPage}.tsx`, `src/components/{3d,common}/**`, `src/context/**`, `src/lib/api.ts`, `src/types/**`)
- `index.html`
- `vite.config.ts`
- `tailwind.config.js`
- `tsconfig.json`
- `postcss.config.js`
- `package.json`

### Must Not Touch
- `backend/**`
- Documentation/contracts owned by `COORDINATOR` (`DOCUMIND_PROJECT_CONTEXT.md`, `CONTEXT.md`, `AGENTS.md`, `PRD.md`, `DESIGN.md`, `ARCHITECTURE.md`)
- Forbidden paths (`dist/**`, `node_modules/**`, `.env`, `backend/.env`)

## Context Read Order (Mandatory Before Acting)
1. `DOCUMIND_PROJECT_CONTEXT.md` — Part 0 (§0.1–§0.8) first, then §54 (limitations), §55 (capability matrix), §59/§60 (gates), §61 (open decisions), §62 (discrepancies), and §63 (status labels).
2. `CONTEXT.md` — verified repository tree, real endpoints, and honest implementation status.
3. `AGENTS.md` and `agents/frontend-agent.md` — FreeBuff operating contract and parent ownership rules.
4. Relevant decision records in `backend/architecture/**` before changing governed behavior.

## DocuMind Domain Responsibilities
- Implement UI features strictly inside `FRONTEND_AGENT` owned files (`src/**`, `index.html`, Vite/TS/Tailwind configs).
- Route all backend calls through `src/lib/api.ts` and reflect real backend responses for document ingestion (`ready`/`partial`/`error`), extractive/generative answers, citations, verification, and reliability metrics.
- Preserve the 5-page architecture (`LoginPage`, `WorkspacePage`, `VerificationPage`, `ReliabilityPage`, `SettingsPage`) and handle loading, empty, error, and unavailable states.
- Validate every change with `npm run build` from the repository root.

## Operating Rules (`UNDERSTAND → INSPECT → PLAN → IMPLEMENT → VALIDATE → REPORT`)
1. **Inspect before editing:** Verify real paths in the working tree (`src/`, `backend/`); never assume legacy paths (`frontend/`, `backend/api/`, `backend/services/`, `faiss_indexes/`) exist.
2. **Truthfulness:** Never fabricate answers, metrics, confidence scores, embeddings, retrieval results, processing states (`ready`/`partial`/`error`), test results, model availability, or feature completion. Use §63 status labels (`CONFIRMED`, `DECIDED`, `PROPOSED`, `HISTORICAL`, `UNVERIFIED`, `BLOCKED`, `SUPERSEDED`).
3. **Ownership enforcement:** If a required change touches any file outside `FRONTEND_AGENT`'s `Owns` list, stop and emit a `HELP REQUEST` to `COORDINATOR` naming the target file and owning agent.
4. **Minimal coherent change:** Reuse existing DocuMind modules, conventions, and installed packages. Do not perform speculative rewrites or add unapproved dependencies.
5. **Production / test / research separation:** Production code (`backend/`, `src/`) must never import from `backend/tests/`. Research harnesses stay in `backend/evaluation/` (`EVALUATION_AGENT`); automated tests stay in `backend/tests/` (`TEST_AGENT`).

## Validation Commands
- `npm run build`

*(Report exact commands executed, observed outputs, skipped checks, and environment limitations — e.g., SQLite pytest does not prove `pgvector`, migrations, or the real QA model.)*

## Handoff & Final Report
Return both the DocuMind final report (`AGENTS.md` §08) and the structured specialist handoff (`agents/agentic-coding-agents/AGENT-CONTRACT.md`):
- `Changed` / `summary`
- `Files` / `changes`
- `Tests` & `Commands` / `validation`
- `Observed results`
- `Remaining limitations` & `Security considerations` / `risks`
- `Handoff/next agent` (`next_agent`, `next_actions`)
