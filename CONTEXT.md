> **2026-11-18 integration completion:** Current implementation and verification are
> recorded in `backend/architecture/DOCUMIND_COMPLETION_2026-11-18.md`.
> Groq is the sole product LLM; original-source answers use source-span assembly.
> Older Ollama/DistilBERT default and graph-unimplemented statements below are
> historical for these superseded paths. Research effectiveness remains unconfirmed.
> **2026-11-12 owner-authorized implementation:** The owner explicitly requested
> implementation of the architecture-wide source-preserving redesign. This supersedes
> the prior documentation-only scope. Implementation scope and verification are in
> `backend/architecture/DOCUMIND_SOURCE_PRESERVING_IMPLEMENTATION_2026-11-12.md`.
> Historical benchmark results and unrelated data remain protected.

> **LATEST OWNER PRODUCT CLARIFICATION — 2026-11-11.** The desired answer
> direction is an architecture-wide redesign around source-preserving evidence
> assembly and an independently selectable
> simple-language presentation, with 5/10/15 marks controlling evidence depth.
> See `backend/architecture/DOCUMIND_SOURCE_PRESERVING_DIRECTION_2026-11-11.md`.
> This supersedes older product-objective descriptions of free-form generated
> answers, but does not change production behavior, benchmark protocols, or gates.
> Existing implementation and older measurements retain their actual status.

# DocuMind — CONTEXT (short orientation)

> **2026-10-27 rebuild in progress:** the current owner-approved direction is
> separate Student/Research workspaces and SQL chat histories, an Ollama default
> answer provider and explicitly configured Groq hosted provider. Consult
> `backend/architecture/DOCUMIND_WORKSPACE_REBUILD_2026-10-27.md` before relying on
> older default-engine or memory descriptions below. Implementation and live
> availability are separate; no local Ollama installation or running application
> service was observed during initial inspection. Historical measurements below
> do not establish the rebuilt system's performance.

This file is a **short, factual index** of the repository. It exists so an agent can
orient itself in a minute.

> **The authoritative long-form project context is
> [`DOCUMIND_PROJECT_CONTEXT.md`](./DOCUMIND_PROJECT_CONTEXT.md).** Read that file too
> before making any architectural change. This file must never contradict it; if they
> disagree, `DOCUMIND_PROJECT_CONTEXT.md` wins and this file is the one to fix.

Everything below is verified against the working tree. Do not restate these facts from
memory — re-check the files if a change is being planned.

---

