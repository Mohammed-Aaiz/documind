# DocuMind integration completion — 2026-11-18

## Authorization and acceptance

The owner requested completion of the project, followed by “complete it!!”.
This authorizes implementation and local deployment of the agreed source-preserving
product. Existing user data, frozen research results and model weights remain protected.
Coordinator delegates application/test edits to the owning roles.

Acceptance for this integration: selected-document scope applies before ranking on
semantic, graph and visual routes; unsupported graph edges cannot bridge retrieval;
upload retries preserve indexed evidence transactionally; chat transitions cannot
silently retain another chat's document selection; original answers retain intact
source wording, citations, the 600–1,000-word evidence pool and 130–170-word answer
band. Product depth controls remain; paper-only formatting does not change them.
Verify regression suites, frontend checks, Alembic head and deployed API behavior.

## Implementation inspected

- AI: selected-document graph status/seeds/edges are filtered before ranking;
  scoped routing combines graph, semantic and optional visual candidates, with
  bounded fallbacks and provenance. Invalid graph quotations are rejected before
  adding a traversal frontier node.
- Backend: upload reads at most the size limit plus one byte; duplicate failed or
  stale uploads use the locked, archived, transactional reprocessing path.
- Frontend: empty document scope blocks requests, new chat transitions clear stale
  selection, and failed history loads detach the unavailable chat.

These integrate existing algorithms; they are not measured research improvements.
Graph relations require supporting source quotations. Visual similarity discovers
regions and does not prove chart interpretation or OCR accuracy.

## Verification in progress

Independent frontend verification: 101 tests passed; TypeScript check and production
build to a temporary directory passed. Production dependency audit reported zero
vulnerabilities; development-tool advisories are tracked separately.
Alembic reports one head, 018; the running PostgreSQL database also reports 018.
Backend regressions, image build and live API checks are being completed; their
results will be appended below. No independent academic benchmark result is claimed.

## Deployed verification — 2026-11-18

Both Docker images built successfully; backend/frontend were recreated without
resetting database, Redis or upload volumes. All four services report healthy.
The synthetic live API smoke passed registration, PDF upload and indexing (12
chunks), selected-document original answer, exact source-unit attribution,
definition-first ordering, history persistence, empty-scope abstention and foreign
account access denial. The observed answer contained 143 words from a 763-word
evidence pool; reported answer latency was 351 ms for this one synthetic case.
This is a functional smoke result, not a retrieval-quality benchmark.
The smoke deleted its document and conversation through API endpoints. Two empty,
uniquely named smoke accounts remain because no account-deletion API exists.

Actual local CLIP query encoding returned 512 finite dimensions and a synthetic PDF
region produced a visual patch. This does not establish arbitrary chart understanding.
Independent review's invalid-graph-bridge finding was fixed and its regression passed.

Development dependencies still have 16 audit advisories; runtime frontend dependency
audit is clean. Full backend unit/integration result is pending below. Browser-driven
upload/chat, voice-device operation and independently graded research effectiveness
are not established by these API and fixture checks.

## Completion follow-up — 2026-11-19

The broad application run completed with 1,680 passed, 107 skipped, 32 failed and
3 errors. This is explicitly not a passing suite. Review found stale short-answer
fixtures and old API mocks among the failures; test repairs retain the mandatory
source pool and answer limits. PDF hierarchy/provenance assertions must remain.
The session-wide upload tripwire was affected by a concurrent API smoke; subsequent
suite and live-upload runs are serialized. Historical evaluation checks are separate.
A real WebRTC cleanup issue (cancelled tasks not awaited) is assigned to BACKEND_AGENT.
Final rerun and deployment evidence will be appended after completion.

## Application and browser checks — 2026-11-19

The backend now routes original-source questions locally, keeps evidence from
multiple relevant passages within the answer budget, retains graph and table
provenance in reliability records, and awaits cancelled WebRTC tasks on close.
The real WebRTC offer test waits for the connection before teardown.

The browser smoke on the rebuilt application passed account creation, login,
PDF upload, selecting a single document, inspecting page citations and restoring
the conversation after reload. No browser page errors were observed. The smoke
removed its document and conversation and left one empty account.

A later live API run produced a 143-word source answer from 763 words of evidence.
It exercised selected-document visual region retrieval and graph traversal.
Hosted graph extraction reported partial progress after a provider rate limit
(10 of 12 chunks, 30 relations). The graph candidates were retrieved but
displaced in initial answer selection. A focused follow-up checks the fix for
keeping source units that support a requested relation.

Correction to the earlier upload-tripwire diagnosis: the live container uses a
separate named volume. The files written into the host upload tree came from
SQLite test fixtures. Those fixtures now use temporary uploads. The unchanged
tripwire passed the focused run (53 passed, 1 skipped).

Database-free evaluation unit checks: 868 passed, 11 skipped. PostgreSQL scope
and topic-context query checks: 23 passed using synthetic rows inside read-only
transactions. Two historical RAG tests require disposable database provisioning
and can rewrite old reports, so they were excluded from the application rerun.

