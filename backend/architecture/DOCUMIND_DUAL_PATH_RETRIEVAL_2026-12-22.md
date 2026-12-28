# Layout aware retrieval and source backed graph paths

The owner requested visual evidence for tables, charts and multi-column documents, and asked DocuMind to traverse entity relations for questions such as “How does A connect to B through C?” This is a scoped update to existing ingestion, retrieval and source assembly. The project uses its existing encoders, PostgreSQL indexes and source contracts.

## Ingestion and routing

The text index stores dense embeddings and lexical search data. PDF ingestion also records tables, page regions, bounding boxes, column membership and reading order from native geometry or OCR. The visual index encodes bounded crops from the rendered page with the local CLIP encoder. Figures and tables have priority. When two or more text slots remain on a page with detected left and right columns, the crop selection reserves a slot for each column. Each crop carries its page and coordinates and includes any associated extracted labels or caption. Retrieved crops can recover the recorded column and reading order through their exact region IDs. CLIP compares the query against the pixels of those crops in a common embedding space.

During ingestion, the existing Groq extraction stage proposes subject–predicate–object triples. Accepted relations retain a verbatim quotation naming both entities, plus the source chunk, document and page. The entity graph uses these relations. The document structure graph separately records relationships such as adjacent chunks and shared headings.

| Question | Evidence discovery |
| --- | --- |
| Definition, summary, or conceptual explanation | Dense semantic retrieval with lexical search recovers text and relevant section context. |
| Named relationship or connection | Traverse the entity graph and recover the supporting passage for each relation. For an explicit path request, require both endpoints and any named intermediate. |
| Relationship plus explanation, or ambiguous intent | Search both text and graph when the router selects both. A graph miss can fall back to text retrieval. |
| Layout, figure, table, or chart | Add image region discovery when the local visual encoder and indexed regions are available. Preserve the boxes so the supporting evidence can be inspected on the page. |

All retrieval uses authenticated ownership. When the user selects documents, only those documents can supply evidence or link entities along a graph path. A verified graph trail means the retrieved quotes exist in the indexed sources. The graph does not infer causation or establish that extraction interpreted every predicate correctly. Visual similarity helps locate evidence. Chart values, table associations and reading order still depend on the extracted or measured evidence.

## Reason for the graph change

The previous graph walk treated each entity mentioned in the question as an independent seed. It ranked chunks by distance from a seed. Separate nearby edges could outrank a passage needed to connect the named endpoints, and reranking could drop part of a path. Recognized explicit path requests now look for a connected trail of up to three edges. Source assembly presents the supporting quotes in traversal order when they fit the requested depth. The ordinary neighborhood search still serves questions that name a topic without specifying endpoints. Entity matching requires exact normalized names. Aliases, missing or ambiguous entities, and edges outside the search limits can prevent a match. The existing document and crop limits bound indexing cost. The explicit graph search and assembly make no additional provider calls. Representative query latency was not measured.

[ColPali](https://arxiv.org/abs/2407.01449) reports document page retrieval on ViDoRe using multiple visual vectors and late interaction. The DocuMind implementation uses one CLIP vector per detected crop. [RouteRAG](https://aclanthology.org/2026.findings-acl.1502/) evaluates learned routing between text and graph retrieval. DocuMind uses its existing query rules and bounded search, so those papers support the design choices without supplying DocuMind performance measurements.

## Acceptance and evaluation

A functional fixture should recover both quotations for A → C → B even when a direct A → B edge exists. Remove C → B, place it outside the selected documents, or remove its source support, and the graph should report a miss. A small text reranking budget should still preserve every source of a complete chain. For visually structured PDFs, region coordinates must identify the crop that was embedded. Search should retain page geometry and keep reported chart facts tied to observed or measured evidence.

For a research comparison, first freeze the current pipeline and use the independently reviewed cases and unchanged scoring contract in [Benchmark Specification v1](DOCUMIND_BENCHMARK_SPECIFICATION_V1.md). Compare text-only, text plus entity graph, and text plus entity graph and visual regions under matched budgets. Report Required Evidence Recall (RER), Normalized Human Rubric Score (NHRS), and Evidence Coverage per 1,000 Context Tokens (ECT1000). Include route latency, incomplete paths and visual results on their own question subsets. Visual gains and improvements in multi-hop answer quality remain hypotheses pending the reviewed benchmark. The change is reversible in code and reuses the existing stored indexes.

## Verification

The focused unit suite passed 116 tests. It covered explicit path selection, missing or invalid hops, document scope, dense fallback, retention through reranking, exact answer offsets, visual question cues, and rendered crops from both columns. The integration suite passed 73 tests using isolated fixtures for graph security, ingestion and rebuild, workspace conversations, and image quantities. Both runs reported the existing pytest-asyncio fixture warning. A separate smoke check with the installed CLIP model encoded two synthetic PDF crops and one query into finite, unit-normalized 512-dimensional vectors. These checks establish mechanics under the tested conditions. They do not measure general retrieval quality or chart interpretation accuracy.

The live routing path opts into endpoint matching. The direct graph retrieval adapters used in the frozen research protocol keep their previous neighborhood search. Existing visual indexes retain their old crop sets until the documents are reprocessed. This change has not been deployed or tested against a live PostgreSQL corpus.
