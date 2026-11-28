# Source-preserving architecture implementation — 2026-11-12

## Authorization and scope

The owner explicitly instructed implementation of the entire architecture direction
discussed on 2026-11-11. This supersedes the documentation-only implementation
restriction in that record for this task. The redesign concerns ingestion/structure,
retrieval, evidence selection, presentation and connected API/UI behavior. Reuse
working source metadata and PostgreSQL infrastructure where sufficient. Preserve
user data, authentication, frozen evaluations and unrelated working-tree edits.
Groq remains the configured rewriting provider; no new provider is selected.

## Ownership and acceptance

AI_AGENT owns retrieval, evidence selection and orchestration. BACKEND_AGENT owns
conversation/voice API wiring and ingestion as necessary. FRONTEND_AGENT owns the
workspace interface. TEST_AGENT and VERIFIER validate independently. Coordinator
owns this record and context pointers.

Acceptance: original mode defaults to source assembly without answer-model calls;
5/10/15 marks select increasing relevant source depth with soft word guidance;
source text and provenance remain inspectable; simple mode uses only selected
evidence and reports unavailable/rejected rewriting honestly; API, streaming,
history and interface agree on the selected mode; unrelated users' documents are
not reachable; missing/uncertain evidence never becomes claimed completeness.

No schema reset, upload modification, automatic reindex, model installation or
frozen benchmark modification is part of implementation. Existing source data and
structure can support the new selection path; lack of usable structure must be
reported. Arbitrary PDF structure accuracy, independently graded quality, RER and
ECT1000 improvements require separate measured evaluation. Previously recorded
baseline artifacts remain historical, not results of this redesign.

## Verification and rollback

Run focused behavior tests, API/history checks, frontend tests/typecheck and a
production build outside protected dist. Distinguish fixture checks from live
PostgreSQL/provider and reviewed-document evidence. Rollback is application-source
reversion of this task's changes only, preserving preexisting dirty work and all
user data; no database downgrade is required by this design.
## Implementation observations — 2026-11-12

The first implementation uses existing structure-aware chunks and bounded heading-path
selection with source-span offsets, source-only default assembly, and a separately
selected simple-language rewrite checked against selected evidence. Conversation,
chat, voice and workspace contracts carry the mode. Legacy /api/generation/answer
returns 410; internal research generation remains separate. Source text fidelity is
to stored extraction, not an assurance about OCR or PDF reading order. Simplification
checks are heuristic. Hierarchy and coverage for arbitrary documents, live PostgreSQL,
provider, and end-to-end voice remain unverified; no research improvement is claimed.
Rollback requires source-code reversion only, preserving user data and existing
working-tree changes. Tests and exact results are reported in the delivery response.

## Extended verification — 2026-11-13

Implemented selected-document scope across API, source retrieval, voice and UI.
Owner identity and selected UUIDs filter dense/FTS candidates before ranking limits;
enrichment cannot widen the selection. Global graph/visual discovery is bypassed
for explicitly scoped requests and reported. None means all owned documents;
an empty list means no search. Chat UI preserves unsent scope during the session
and restores saved answer scope; new chats reset to all documents.

Further source-selection fixes preserve wrapped sentences, shortened indexing
prefixes, type-container depth and persisted chunk order. Unheaded passages use
bounded progressive source context without inventing hierarchy.

Observed checks: 710 backend tests passed, 70 historical-tokenizer tests skipped,
two existing warnings. This included actual PDF extraction/chunking/selection and
real PostgreSQL synthetic query checks for hierarchy, ownership and selected-document
pre-ranking filters. Frontend: 96 tests, typecheck and production build passed.
Independent review: 49 focused checks passed. Live Groq synthetic-evidence smoke
returned cited text passing lexical verification. This is not a semantic guarantee.
The isolated PostgreSQL container had no mounted volumes or published ports and was
stopped after verification. Existing application containers and user data were untouched.

Remaining verification limits: no browser-to-live-application upload/chat run,
no measured general embedding recall or arbitrary-PDF/OCR fidelity, no calibrated
simplification fidelity or independent academic grading. These are not inferred
from passing fixture tests. Unsent source scope is session-local until an answer
persists it. Current application deployment was not started or migrated.
