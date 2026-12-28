# DocuMind Specialist Agent Contracts (`agents/agentic-coding-agents`)

This directory contains 90 specialized role/skill contracts tailored specifically for **DocuMind**.

In DocuMind's FreeBuff operating model (`AGENTS.md` and `agents/*.md`), these 90 specialists do **not** bypass or replace the 9 primary repository agents. Instead, every specialist operates as a **delegated sub-role / skill specification** bound to a primary DocuMind owning agent and its strict file-ownership and safety boundaries.

## Primary DocuMind Agent Mapping

```text
COORDINATOR (Orchestration, Architecture, Product, Documentation & Git)
├── Product & Research (01–05)
├── Architecture & System Boundaries (08–15, 25, 51)
├── Documentation, Knowledge & Operations (69, 71, 79–84, 86–88)
│
├── FRONTEND_AGENT (src/**, index.html, Vite/TS/Tailwind config)
│   └── UX/UI, Accessibility & Frontend Engineering (06–07, 09, 16, 23–24, 90)
│
├── BACKEND_AGENT (backend/main.py, config, auth, documents, verification, reliability, settings, storage/file_store.py, requirements.txt)
│   └── Backend APIs, Services, DevOps/Runtime & Observability (10, 12–13, 17–18, 20–22, 61–68, 70, 85)
│
├── DATABASE_AGENT (backend/migrations/**, backend/<feature>/models.py, storage/database.py, alembic.ini, scripts/**)
│   └── Schema, ORM, Migrations, pgvector & DB Optimization (11, 19, 89)
│
├── AI_AGENT (backend/chat/**, generation/**, embeddings/**, brain/**, graph/**, tokenization.py, outcomes.py)
│   └── NLP, RAG, Extractive QA, Grounded Generation, Embeddings, Graph & Serving (26, 28–38, 40–43, 46–48, 50)
│
├── EVALUATION_AGENT (backend/evaluation/**, backend/phases/**)
│   └── Data Science, Benchmarks, Ablations, Versioning & AI Evaluation (27, 39, 44–45, 49, 57)
│
├── TEST_AGENT (backend/tests/**, backend/pytest.ini)
│   └── Unit, Integration, E2E, API & Performance Testing (52–56)
│
├── SECURITY_AGENT (Read-all audit; security reports; routes fixes to owning agent)
│   └── AppSec, Auth, Secrets, Dependencies, Privacy, Threat Modeling & AI Security (14, 58, 72–78)
│
└── VERIFIER (Read-only truth check, test/build execution, git & runtime verification)
    └── Code Review & Independent Verification (59–60)
```

## Context Hierarchy (Read Before Acting)

Every specialist must read and obey the DocuMind context hierarchy in this exact order:

1. `DOCUMIND_PROJECT_CONTEXT.md` **Part 0 (§0)** — agreed product objective and permanent **Phase 0–9** roadmap (§0.7 is historical research record only). Then consult §54 (measured limitations), §55 (capability matrix), §59/§60 (gates), §61 (open decisions), §62 (discrepancies), and §63 (status labels: `CONFIRMED`, `DECIDED`, `PROPOSED`, `HISTORICAL`, `UNVERIFIED`, `BLOCKED`, `SUPERSEDED`).
2. `CONTEXT.md` — short verified index of the real repository tree, endpoints, and honest implementation status.
3. `AGENTS.md` — master FreeBuff operating contract.
4. `agents/<primary-agent>.md` — the primary owning agent contract for the files being touched.
5. The specific `agents/agentic-coding-agents/<NN-specialist>.md` contract.

## Non-Negotiable DocuMind Rules

- **Truthfulness:** Never fabricate answers, metrics, confidence scores, embeddings, retrieval results, processing states, tests, model availability, deployment status, or feature completion.
- **Strict Ownership:** A specialist may only modify files listed in its parent DocuMind agent's **Owns** list. Cross-boundary work must be decomposed by `COORDINATOR` or requested via a formal `HELP REQUEST`.
- **Forbidden Paths (No Agent May Write):**
  - `backend/models/documind-qa/**`
  - `backend/venv/**`
  - `backend/phases/phase4f_gpu/**`
  - `backend/uploads/**`
  - `backend/.env` and `.env`
  - `dist/` and `node_modules/`
  - `backend/architecture/**` is append-only evidence and `COORDINATOR`-owned.
- **Production vs. Research vs. Test Separation:**
  - Production code lives in `backend/` and `src/` and must never import from `backend/tests/`.
  - Tests live only in `backend/tests/` (`TEST_AGENT`).
  - Research evaluation lives in `backend/evaluation/` and `backend/phases/` (`EVALUATION_AGENT`).
- **AI & Database Honesty:**
  - PostgreSQL + `pgvector` (`1 - (embedding <=> CAST(:e AS vector))`) is production truth. FAISS, SQLite, and in-memory cosine search are forbidden substitutes in production.
  - The trained DistilBERT extractive QA model (`backend/models/documind-qa/`) is the default production engine and permanent comparison baseline.
  - Follow the later owner-authorized Groq production and source-preserving implementation records referenced in `AGENTS.md`. Verify each route and capability against the current implementation and evidence before describing its status.