> **CURRENT DIRECTION (2026-10-17).** The agreed product objective, the permanent
> implementation roadmap (**Phase 0–9**, with §57's Phase 0–7 numbering mapped by §0.4.1) and the
> research-to-implementation decision rule are in
> [`DOCUMIND_PROJECT_CONTEXT.md`](./DOCUMIND_PROJECT_CONTEXT.md) **Part 0 (§0)**. Read §0 first.
> **Nothing in Part 0 is authorization to implement anything**: §59 gates, §55 status and §61 open
> decisions still bind, and the architecture gate is **NOT OPEN**.
>
> **DIRECTION RESET (2026-10-09).** The lecturer feedback, capability matrix and the original
> Phase 0–7 roadmap remain preserved in **Part II (§50–§63)** and are extended — not replaced — by
> Part 0. **Historical research results** (populations P1/P2/P3, H1 metrics, F2/G/H1/H1-R/E0) are
> preserved in **§0.7** and are HISTORICAL, not current measurements.

---

## 1. What DocuMind is

A multimodal AI document-intelligence workspace. Pipeline:

```
UPLOAD → EXTRACT → CHUNK → EMBED → RETRIEVE → UNDERSTAND → ANSWER → EVIDENCE → RELIABILITY
```

**Non-negotiable rule: never fabricate functionality.** No fake answers, metrics,
confidence scores, retrieval results, embeddings, vector search, media verification or
processing states. If something is not implemented, keep it unavailable and say so
honestly.

## 2. Repository layout (real)

```
(repository root)/
├── src/                     # React + TypeScript + Vite frontend  (NOT "frontend/")
│   ├── pages/               # exactly 5 pages (see §4)
│   ├── components/{3d,common}
│   ├── context/
│   ├── lib/api.ts           # the ONLY backend API client
│   ├── types/
│   ├── App.tsx, main.tsx, index.css, vite-env.d.ts
├── backend/                 # FastAPI backend
│   ├── main.py              # app, CORS, lifespan (runs migrations), /api/health
│   ├── config.py            # Settings (pydantic-settings) + get_settings()
│   ├── tokenization.py      # exact token counting via the QA tokenizer
│   ├── outcomes.py          # Outcome enum + outcome_from_rag()
│   ├── storage/             # database.py (engine/Base/get_db) + file_store.py
│   ├── auth/                # routes.py, models.py, schemas.py, deps.py
│   ├── documents/           # routes, models, schemas, processing, chunking, validation
│   ├── embeddings/          # model.py (all-MiniLM-L6-v2), routes.py
│   ├── chat/                # qa_model.py (DocuMind DistilBERT), rag.py, routes.py, models.py
│   ├── generation/          # engine (Flan-T5), causal.py (opt-in instruct model), planning, verification, routes
│   ├── session/             # conversation memory: Redis list per (user, session) + reported fallback
│   ├── orchestration/       # LangGraph turn: history → resolve → retrieve → rerank → generate → remember
│   ├── conversation/        # /api/conversation/* (REST)
│   ├── voice_webrtc.py      # POST /api/voice/webrtc/offer + PiperAudioStreamTrack (duplex voice)
│   ├── voice_vad.py         # Silero VAD (ONNX Runtime CPU) — server-side turn end + barge-in
│   ├── brain/               # planner, executor, adapters, gate, classifier, response, types
│   ├── reliability/         # routes.py, models.py   (/api/reliability/last-query)
│   ├── verification/        # routes.py, models.py   (local ViT image classifier; not forensic proof)
│   ├── settings/            # routes.py              (/api/settings)
│   ├── user/                # models.py + __init__.py ONLY — /api/user/* routes REMOVED (404)
│   ├── migrations/          # alembic env.py + versions/000..010
│   ├── alembic.ini, requirements.txt, pytest.ini
│   ├── scripts/             # setup_db.py, create_test_user.py, cleanup_smoke.py, start_server.py
│   ├── tests/               # pytest suite (SQLite-backed, no Postgres needed)
│   ├── models/documind-qa/  # TRAINED MODEL WEIGHTS — never edit
│   ├── uploads/             # runtime upload storage (gitignored)
│   └── architecture/        # phase 4F.6 audit + evidence records
├── runbooks/                # incident runbooks
├── prompts/                 # agent prompt templates (this directory)
├── AGENTS.md, CONTEXT.md    # agent definitions / this file
├── DOCUMIND_PROJECT_CONTEXT.md  # AUTHORITATIVE long-form context
└── package.json, vite.config.ts, tailwind.config.js, index.html
```

The tree above shows the packages that make up the running product; the repository also
contains research/evaluation directories not part of the request path —
`backend/phases/phase4d/`, `backend/phases/phase4e/`, `backend/phases/phase4f/`,
`backend/phases/phase4f_gpu/`, `backend/evaluation/`, `backend/models/experiments/`,
plus operational scripts in `backend/scripts/` and the relocated phase-3/4 measurement
harnesses in `backend/evaluation/experiments/` (`run_*.py`). Historical phase paths are
translated by `backend/architecture/PATH_MIGRATION.md`.

**Paths that do NOT exist** (older prompts referenced them — they were wrong):
`frontend/`, `backend/api/`, `backend/services/`, `backend/core/`, `backend/models/llm/`,
`models/llm/final_model/`, `faiss_indexes/`.

`backend/models/` is **model artifacts only**: `documind-qa/` (trained QA weights — read-only),
`media-verification/`, `whisper/`, `experiments/` and a README. It is **not** the SQLAlchemy models
directory — ORM models are `backend/<feature>/models.py`. `backend/user/` now holds only
`models.py` + `__init__.py` (ORM); it registers **no** routes — the four `/api/user/*` paths were removed and
return 404 (identity: `GET /api/auth/me`; settings: `GET/PATCH /api/settings`).

## 3. Stack (real)

**Backend** — Python 3.11 venv (`backend/venv`), FastAPI 0.115.6, SQLAlchemy 2.0.36
(async), asyncpg 0.30.0, Alembic 1.14.1, pgvector 0.5.0, sentence-transformers
(`all-MiniLM-L6-v2`, 384-dim), Hugging Face Transformers + PyTorch (local DistilBERT QA),
python-jose (JWT HS256), passlib/bcrypt, PyMuPDF, python-docx, pytest 8.3.4 +
pytest-asyncio + aiosqlite. Conversation layer: `redis` 8.1.0 client + `langgraph` 0.2.76.
**`torch` is now a CUDA build (`2.13.0+cu126`, CUDA 12.6)** with `bitsandbytes` 0.50.2 and
`accelerate` 1.15.0, so the RTX 3050 Laptop (4 GB) is used for 4-bit inference. Measured
2026-10-22: `Qwen/Qwen2.5-1.5B-Instruct` in NF4 (`load_in_4bit`, `device_map="auto"`) peaks at
**1154 MiB** allocator / **1274 MiB** driver-reported VRAM, with a 10-mark answer in **3.9 s**
(`backend/scripts/measure_conversation_vram.py`). Re-measured 2026-10-24 against the
**strict 3000 MiB ceiling**: the 15-mark `--stress` case (6 evidence blocks, 12 history turns,
1440-token prompt) peaks at **1573 MiB** driver / **1424 MiB** allocator in 3.5 s, and the
worst case the caps allow (2560-token prompt + 640 forced new tokens) peaks at
**2129 MiB**. The old 4096-token prompt cap measured **3433 MiB** — over the ceiling — so the
cap was lowered to 2560. The ceiling is enforced in code (`generation.causal` raises
`VramBudgetExceeded` above it and caps prompt/decode budget; the measurement script exits 2
when the driver peak is over 3000 MiB), not just documented.

**Frontend** — React 18, TypeScript 5.7, Vite 6, Tailwind CSS 3, Three.js.

**Database** — PostgreSQL with the **pgvector** extension (server-side).
Vector similarity is real pgvector cosine distance: `1 - (embedding <=> CAST(:e AS vector))`.
FAISS, SQLite and in-memory cosine search are **forbidden substitutes**.

## 4. Pages and real endpoints

Exactly five pages: `src/pages/LoginPage.tsx`, `src/pages/WorkspacePage.tsx`,
`src/pages/VerificationPage.tsx`, `src/pages/ReliabilityPage.tsx`,
`src/pages/SettingsPage.tsx`.

| Method | Path | Status |
|---|---|---|
| GET | `/api/health` | real (does **not** touch the DB) |
| POST | `/api/auth/login` | real |
| POST | `/api/auth/logout` | real |
| GET | `/api/auth/me` | real |
| POST | `/api/documents/upload` | real (201) |
| GET | `/api/documents` | real |
| GET | `/api/documents/{id}` | real |
| DELETE | `/api/documents/{id}` | real |
| POST | `/api/documents/{id}/reprocess` | real |
| POST | `/api/embeddings/generate` | real |
| POST | `/api/embeddings/search` | real |
| POST | `/api/chat/ask` | real (RAG + custom QA, extractive default) |
| POST | `/api/generation/answer` | real — additive local Flan-T5 generative path with verification (5/10/15 marks; depth not yet differentiated) |
| GET/POST | `/api/chat/sessions` | real |
| GET/POST | `/api/chat/sessions/{id}/messages` | real |
| GET | `/api/reliability/last-query` | real |
| GET/PATCH | `/api/settings` | real |
| GET | `/api/documents/{id}/insights` | real (stored-data-only structure/embedding/graph insights) |
| POST | `/api/verification/analyze` | real — local ViT image classifier (classification, **not** forensic proof) |
| POST | `/api/voice/transcribe` | real — local Whisper STT |
| POST | `/api/voice/synthesize` | real — local Piper voice by default (`TTS_ENGINE=local`, WAV, no network); gTTS is opt-in (MP3, external network) |
| GET | `/api/conversation/status` | real — reports the memory backend actually in use |
| GET | `/api/conversation/{sessionId}` | real — stored multi-turn history |
| POST | `/api/conversation/{sessionId}/messages` | real — LangGraph turn (history → retrieve → rerank → generate → remember) |
| DELETE | `/api/conversation/{sessionId}` | real |
| POST | `/api/voice/webrtc/offer` | real — SDP offer/answer for the duplex voice call (`aiortc`, host ICE only; the old `WS /api/voice/stream` was removed). Media carries streaming STT → LangGraph → streaming TTS; the `control` data channel carries the turn protocol. Turn end and barge-in are decided by server-side Silero VAD (`backend/voice_vad.py`) |

There is **no signup endpoint** — create users with `python scripts/create_test_user.py`.

The declared `/api/user/{profile,preferences}` routes were **removed**, not implemented:
identity is served by `GET /api/auth/me` and persisted settings by `GET/PATCH /api/settings`.

## 5. Implementation status (honest)

> The authoritative, label-complete capability matrix is `DOCUMIND_PROJECT_CONTEXT.md`
> Part II §55 (labels defined in §63). Consult it before asserting any status.

- **IMPLEMENTED — VERIFIED:** authentication, document ingestion (PDF/DOCX/TXT),
  structure extraction + persistence (sections/paragraphs/tables/rows/blocks),
  embeddings, pgvector vector search, document-native structure graph, dual-path RRF
  fusion (0.70/0.30, k=60), RAG with the trained DocuMind DistilBERT **extractive** QA
  model, reliability/evidence, chat sessions, settings, document insights, the frontend,
  the research evaluation harness.
- **Grounded generative answering (PARTIALLY IMPLEMENTED, additive — 2026-10-17):** local,
  offline `google/flan-t5-base` behind `POST /api/generation/answer`, with evidence-only prompt,
  deterministic claim/citation verification and a withhold-on-unattributable policy. Owner decision
  recorded in `DOCUMIND_PROJECT_CONTEXT.md` §0.8 (resolves §61.1/§61.2 for the local scope only).
  **Limits that must be stated:** the 10/15-mark depth requirement is **not met** (5/10/15 output
  measured, not differentiated by mark depth), the P3 benchmark and mark-depth evaluations **have
  been run** (2026-10-17), and the production verifier remains **lexical**, not entailment.  The relation-aware candidate is opt-in: after question-to-attribute binding it has better support
  F1 (0.977 vs 0.880) and no false accepts (0/9 vs 4/9), but still raises 2 false contradictions
  and is ~70× slower, so the production default is unchanged (`DOCUMIND_PROJECT_CONTEXT.md`
  §0.8.6, `backend/architecture/DOCUMIND_ANSWER_CLAIM_EVALUATION_2026-10-18.md` §12). Claim
  extraction is now abbreviation-aware (`Dr.`, `U.S.`, `e.g.`, initials); the corrected population
  is the versioned `answer_claims_v2` (103 claims), while `answer_claims_v1` stays frozen and
  reproducible via `--dataset v1` (§0.8.7, architecture §13). Evidence segmentation uses the same
  rule, which resolved the `Dr. Sarah Chen` false reject and raised v2 relation support recall to
  .955 (§0.8.8, architecture §14). Answer coverage was then diagnosed: 75/140 answerable questions
  produced an answer, 49 refused by the answerability gate, and 44 of those refusals were caused by
  document-structure words (`section`, `content`, `near`, `boundary`, `table`, …) being treated as
  topic terms. Excluding those words (ordinals deliberately kept) raised answer coverage to 99/140,
  exact match 0.129 → **0.150** and token F1 0.257 → **0.309**, with unanswerable spurious unchanged
  at 2/42 (§0.8.9, `backend/architecture/DOCUMIND_ANSWER_QUALITY_2026-10-18.md`). Mission 5 then fixed
  the dominant withholding defect: in a pipe table the entity check anchored on the header, so correct
  cells (`1,000 req/min`, `+4.2%`) were withheld. The table-aware check binds the asked column from the
  header and keeps wrong-column/compound values withheld; answered 99 → **100/140**, token F1 0.309 →
  **0.310**, lexical claim F1 0.880 → **0.889**, unanswerable spurious unchanged at 2/42, and one wrong
  multi-column answer is no longer returned (§0.8.10,
  `backend/architecture/DOCUMIND_TABLE_ENTITY_ALIGNMENT_2026-10-18.md`). The Mission 4 unsupported/citation
  "regression" is a verified metric artifact: rejected claims from withheld answers are counted while
  returned answers carry the same 5 unsupported claims. Still open: 13 gate refusals, section-body and
  over-wide list withholding, 28 non-claims and 9 supported but off-target claims (needing question
  attribute reasoning). The DistilBERT
  extractive model remains the **default** engine and the baseline.
  Mission 6 (2026-10-21) fixed the dominant remaining defect: a table lookup was delegated to the
  seq2seq model, which answered **0 of 40** table questions correctly. A deterministic table reader now
  resolves the requested row (and column, for a cell) from the evidence, returns that cell/row verbatim,
  and is still judged by the unchanged verifier; it is reported as `model: "deterministic-table"`.
  Three smaller fixes ship with it: a one-word answer that is a stopword (`Other`) is verifiable, a table
  header render is no longer appended as a mark-depth "supporting point", and a copied `[n] (label)`
  prompt marker is stripped from answers. On the unchanged 182-row benchmark: answered 100 → **109/140**,
  exact match 0.150 → **0.450**, token F1 0.310 → **0.562**, unsupported-claim rate 0.217 → **0.136**,
  citation accuracy 0.783 → **0.864**, unanswerable spurious unchanged at 2/42; 42 newly correct and 0
  regressions at 10 marks (§0.8.11, `backend/architecture/DOCUMIND_TABLE_GROUNDING_2026-10-21.md`).
  Mission 7 (2026-10-21) applied the same rule to ordered lists: 20 benchmark questions supply a
  heading plus one item per line and the reference is that item verbatim, yet the model answered
  **2 of 20** correctly, and the verifier withheld 13 more rows whose item was correct because its
  entity check anchored on the heading. A deterministic list reader now returns the requested item
  (by ordinal position, or by the item the question names) verbatim, still judged by the unchanged
  verifier, reported as `model: "deterministic-list"`, and never mark-elaborated; a position is
  refused when the evidence excerpt was truncated. On the unchanged 182-row benchmark: answered
  109 → **118/140**, exact match 0.450 → **0.579**, token F1 0.562 → **0.664**, withheld 20 → **13**,
  unsupported-claim rate 0.136 → **0.082**, citation accuracy 0.864 → **0.918**, unanswerable
  spurious unchanged at 2/42; 18 newly correct and 0 regressions. 60 of 182 rows are now answered
  without running the model (p50 0 ms). An independent review of the change found and fixed seven
  defects (truncated-excerpt positions, heading recognition, two-ordinal abstention, verifier
  symmetry, a vacuous test), none reachable on the frozen benchmark. Still open: 11 gate refusals,
  13 withheld, 35 wrong-attribute prose answers, 7 section-title annotation artifacts, 2/42
  spurious (§0.8.12, `backend/architecture/DOCUMIND_LIST_GROUNDING_2026-10-21.md`).
- **Stateful conversation (Phase C/D, 2026-10-22) — IMPLEMENTED, with stated limits:**
  conversation memory in Redis (`backend/session/store.py`); when Redis is unreachable the store
  falls back to process-local memory **and reports `memoryBackend: "memory"`** — it never claims
  Redis. Multi-turn answers run through a LangGraph state machine
  (`backend/orchestration/graph.py`) and the project's existing retrieval pipeline; the QA model is
  repurposed as a **cross-encoder reranker** (`orchestration/rerank.py`), and an instruct model can
  be the generator (`backend/generation/causal.py`, opt-in via `DOCUMIND_CONVERSATION_MODEL`). The
  frontend conversation composer uses the duplex voice control (`VoiceStreamButton` +
  `src/lib/voiceStream.ts`) over WebRTC with real analyser-driven bars. Turn end and
  **sustained-speech barge-in** are decided on the server by Silero VAD
  (`backend/voice_vad.py`); the microphone stays attached between turns, and a tap sends an
  explicit `barge_in`. The client-side VAD (`src/lib/voiceActivity.ts`) was removed with the
  WebSocket transport. Measured locally 2026-10-24 (`backend/architecture/DOCUMIND_WEBRTC_VOICE_2026-10-24.md`):
  ICE connected over host candidates, speech transcribed verbatim, answer spoken through the
  track, barge-in cancelled the turn. **Limits:** the Redis
  server is not running in this workspace (compose.yaml now defines it); `Qwen/Qwen2.5-1.5B-Instruct`
  is provisioned in the HF cache and, with the CUDA torch build, loads in 4-bit NF4 on the RTX 3050
  at **1154 MiB allocator / 1274 MiB driver peak** and answers a 10-mark question
  in **3.9 s**; the earlier CPU float32 run used `Qwen/Qwen2.5-0.5B-Instruct` (2.17 GB RSS on load,
  2.9 s). Under the **3000 MiB ceiling** (2026-10-24) the 15-mark stress case measures **1573 MiB**
  driver peak and the code caps the prompt at 2560 tokens so the worst case (2560 + 640 new) stays
  at **2129 MiB**; the old 4096-token cap measured **3433 MiB**, which is why it was lowered.
  The real E2E harness now runs: `tests/integration/rag/test_real_e2e_validation.py`
  passes against a disposable database authorized by the server's own privileges (see §6), and
  the triad measured on that path is faithfulness **0.60**, answer relevance **0.2659**, context
  precision **0.5611** over six questions (`backend/evaluation/reports/triad_2026-10-23/`). Those
  are deterministic-judge numbers, **not** Ragas/TruLens scores, and a bare span ("1859") is
  unscoreable by the verifier — the reasons are recorded per claim
  (`backend/architecture/DOCUMIND_STATEFUL_CONVERSATION_2026-10-22.md` §6c). Redis
  isolation/TTL/trim and the socket protocol are covered by tests (see §6).
- **Graph-expanded 15-mark context (2026-10-24):** a 15-mark answer now receives the
  retrieved evidence plus its 1-hop structural neighbours (parent heading + adjacent chunks)
  from the persisted `document_graph_edges` graph, rendered to the generator as an
  `<Evidence_Hierarchy>` block grouped by document and heading path, with a five-step rubric
  in the plan. Migration `010` adds the reverse `(target_chunk_id, relation)` /
  `(target_element_id, relation)` indexes the upward traversal uses (`alembic heads` → `010`).
  Measured on this machine: expansion **2.1 ms median** (max 14.4 ms cold) against the dev
  database, 1–2 neighbours added per question, and the verifier still attributes claims to
  the expanded blocks by their `[n]` numbers. 5- and 10-mark retrieval is unchanged.
- **IMPLEMENTED (limited / accuracy unverified):** image media verification (local ViT
  classifier — a classification, not forensic proof), voice STT (local Whisper) and TTS
  (local Piper voice by default — offline, CPU, no VRAM; gTTS remains an opt-in engine
  via `TTS_ENGINE=gtts` and is the only external-network path). Measured 2026-10-23 on
  this laptop: 149–203 ms for a 46-char sentence, 816–918 ms for ~300 chars, 343 MiB
  peak RSS, 0 VRAM (`backend/architecture/DOCUMIND_LOCAL_TTS_EVALUATION_2026-10-23.md`).
- **Document status contract (Phase 1a, 2026-10-15):** `ready` = every page produced usable
  content (or the format has no pages); `partial` = searchable, but at least one page produced
  no usable text; `error` = no page produced usable content, or a pipeline step raised.
  `partial` is never `ready` and is never rendered as success. Verified **with limitations**.
  The page-usability threshold (`MIN_USABLE_CHARS = 4` in `backend/documents/processing.py`,
  approved by the owner 2026-10-15), the measured threshold evidence, the unresolved
  reprocessing data-loss risk and the isolated OCR benchmark results are recorded in
  [`backend/architecture/DOCUMIND_PHASE1A_DECISION_RECORD_2026-10-15.md`](./backend/architecture/DOCUMIND_PHASE1A_DECISION_RECORD_2026-10-15.md);
  **do not change that value, the verdict rule or the `error` reason set without owner approval.**
- **HISTORICAL RESEARCH (not current results):** the Phase 3D–4F record is preserved in
  `DOCUMIND_PROJECT_CONTEXT.md` §0.7 — evaluation populations P1 918 / P2 221 (UNVERIFIED) / P3 182,
  H1 (EM 0.0%, F1 11.0%, abstention 45.2%, spurious 54.8%), the H1-R split-index audit (holdout 22 vs
  14, 12 unused negatives), and F2/G/H/E0. Do not cite these as fresh measurements.
- **OCR for pages with no text layer (2026-10-24) — IMPLEMENTED, MEASURED (text only):** a local
  `rapidocr 3.10.0` engine on the existing ONNX Runtime (CPU, offline, 0 VRAM) runs **only** on pages
  whose native text is below `MIN_USABLE_CHARS`, so a digital page costs nothing. Measured on this
  laptop: CER 0.000 on 300-dpi digital-quality scans, 2.92 s/page (~20.5 pages/min), 745 MiB peak RSS;
  sideways (90°/270°) and upside-down (180°) scans are detected from line-box geometry and per-line
  confidence and re-read upright. 90/180/270 rotation is not a limitation of the engine setting — it
  is handled here, and only multiples of 90. Config: `OCR_ENGINE` (`off` disables), `OCR_DPI`,
  `OCR_PAGE_TIMEOUT_SECONDS`, `OCR_DOCUMENT_BUDGET_SECONDS`. Verdicts now distinguish
  `ocr_failed_all_pages` (OCR ran, found nothing) from `no_text_layer_ocr_disabled` (OCR off or
  unavailable). **Per-page provenance is persisted** (`page_extractions`, migration `009`): one row
  per page per document — `native` / `ocr` / `none`, text length, and for OCR pages the engine,
  engine version, mean line confidence, rotation and seconds; failed pages record why
  (`no_text_layer`, `ocr_disabled`, `ocr_unavailable`, `ocr_budget_exhausted`, `ocr_failed`). It is
  exposed by `GET /api/documents/{id}/insights` as `pages` and shown in the document insights panel
  (counts, OCR engines, per-page table). **Limits:** text only — scanned tables, columns, headings,
  handwriting and formulas are not reconstructed; the rows are evidence only (nothing in retrieval or
  the answer path reads them); documents ingested before migration `009` have no rows and report an
  empty list (no backfill); stored OCR confidence is the engine's mean line confidence, not a
  calibrated accuracy; retrieval behaviour for OCR text is unmeasured. Record:
  [`backend/architecture/DOCUMIND_OCR_ENGINE_DECISION_2026-10-24.md`](./backend/architecture/DOCUMIND_OCR_ENGINE_DECISION_2026-10-24.md).
- **NOT IMPLEMENTED — must report honestly:** chart
  understanding, document-manipulation detection, **a complete** grounded generative answer engine
  (the additive path is partial — see §0.8), **mark-differentiated** exam answers (5/10/15 are
  accepted but not yet differentiated), mathematical reasoning, knowledge-graph
  (entity–relation) retrieval / GraphRAG. The `/api/user/*` profile/preferences routes were
  **removed** — identity: `GET /api/auth/me`; persisted settings: `GET/PATCH /api/settings`.

## 6. Quality gates before saying "done"

```bash
# Backend — unit/integration tests (SQLite-backed, no Postgres required)
cd backend && ./venv/Scripts/python.exe -m pytest tests -q

# Backend — static Alembic graph (must be a single head)
cd backend && ./venv/Scripts/python.exe -m alembic heads

# Frontend — typecheck + production build (run from the repo root)
npm run build
```

Genuine end-to-end verification additionally requires a reachable PostgreSQL + pgvector
database via `backend/.env`; the SQLite test suite does not exercise pgvector, the real
QA model or migrations. Never report an SQLite pass as proof of an end-to-end pass.

The destructive integration lifecycle (create, migrate, drop, row cleanup) is authorized by
PostgreSQL's own privileges, read from the connection that will do the work
(`backend/evaluation/lifecycle_authority.py`): the role in the target DSN must have `CREATEDB`,
must not be `SUPERUSER` or `CREATEROLE`, must own the database it drops or cleans, and must be
denied `CONNECT` on the application database. A URL, a database name, an environment variable or
a Python proof object authorizes nothing, and with no verifiable connection every gate refuses.
An operator provisions the evaluation role once, then points the run at it:

```bash
cd backend && ./venv/Scripts/python.exe scripts/provision_local_eval_cluster.py
# then, for the run:
#   DOCUMIND_INTEGRATION_DATABASE_URL=postgresql+asyncpg://documind_eval:<pw>@localhost:55433/documind_integration
# `scripts/check_eval_db_authorization.py` prints the verdict without running a lifecycle.
```

The script starts the cluster on `localhost:55433` and returns as soon as `pg_ctl -w`
confirms it is accepting connections. Verified 2026-10-24: provision → `alembic upgrade
head` → `tests/integration/rag` (2 passed) with the disposable database created, migrated
and dropped by the fixture. The URL you export **must keep the `+asyncpg` driver** — a
sync `postgresql://` DSN sends Alembic down a `psycopg2` path this project does not install.

Without that variable the target derives from `DATABASE_URL`, the role is the application's, and
the gates refuse it as a superuser — the guard never opens a path for the application role.
