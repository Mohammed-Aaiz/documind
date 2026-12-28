# RAG evaluation pilot — 2 December 2026

## Status

**Incomplete; not suitable for publication as an effectiveness comparison.** No
current end-to-end DocuMind run, 20-document/100-question reviewed dataset,
full baseline comparison, ablation study, or independent human grading was
completed. No production source was modified and no paid API was used.

| Check | Result | Evidence and limits |
|---|---|---|
| Dataset preflight | PASS | 20 draft questions from one document bundle; 45 quoted spans match stored canonical text and hashes. The references remain unreviewed. |
| Historical capture mapping | PASS | 140 records matched their draft question strings. They are November controlled retrieval-only compositions, not current production answers. |
| Existing seven-adapter wiring self-check | PASS | Synthetic wiring check only; no neural retrieval or quality claim. |
| Current source-assembler replay | PASS as execution | Six historical-excerpt cases produced output. This does not run live ingestion, retrieval, or orchestration; original chunk metadata is incomplete. |
| Local Ragas installation | PASS with limits | Ragas 0.4.4 imported in isolated Python 3.11; `pip check` found no broken requirements. Freeze is recorded, but clean reinstall and hashes were not checked. |
| Ragas context metrics | DIAGNOSTIC ONLY | One unreviewed replay case with just one excerpt returned scores. Judge reliability is unvalidated; input was truncated and results cannot establish overall system quality. |
| Ragas answer metrics | FAIL | Faithfulness, answer relevancy and correctness encountered structured-output validation errors from the local 3B judge. Values are null. |
| 20 documents / 100 questions | BLOCKED | Rights-cleared collection and independent source/answer review remain outstanding. |
| New baseline and ablation comparison | NOT RUN | Needs isolated current-pipeline index and equivalent evaluation conditions. |
| Response/retrieval/processing latency | NOT MEASURED | Replay assembly time is not a substitute for these measurements. |
| Human academic quality / NHRS | NOT MEASURED | Independent human reviews are not available. |

The unanswerable U1 component replay returned text in both historical retrieval
arms. The replay bypasses the full answerability and conversation path; it is a
case to investigate with a current isolated end-to-end run, not a confirmed bug.

Full detailed JSON and CSV, including the one-case diagnostic values, failures
and timing, are in `results/ragas_pilot_20261202/`. The context scores are not
promoted into a results table: a one-item, unreviewed and truncated judge run
cannot support a useful effectiveness claim. Graphs and IEEE result tables are
therefore not generated. See `README.md` for reproduction and remaining work.

For Chapters 8–10, the defensible addition is: “An exploratory Ragas pilot was
prepared using 20 unreviewed questions from one educational source bundle. Source
span consistency was checked, and a one-case local judge trial exposed structured
output failures. These checks do not establish answer accuracy, retrieval
improvement, or general response performance.” Earlier results should retain
their original dates and conditions.
