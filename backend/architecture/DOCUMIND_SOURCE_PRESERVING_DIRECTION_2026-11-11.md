# Source-preserving answers and document structure — 2026-11-11

Status: DECIDED product direction as clarified by the owner; proposed design and
verification work, not implemented capability or authorization to change production,
models, data, schemas, or frozen evaluations. This later product direction supersedes
older descriptions of free-form generation as the desired primary answer experience;
those descriptions remain historical. It does not assert a provider decision.

## Architecture-wide redesign intent

The owner explicitly intends to change the entire DocuMind architecture to align
with this source-preserving document-intelligence direction. This is an
architecture-wide target, not a small optional addition to the existing generative
RAG pipeline. Reassess ingestion, document structure, indexing, retrieval, evidence
selection, answer presentation, interfaces and evaluation as a coherent system.
Preserve source integrity, access controls and user data throughout the transition.
The design, migration sequence, ownership, validation and rollback for each change
remain to be worked out; the target is not a claim that the redesign is implemented.

## Owner's objective

Answer using information in the selected documents, reducing the work of locating
it. Offer two presentation modes: (A) original source wording, assembled from
attributed passages without model rewriting, and (B) the same selected information
in simple language, without added facts. Simplification is constrained rewriting and
technically generates text; it must not become open-ended answer creation. Grounding
checks can detect some errors but cannot guarantee fidelity. Citations and original
evidence must remain inspectable in either mode.

Marks select evidence depth, not a generated answer template or guaranteed grade:

- 5: a source definition, approximately 35–50 words when available and natural,
  followed by source-supported main types where relevant.
- 10: that overview plus short source explanations of relevant types; around 10–30
  words per type is guidance, not a quota.
- 15: deeper source-backed classifications, explanations, examples and figures when
  relevant and present. Scope traversal to the question: a question about a single
  type does not require every sibling type.

Use complete meaningful passages, not hard word cuts; do not pad missing evidence,
invent a classification or claim completeness. A topic-level request may need
roughly 120–500 source words, but relevance, intact meaning and available source
content take precedence. Simple-language output may be shorter or longer. If evidence
is absent or source structure is uncertain, identify the gap or uncertainty.

## Proposed structure extraction milestone

The existing working tree includes structure-aware elements, heading paths and
chunking; the 2026-10-30 production record reports topic expansion. These facts do
not establish a verified arbitrary-depth hierarchy, exact PDF transcription, or the
two requested answer modes. The current Groq answer path is a separate implemented
behavior, not evidence that the new direction already works.

First freeze and measure the current pipeline under the existing benchmark protocol.
On a separate, permissioned development sample, inspect representative born-digital,
scanned/OCR, multicolumn, unheaded, repeated-heading and page-spanning documents.
Compare current extraction with a simple layout/heading baseline before proposing
changes. Hand-label structure and source spans independently: headings, parent-child
relationships, page and reading order, paragraphs, lists, tables, figures/captions
and cross-references. Record source revision and page, text and offsets where stable,
plus page regions for visual evidence. Treat OCR text as a transcription, not an
exact quote from the original PDF; expose uncertainty and the page image when text
fidelity cannot be established. Tables require headers and units; a figure reference
alone is not a textual explanation.

Evaluate heading and boundary detection, parent-child edge precision/recall,
reading-order accuracy, source-span fidelity, and coverage of required evidence by
mark level. Report missing, incorrect and uncertain links separately; record latency,
index size and failures by document type. Use reviewer agreement and adjudication,
separate documents for development and held-out evaluation, and report sample counts.
Set numeric acceptance thresholds before held-out scoring rather than inventing
results or claiming universal PDF support. Do not change existing benchmark
 denominators, H1–H4, dataset, or frozen configuration; any adaptation to these modes
needs a separate versioned protocol and comparison.

## Candidate retrieval and assembly — hypothesis only

Search within the user's authorized document selection for candidate sections and
passages, identify the requested scope, and expand through source-supported child
relationships only as useful for the chosen depth. Rank/select complete evidence
units with surrounding context, preserving source order and separate citations for
noncontiguous excerpts. Distinguish a source heading from a system-added label;
disclose omissions and do not present disjoint excerpts as one continuous quotation.
Verify cross-document and cross-section links instead of assuming them. If hierarchy
is weak, fall back to attributed local passages and report uncertainty instead of
traversing guessed links as fact.

Compare flat hybrid, parent/child and bounded hierarchical selection on the same
sample and resource budgets. Keep RER, NHRS and ECT1000 separate; source-text
fidelity, simplification fidelity, false associations and coverage by mark level are
additional outcomes. A prototype, model choice, thresholds, behavior when
simplification cannot be validated, and production migration require their own
decisions and evaluation. No novelty or improvement is claimed merely from combining
established techniques.