## Graph source selection verification — 2026-11-19

Relation questions now prioritize intact source units that overlap a graph
quotation verified against the source. The preceding topic-context stage
preserves graph metadata. The answer assembler previously let earlier pages
consume the word budget before a later relation-supporting passage. The new
regression covers a valid quote and invented metadata, checks exact offsets,
and confirms the evidence and answer limits. The source-answer suite passed
13 tests. The related source/router/PDF suite passed 39 tests with one skip.

After rebuilding and deploying, the synthetic PDF graph reached ready (12
of 12 chunks, 33 relations). A relationship question used the local graph route
and selected one graph-linked source. A spatial question retrieved indexed
visual regions. The definition question produced 143 words from a 763-word
pool. Source wording, saved history, scope boundaries and cleanup were checked.

## Final deployment and live checks — 2026-11-19

The backend image export encountered a host disk-space interruption. Docker was
restarted, and a read-only container check confirmed that the saved image
contained the exact workspace versions of the affected files. The image was
deployed and all four services reported healthy. The backend application suite
was restarted after the export with fresh temporary upload storage.

The latest deployed smoke checked account registration, PDF indexing, an exact
definition-first answer, saved history, empty selection and foreign-account
denial. The answer used 143 words from a 763-word evidence pool. Visual region
retrieval worked, the graph build reached ready (12 chunks, 34 relations), and
the relationship answer included two graph-linked sources. The reliability API
returned their saved graph quotes. The test removed its document and
conversation from the application. Empty smoke accounts remain.

The current local application is available at http://localhost:8080.

## Final test result — 2026-11-19

The final application unit/integration run finished with 1,750 passed,
83 skipped, two deselected historical tests and two existing warnings.
This run used the live PostgreSQL container for read-only synthetic scope
checks. It passed the host-upload tripwire with isolated SQLite uploads.
The separate evaluation unit suite passed 868 tests with 11 skips.
The frontend passed 101 tests, type checking and the production build.
The browser smoke and live API tests passed as recorded above.

Research claims still require reviewed questions and independent grades.
The visual verification covers region indexing and retrieval. It does not
validate interpretation of arbitrary charts. The voice tests cover real
WebRTC signaling and connection setup, with no microphone-device test.

## Frontend optimization — 2026-11-20

The login entry loads separately from the authenticated workspace. Reliability,
Media Analysis and Settings load their modules on demand. Settings requests
preferences on its first visit and keeps that state across navigation. The
Material Symbols request contains only the icon names used by the frontend.

Local cold-load measurements of decoded JavaScript were 281,931 to 158,937
bytes for login and 281,931 to 237,012 bytes for the workspace. Workspace startup
made four API calls instead of five. The Material Symbols font response measured
11,764 bytes instead of 1,144,228 bytes with a Chromium user agent. These
measurements describe payloads and requests under the test conditions.

The library first mounts when opened. Collapsed answer disclosures defer their
contents and figure requests. Existing answer cards reuse renders during
composition, and readers scrolled up retain their position when a reply arrives.
Document refreshes coalesce and polling pauses in hidden tabs. Switching chats
cancels obsolete history requests. Reliability handles current source-answer
verification and displays reported graph quotations and visual provenance.

The frontend image built and deployed locally. All 109 frontend tests and type
checking passed. Headless Chromium verified sign-in, PDF upload, selected-source
answers, collapsed and expanded citations, saved history, populated reliability,
and navigation to Media Analysis and Settings. Desktop and mobile workspace
startup checks found no horizontal viewport overflow. The smoke removed its
synthetic documents and conversations. Empty synthetic accounts remain.

## Original Passages answer upgrade — 2026-11-20

The reported wind-energy question retrieved tidal pages whose repeated running
header mentioned wind. The old selection produced 438 evidence words and
withheld the answer. Bounded topic recovery now follows the exact subject
heading into relevant continuation pages. Answer assembly retains real source
heading spans, consecutive numbered working steps and the stated result, with
exact offsets. The original evidence and answer limits remain in use.

Original Passages renders exact source spans and authentic headings as answer
content. Added citation markers are absent from the reading view, copy,
read-aloud and original Markdown export. Source records remain inspectable
separately. A figure is inline only when its recorded caption or corroborating
adjacent layout connects it to the selected answer. An insufficient result has
a distinct state, with retrieved passages separate from an answer.

Read-only replay on the already-indexed Module 4 PDF matched the exact reported
question. The deployed pipeline selected a 770-word pool and returned a
154-word answer from pages 10–11, with consecutive working steps 1–5 and the
original page 10 HAWT diagram. All six mark/scope combinations passed on a
read-only replay. The browser replay of actual output and PDF crop verified
native headings, exact answer text without added citation marks, inline image
loading, and mobile layout. A separate live synthetic browser run verified PDF
upload, asking, opening sources and reloading saved history. Additional live
synthetic checks retrieved graph-linked and visual-region sources. Graph
extraction reported a partial state for that synthetic file.

