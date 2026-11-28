# Exploratory audit and fresh-chat checks — 2026-11-11

Status: exploratory, single original session and four individual fresh-chat checks; not a benchmark or independent human grading. No general error rates or component-level causal claims follow. Times below are Asia/Kolkata. Exports are local user data in `C:/Users/moham/Downloads/`; they are not cleared for publication. Export filenames use UTC, while Windows displays local modification time. Exports preserve answers and source document/page references, not full passage text, detailed internal traces, mark setting, or per-turn timestamps.

## Original audit

The complete eight-turn original conversation is `documind-student-chat-2026-11-11-12-56-38.md` (exported 18:26:38). Student mode and 10 marks were visible. In order, with the previous review's informal ratings:

1. `with neat diagram explain wind energy` — 4/10; user-requested earlier question.
2. `Explain Vertical Axis Wind Turbines (VAWT) with a neat diagram.` — 5/10.
3. `what is kestrel field` — 0/10.
4. `what is power management.` — 2/10.
5. `what is tidal energy and explain its types.` — 4/10.
6. `what is ocean thermal energy conversion and explain its types.` — 1/10.
7. `For the Kestrel platform, what reference is used to calibrate the frame and which power rail supplies the IMU?` — 4/10.
8. `For the warehouse robot, what are the safety scanner and lidar maintenance intervals?` — 1/10.

Questions 2–6 were the five specifically requested by the user; 7–8 were added by the earlier reviewer. Question 1 was a separate prior user request, not a third reviewer-added question. The prior review's narrative and judgments are exploratory and should not be treated as measurements. The conversation export preserves its answers and displayed source document/page references; it does not preserve the displayed source passages or possible-figure details. Original timestamps and the exact document/index versions used at that time are not established by this export.

## Inputs identified at reproduction

The UI showed three searchable documents, Student workspace, 10 marks, and Groq hosted inference. Files in Downloads were hashed on 2026-11-11; matching these local files to the indexed bytes was not independently verified. Rights and permission to redistribute remain unverified.

| Local source | SHA-256 |
| --- | --- |
| `module 4.pdf` | `AA036C7F9EFDFB78F5EBABAF4B0747A629F5CD6EDF0EFD3BE7BB5C338504BD24` |
| `Field_Robotics_Deployment_and_Maintenance_Report(1).pdf` | `86885D39C170C69E37F091A2572B08BA9A1DC87475CADE8A3E6EFAF2E5383640` |
| `Autonomous_Warehouse_Robot_Operations_and_Maintenance_Report.pdf` | `2982C9BBBC90E8230720892895E74C9A82E094DF9A1EFC104C2205FB9545F0AA` |

Local checkout HEAD was `dc917cddb9ebef15fe50ced5102d03650222ae79` with substantial pre-existing uncommitted changes. No parity between that checkout and running server was established. The health endpoint reported Groq `openai/gpt-oss-20b` configured; that check did not establish availability or full runtime configuration.

## Fresh-chat observations

Each question was the first message in its own new Student chat with 10 marks and three searchable sources visible. Export times below are after completion and are not request timestamps. Exact final answers and source page references are in the named local exports.

| Question | Export in Downloads | Observation |
| --- | --- | --- |
| Kestrel field | `documind-student-chat-2026-11-11-12-55-32.md` | Answered about the robotics platform using the field report, model label `openai/gpt-oss-20b`. The previous VAWT answer did not recur in this no-history check. This does not reproduce the original VAWT-then-Kestrel sequence. |
| OTEC and types | `documind-student-chat-2026-11-11-12-55-58.md` | Did not refuse. It described closed and open cycles but omitted hybrid; a displayed page 22 passage explicitly described hybrid. Model label `openai/gpt-oss-20b`. The UI evidence alone cannot establish why hybrid was omitted. |
| Calibration and IMU rail | `documind-student-chat-2026-11-11-12-56-16.md` | Extractive fallback identified the reference rig and listed rail types, but did not identify the IMU supply rail. Five displayed passages included the calibration reference, a pointer to section 3, and general power management; none displayed the assignment. The UI note said the draft could not be safely grounded and was replaced with excerpts. |
| Warehouse intervals | `documind-student-chat-2026-11-11-12-57-04.md` | Did not refuse; answered 250 operating hours for the safety scanner and 300 for lidar, consistent with the prior review's source reading. Model label `openai/gpt-oss-20b`. |

For OTEC, displayed passage 1 defined OTEC (module page 19); passage 2 described closed cycle (page 20); passage 3 described hybrid as combining open and closed principles to produce electricity and freshwater (page 22); passage 4 described open cycle (page 21). This is a partial manual observation, not an exported exact passage trace. For the calibration case the UI explicitly warned that fallback excerpts might not cover all details.

## Trace and follow-up limitations

The exports preserve final response and displayed source page references. The UI inspection captured the observations above, but did **not** capture the complete candidate list and scores, reranker ordering/scores, exact final model prompt/context, raw generated drafts, complete verification decisions or fallback internals. Displayed passages are not proof of the full candidate pool or exact generation context. Do not infer which stage caused an omission or refusal from this record. Original displayed passages and all four complete reproduction traces remain outstanding.

Next: preserve complete per-stage traces under an owner-approved, privacy-conscious evaluation workflow, repeat the original VAWT-then-Kestrel sequence as well as the no-history control, and investigate calibration selection and OTEC evidence use from those traces. Make one targeted change only after the responsible stage is demonstrated; retest these development cases and reserve independent held-out material for evaluation. No production behavior or frozen benchmark was changed for this record.

## Sequential repeat — later on 2026-11-11

A fresh Student chat with 10 marks and three searchable documents was used for `Explain Vertical Axis Wind Turbines (VAWT) with a neat diagram.` followed by `what is kestrel field`. The exported final answers and source-page references are `C:/Users/moham/Downloads/documind-student-chat-2026-11-11-13-00-17.md` (exported 18:30:17 local). The second answer again consisted of VAWT/HAWT excerpts rather than the Kestrel platform. The answer was labeled `extractive-evidence-fallback`; the UI note said the configured answer model was unavailable and excerpts were used. The displayed sources placed VAWT material first, with a Kestrel report metadata passage also present. This single sequential repeat and the earlier separate no-history control suggest an association with the sequence; they do not isolate history, model availability, retrieval, or fallback as the cause. Candidate scores, exact prompt, draft and internal decisions were not captured for this run and cannot be reconstructed retrospectively.

Read-only inspection of the running database on 2026-11-11 matched the three local source hashes above to ready, embedding-ready documents under one owner. The recorded counts were 348 chunks for module 4, 34 for Kestrel and 12 for warehouse; all reported `chunk-v2-structure-tokens` and `pymupdf-1.28.2`. This verifies matching source hashes and recorded metadata, not a full graph, spatial or index snapshot. The later opt-in diagnostics were not loaded into the running server and cannot capture the completed runs. The isolated replay runner and its limitations are documented in `backend/evaluation/EXPLORATORY_TRACE_RUNNER.md`; no positive replay was performed in this record.