Final focused backend suite: 758 passed, two existing warnings, zero skips.
It covers generation, graph, orchestration, conversation, figures, reliability
and PostgreSQL read-only synthetic scope tests. Frontend: 111 passed, TypeScript
and production build passed. The local stack is healthy. For disk-efficient
deployment, the backend image was layered from the running base with the three
updated generation modules. No schema or source document reindex was required.

## Adaptive topic retrieval and mark-based answer depth — 2026-11-20

The updated owner direction supersedes the fixed 600–1,000-word evidence
window and the exact 130/150/170-word output rule. Retrieval first gathers
relevant topic context across sections and continuation pages. The initial
pool can exceed 700 words, and short sources can supply less. Chunk and byte
ceilings bound the work. The pool retains separate subtopic clusters and their
sources, so several passages from the same section cannot substitute for
several requested examples. Counted requests require indexed heading ancestry
or explicit source evidence of category membership. A new question naming
its own subject and requested count uses its own scope within an existing chat.

Original Passages selects verbatim text and available native headings,
prioritizes definitions and working principles, and reserves an explanation
for each supported subtype before it spends words on optional detail. The
5-, 10-, and 15-mark targets are approximately 110, 140, and 170 words.
Answers use intact excerpts, keep provenance available separately, and do
not add external facts. The question and coverage also govern when to attach
a matching source figure or report fewer examples than requested. Explanation
and definition priorities reflect Cambridge International's command-word
guidance and the University of Leeds' guidance on writing in exams.

Read-only replay in the deployed image used the already-indexed Module 4 PDF.
All six cases covered wind energy's definition, working, HAWT, and VAWT.
The focused evidence pool was 549 words and the answer lengths were 119, 140,
and 178 words. Exact source offsets matched. Each requested diagram returned
the associated original figure. Tidal content was absent from these answers.

A deployed same-origin test uploaded a synthetic DOCX and explained solar,
wind, and tidal energy with source headings and exact wording from a 192-word
pool. The neighboring fossil-fuel section was excluded. A subsequent question
asking for four examples reported that the document supported three. A
predeployment test also passed on a PDF whose parser flattened the headings.
The flat PDF supplied explicit category membership. A flat PDF with neither
heading ancestry nor explicit membership may return fewer confirmed examples.
The smoke tests deleted their synthetic chats and uploads. Empty test accounts
remain.

The focused backend suite passed 778 tests with two existing warnings,
including a case with a relevant subtype beyond 700 words. All 111 frontend
tests passed. The deployed app health endpoint returned HTTP 200. The backend
image was updated locally without a schema change or document reindex. These
checks verify the specified behavior and do not establish student outcomes or
a retrieval speed improvement across the corpus.


## CodeRabbit review fixes — 2026-11-20

The directory-scoped review findings were checked against the current owner
decisions. The implementation now handles optional table lookup failures,
focused heading-only results, referential questions, signed excerpt
deduplication, and figure ranking. Counted examples support explicit
membership, category headings, and a conservative direct-child heading cue.
The cue is heuristic and can misclassify ambiguous headings or omit a child
whose name lacks the category noun and explicit membership.

Diagram validation checks direction and source-supported step labels.
Prompt selection gives matched question parts priority and reserves context.
Malformed fences recover without losing supported prose. Voice cleanup
continues after caller cancellation. Settings drafts persist across reopening
and figure captions support short acronyms. Agent instructions were updated
for current owner-authorized provider decisions and staged-secret review.

The combined generation, orchestration, voice, and PostgreSQL topic suite
passed 634 tests with two warnings. Frontend tests passed 113 and the
production frontend build succeeded. A synthetic DOCX test recovered three
examples while excluding the unrelated Grid integration heading. On the
deployed backend, read-only Module 4 replay confirmed both wind turbine types,
exact offsets, and requested figures across all mark levels. The application
health endpoint returned HTTP 200. These checks do not establish accuracy for
all document structures. The larger repository review and GitHub push remain
separate from these fixes.

## Simple Language verification — 2026-11-26

The Simple Language path sends the question, requested depth, and selected
source units to the configured Groq provider. Rewrites are checked per unit.
The server assembles them in the selected source order and retains original
wording for omitted, unchanged, or unsupported rewrites. Original headings,
notation, and source links remain available. Automated checks for changes to
quantities, direction, and qualifications are heuristic.

The conversation integration suite passed 38 tests and the frontend suite
passed 117 tests. The local Docker build was deployed and verified through
an ngrok HTTPS tunnel. A synthetic renewable-energy document produced partial
rewrites at all three depths. A synthetic greenhouse-sensor document produced
two partial rewrites and one original-source fallback. An Original Passages
smoke test preserved all selected source offsets and three examples at every
depth. Unauthenticated document listing returned HTTP 401 through the tunnel.
