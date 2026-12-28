"""Bounded, source-preserving selection; no model is used to assemble originals.

Offsets refer to stored chunk text, not PDF character positions. Heading paths
are extraction metadata, not a claim of independently reviewed topic structure.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Sequence

from generation import topic_context
from generation.topic_context import explanation_subject, select_topic_heading_path
from generation.planning import classify_question
from generation.types import EvidenceBlock
from generation.verification import content_tokens


ANSWER_WORD_TARGETS = {5: 110, 10: 140, 15: 170}
# A technical memory bound rather than a word quota. Small complete sections can
# answer directly, and several relevant clusters can exceed the old 1,000 words.
MAX_POOL_CHARACTERS = 128_000
WHOLE_SPAN_ALLOWANCE = 10

_STEP_NUMBER = re.compile(r"^\s*(\d{1,2})[.)]\s+")
_RUNNING_LINES = re.compile(r"(?m)^[ \t]*(?:(?i:module[ \t]+\d+)|CONVERSION)[ \t]*\r?(?:\n|$)")
_PROCESS_HEADING = re.compile(r"\b(?:working|operating|operation|steps?|procedure|process)\b", re.I)
_WORKING_PRINCIPLE = re.compile(r"\b(?:basic )?(?:working|operating) principle\b", re.I)
_NAMED_SUBJECT = r"[\w-]+(?:\s+[\w-]+){0,5}?"
_DEFINITION_LOCATION = re.compile(
    rf"(?:what is|define)\s+(?:the\s+)?({_NAMED_SUBJECT})\s*,?\s+and\s+"
    r"where does it (?:occur|take place)", re.I,
)
_TWO_DEFINITIONS = re.compile(
    rf"(?:what is|define)\s+(?:the\s+)?({_NAMED_SUBJECT})\s*,?\s+and\s+"
    rf"(?:what is|define)\s+(?:the\s+)?({_NAMED_SUBJECT})", re.I,
)
_NAMED_COMPARISON = re.compile(
    rf"(?:compare|contrast|(?:what (?:is|are) the )?differences? between)\s+"
    rf"(?:the\s+)?({_NAMED_SUBJECT})\s+(?:and|with|to|versus|vs\.?)\s+"
    rf"(?:the\s+)?({_NAMED_SUBJECT})", re.I,
)
_PROCESS_OUTCOME = re.compile(r"\b(?:converts?|transform\w*|turns?)\b[^.]{0,100}\binto\b", re.I)
_MECHANISM = re.compile(
    r"\b(?:working principle|operat\w*|converts?|produces?|rotat\w*|transfers?|"
    r"drives?|causes?|generates?|captures?|harvests?|harness\w*|uses?)\b|→|⇒|->", re.I,
)
_NATIVE_TYPE_LABEL = re.compile(r"^\s*([^.!?\n:]{3,100}\([A-Z][A-Z0-9]{1,12}\))\s*:\s*\S")
_ORG_LABEL = re.compile(
    r"^(?:types?|classification|categories|kinds|forms|definition|overview|introduction|"
    r"working|operation|process|steps?|principle|advantages|disadvantages|applications|"
    r"characteristics|examples|summary|conclusion|limitations)(?:\b|$)", re.I,
)
_GENERIC_TERMS = frozenset(
    "energy power system systems technology process method resource example examples type types"
    " define definition describe discuss explain list topic marks detail detailed neat diagram diagrams"
    " draw labelled labeled sketch figure".split()
)


def _is_explicit_definition(text: str, concepts: set[str]) -> bool:
    tokens = set(content_tokens(text))
    if concepts and not concepts.intersection(tokens):
        return False
    return bool(re.search(
        r"\b(?:is|are|means|refers to|denotes|is defined as|are defined as)\b",
        text,
        re.IGNORECASE,
    ))


def _part_patterns(question: str) -> list[tuple[str, re.Pattern]]:
    """Recognize a few explicit two-part forms with exact source anchors."""
    question = topic_context.without_diagram_format(question)
    location = _DEFINITION_LOCATION.fullmatch(question)
    definitions = _TWO_DEFINITIONS.fullmatch(question)
    comparison = _NAMED_COMPARISON.fullmatch(question)
    match = location or definitions or comparison
    if not match:
        return []
    subjects = tuple(" ".join(item.split()) for item in match.groups())
    if any(re.search(r"\b(?:and|or|the first|the second|the two|such|this|that|these|those|them)\b", item, re.I)
           for item in subjects) or len({item.casefold() for item in subjects}) != len(subjects):
        return []
    wording = [r"\s+".join(map(re.escape, item.split())) for item in subjects]
    if comparison:
        return [(f"Explain {name}", re.compile(rf"\b{terms}\b", re.I)) for name, terms in zip(subjects, wording)]
    parts = [(f"What is {name}?", re.compile(
        rf"^\s*(?:the\s+)?{terms}\s+(?:is|are|means|refers to|denotes)\b", re.I,
    )) for name, terms in zip(subjects, wording)]
    if location:
        parts.append((f"Where does {subjects[0]} occur?", re.compile(
            rf"\b{wording[0]}\s+(?:primarily\s+)?(?:occurs?|takes? place|happens?)\s+(?:in|inside|within|at|on)\s+\w", re.I,
        )))
    return parts


@dataclass
class SourceAnswer:
    answer: str = ""
    sources: list[Any] = field(default_factory=list)
    blocks: list[EvidenceBlock] = field(default_factory=list)
    selection: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def _units(content: str, path: tuple[str, ...], element_type: str) -> list[tuple[int, int]]:
    # Chunk heading prefixes are indexing context, not a source sentence.
    prefix = " > ".join(path) + "\n\n" if path else ""
    start = len(prefix) if prefix and content.startswith(prefix) else 0
    if not start:
        # The chunker may shorten an indexing prefix to fit its token budget.
        for depth in range(1, len(path)):
            prefix = " > ".join(path[depth:]) + "\n\n"
            if content.startswith(prefix):
                start = len(prefix)
                break
    if (element_type in ("table", "table_row", "equation", "formula", "diagram", "figure")
            or "```" in content[start:]):
        return [(start, len(content))] if content[start:].strip() else []
    units = []
    # Single newlines often reflect PDF line wrapping. Split on paragraph or
    # list boundaries, retaining exact embedded newlines inside each sentence.
    boundaries = [start]
    # Keep running markers out of the excerpts without joining noncontiguous
    # text across one. Each returned offset still names an exact source span.
    for boundary in re.finditer(
        rf"{_RUNNING_LINES.pattern}|\n[ \t]*\n+|\n(?=[ \t]*(?:[-*•]|\d+[.)])\s+)",
        content[start:],
    ):
        boundaries.extend((start + boundary.start(), start + boundary.end()))
    boundaries.append(len(content))
    for left_boundary, right_boundary in zip(boundaries[::2], boundaries[1::2]):
        line_start = left_boundary
        line = content[left_boundary:right_boundary]
        for sentence in re.finditer(r"\S[\s\S]*?(?:(?<!\d)[.!?](?=\s+[A-Z0-9]|$)|$)", line):
            left, right = line_start + sentence.start(), line_start + sentence.end()
            while right > left and content[right - 1].isspace():
                right -= 1
            if right > left:
                units.append((left, right))
    return units


def _semantic_path(path: tuple[str, ...], root: tuple[str, ...]) -> tuple[str, ...]:
    """Ignore explicit organizational headings, without inventing child edges."""
    relative = []
    for label in path[len(root):]:
        normalized = re.sub(r"^\s*\d+(?:\.\d+)*[.)]?\s*", "", label).strip().casefold()
        if normalized in {"types", "categories", "kinds", "forms"}:
            continue
        if re.fullmatch(r"(?:types|categories|kinds|forms) of .+", normalized):
            subject = normalized.split(" of ", 1)[1]
            if subject in {item.casefold() for item in root}:
                continue
        relative.append(label)
    return tuple(relative)


def _focus_heading(chunk: Any, content: str) -> tuple[int, int] | None:
    """Recognize compact observed headings rather than extracted prose blocks."""
    if getattr(chunk, "element_type", None) != "heading":
        return None
    start = _after_running_prefix(content)
    body = content[start:].strip()
    if (not body or _STEP_NUMBER.match(body) or len(body.split()) > 7 or "\n" in body or re.search(r"[.!?→⇒]|->", body)
            or re.match(r"(?i)^(?:the|an?)\s+.+\b(?:is|are|converts?)\b", body)
            or body.casefold() == "conversion"):
        return None
    left = content.index(body, start)
    return left, left + len(body)


def _after_running_prefix(content: str) -> int:
    start = 0
    while marker := _RUNNING_LINES.match(content, start):
        start = marker.end()
    return start


def _claim_key(text: str) -> tuple[str, ...]:
    """Identify repeated generic conversion wording without changing the span."""
    if re.search(r"→|⇒|->", text):
        flow = re.sub(r"(?i)^.*?\bconversion of\s+", "", text)
        return ("flow", *content_tokens(flow))
    match = re.search(r"(?i)\b(?:converts?|transforms?)\s+(?:the\s+)?([^.!?]+?)\s+into\s+([^.!?]+?)\s*[.!?]?\s*$", text)
    if match:
        from_terms, to_terms = [set(content_tokens(value)) for value in match.groups()]
        subject = tuple(content_tokens(text[:match.start()]))
        if (subject and {"mechanical", "energy"} <= from_terms <= {"mechanical", "energy", "rotational"}
                and to_terms == {"electrical", "energy"}):
            return ("mechanical-to-electrical", *subject)
    return ("exact", " ".join(text.casefold().split()))


def _focused_units(content: str, path: tuple[str, ...], kind: str) -> list[tuple[int, int]]:
    units = _units(content, path, kind)
    if not path or not _STEP_NUMBER.match(path[-1]):
        return units
    # At a page break the parser may misclassify an entire working step as a
    # heading. The index then attaches that observed step to an incidental
    # running header. Preserve the exact numbered leaf, omitting the synthetic
    # ancestor separator and leaving genuine numbered body text alone.
    leaf = path[-1]
    for start in range(len(path)):
        prefix = " > ".join(path[start:]) + "\n\n"
        if not content.startswith(prefix):
            continue
        if any(_STEP_NUMBER.match(content[left:right]) for left, right in units):
            break
        offset = len(prefix) - 2 - len(leaf)
        return [(offset + left, offset + right) for left, right in _units(leaf, (), "paragraph")] + units
    return units


def _prefix_heading_span(content: str, path: tuple[str, ...], label: str) -> tuple[int, int] | None:
    """Recover one observed heading from its indexed prefix, never the path separator."""
    for size in range(len(path)):
        suffix = path[size:]
        prefix = " > ".join(suffix) + "\n\n"
        if label in suffix and content.startswith(prefix):
            index = suffix.index(label)
            start = sum(len(heading) + 3 for heading in suffix[:index])
            return start, start + len(label)
    return None


def _process_excerpt(pool, headings, target: int, *, prioritize_stages: bool = False) -> list:
    """Keep a native numbered process together, using only intact source sentences."""
    ordered = sorted(pool, key=lambda item: (item[0], item[4]))
    steps = []
    step_heading = None
    process_start = 0
    for index, unit in enumerate(ordered):
        rank = unit[0]
        heading = headings.get(rank)
        number = _STEP_NUMBER.match(unit[6])
        if not steps:
            if not number or int(number[1]) != 1 or not heading or not _PROCESS_HEADING.search(heading[6]):
                continue
            step_heading = heading
            process_start = index
        else:
            if not number and rank == steps[-1][0][0]:
                steps[-1].append(unit)
                continue
            if heading != step_heading or not number or int(number[1]) != len(steps) + 1:
                break
        steps.append([unit])
    if len(steps) < 3:
        return []

    # When the question names a sequence of stages, reserve the budget for
    # the procedure and its explanatory spans before any general background.
    chosen = [] if prioritize_stages else ordered[:process_start]
    active_headings = {headings[unit[0]][0]: headings[unit[0]] for unit in chosen if headings.get(unit[0])}
    active_headings[step_heading[0]] = step_heading

    def word_count(units):
        return sum(len(unit[6].split()) for unit in units)

    words = word_count(chosen) + word_count(active_headings.values())
    # Leave room for the process itself. Very long introductions use the
    # ordinary focused selector instead of splicing a partial numbered list.
    ceiling = target + WHOLE_SPAN_ALLOWANCE
    if words > ceiling // 2:
        return []
    outcome_step = next((index for index, step in enumerate(steps) if any(
        _PROCESS_OUTCOME.search(unit[6]) for unit in step)), None)
    added_steps = 0
    extras = []
    for index, step in enumerate(steps):
        # Include following sentences up to the first stated conversion outcome
        # in this step, so a concise process still reaches its result.
        take = 1
        if index == outcome_step:
            take = next(i + 1 for i, unit in enumerate(step) if _PROCESS_OUTCOME.search(unit[6]))
        size = word_count(step[:take])
        if words + size > ceiling:
            break
        chosen.extend(step[:take])
        extras.append(step[take:])
        words += size
        added_steps += 1
    if added_steps < 3 or (outcome_step is not None and added_steps <= outcome_step):
        return []
    for step in extras:
        for unit in step:
            size = word_count([unit])
            if words >= target or words + size > ceiling:
                break
            chosen.append(unit)
            words += size
    return chosen


def _assemble_graph_chain(chunks: Sequence[Any], marks: int, target: int) -> SourceAnswer:
    """Keep every retrieved path passage together in traversal order."""
    sources = list({str(chunk.chunk_id): chunk for chunk in chunks}.values())
    units = []
    path = getattr(sources[0], "knowledge_graph_path", None)
    for index, chunk in enumerate(sources, 1):
        content = str(chunk.content or "")
        quote = getattr(chunk, "knowledge_graph_quote", None)
        if not path or chunk.knowledge_graph_path != path or not quote or quote not in content:
            break
        start = content.index(quote)
        units.append({
            "source": index, "chunkId": str(chunk.chunk_id), "kind": "source_span",
            "start": start, "end": start + len(quote), "text": quote, "depth": 0,
            "headingPath": list(getattr(chunk, "heading_path", None) or ()),
            "chunkIndex": getattr(chunk, "chunk_index", None),
        })
    words = sum(len(unit["text"].split()) for unit in units)
    status = "complete"
    if len(units) != len(sources):
        status = "invalid_source"
    elif words > target + WHOLE_SPAN_ALLOWANCE:
        status = "length_limit"
    complete = status == "complete"
    selection = {
        "policy": "adaptive-source-depth-v3", "marks": marks, "units": units if complete else [],
        "wordCount": words if complete else 0,
        "answerStatus": "source_answer" if complete else "insufficient_evidence",
        "evidencePoolStatus": "sufficient" if complete else "insufficient",
        "answerLengthStatus": ("shorter_evidence" if words < target - WHOLE_SPAN_ALLOWANCE
                               else "within_target") if complete else "insufficient",
        "answerWordTarget": target, "evidencePoolWordCount": words,
        "knowledgeGraphChainStatus": status, "offsetBasis": "stored_chunk_text",
        "ordering": "graph_path", "coverage": "bounded_selection",
    }
    if not complete:
        warning = ("The complete relation path could not fit the requested answer depth."
                   if status == "length_limit" else "A relation path passage could not be matched to its source.")
        return SourceAnswer(selection=selection, warnings=[warning])
    blocks = [EvidenceBlock(index=unit["source"], content=unit["text"], chunk_id=str(chunk.chunk_id),
        document_id=str(chunk.document_id), document_name=chunk.document_name, page=chunk.page,
        heading_path=getattr(chunk, "heading_path", None), section=getattr(chunk, "section", None))
        for unit, chunk in zip(units, sources)]
    return SourceAnswer(answer="\n\n".join(f"{unit['text']} [{unit['source']}]" for unit in units),
        sources=sources, blocks=blocks, selection=selection,
        warnings=["The path passages preserve the stored source wording. Check the cited pages for context."])


def assemble_source_answer(question: str, chunks: Sequence[Any], marks: int) -> SourceAnswer:
    """Narrow a relevant pool by topic coverage, then choose intact source spans."""
    target = ANSWER_WORD_TARGETS.get(marks, ANSWER_WORD_TARGETS[10])
    chain = [chunk for chunk in chunks if getattr(chunk, "knowledge_graph_complete_chain", False)]
    if chain:
        return _assemble_graph_chain(chain, marks, target)
    result = SourceAnswer()
    ceiling = target + WHOLE_SPAN_ALLOWANCE
    intent = classify_question(question)
    # Topic recovery provides stable ids for counted examples and leaves raw
    # labels/offsets intact for the assembler to verify.
    count = topic_context.requested_examples(question)
    required_parts = _part_patterns(question)
    direct_subject = topic_context.definition_subject(question)
    subject = (topic_context.example_subject(question) if count is not None
               else explanation_subject(question) or direct_subject)
    definition_pattern = None
    if direct_subject:
        named_words = r"\s+".join(map(re.escape, direct_subject.split()))
        definition_pattern = re.compile(rf"^\s*(?:the\s+)?{named_words}\s+"
                                        r"(?:is|are|means|refers to|denotes)\b", re.I)
    example_chunks = [chunk for chunk in chunks if getattr(chunk, "topic_context_kind", None) == "adaptive_topic"]
    focused = [chunk for chunk in chunks if getattr(chunk, "topic_context_kind", None) == "focused_section"]
    focus = bool(subject and (example_chunks or focused))
    if count is not None:
        chunks = example_chunks
    elif focus:
        chunks = focused
    terms = set(content_tokens(question)) - set("explain describe define discuss list topic types marks detail detailed".split())
    decisive_terms = terms - _GENERIC_TERMS
    roots: dict[str, list[tuple[str, ...]]] = {}
    for chunk in chunks:
        path = tuple(getattr(chunk, "heading_path", None) or ())
        root = select_topic_heading_path(subject or question, path)
        if root:
            roots.setdefault(str(chunk.document_id), []).append(root)
    # A parent requested by name scopes descendants; unrelated siblings are not
    # brought in just because the broader chapter happens to match one word.
    for doc, values in roots.items():
        roots[doc] = list(dict.fromkeys(values))
    selected: list[dict] = []
    seen: set[tuple[str, str]] = set()
    total_words = 0
    omitted = 0
    definition_intent = intent == "definition"
    definition_terms = set(content_tokens(question)) - {
        "what", "is", "are", "define", "definition", "meaning", "of", "does", "mean"
    }
    from generation.query_router import is_relational_query
    relation_intent = is_relational_query(question)

    def priority(candidate):
        """Prefer requested definitions and actual relation-supporting spans.

        A graph label is not sufficient: the quotation must occur verbatim in
        this chunk, and this whole source unit must overlap that quotation.
        """
        _, chunk, _, _, start, end, text, kind = candidate
        quote = getattr(chunk, "knowledge_graph_quote", None)
        content = str(getattr(chunk, "content", "") or "")
        location = content.find(quote) if quote and relation_intent else -1
        supports_relation = (location >= 0 and start is not None and end is not None
                             and start < location + len(quote) and end > location)
        if focus and kind == "source_span":
            lead = bool(subject and re.match(rf"\s*{re.escape(subject)}\s+(?:is|are|means|refers to)\b", text, re.I))
            # The process summary and conversion outcome come before narrow
            # implementation details, benefits and drawbacks.
            flow = len(re.findall(r"→|⇒|->", text)) >= 2
            outcome = bool(re.search(r"\b(?:converts?|transform\w*|turns?)\b[^.]{0,100}\binto\b", text, re.I))
            return (0 if lead else 1 if flow else 2 if outcome else 3, 0)
        return (0 if definition_intent and kind == "source_span" and _is_explicit_definition(text, definition_terms) else 1,
                0 if supports_relation else 1)
    structured = focus
    candidates = []
    headings = {}
    cluster_by_rank = {}
    cluster_headings = {}
    cluster_names = {}
    native_types = set()
    active_headings = {}
    active_types = {}
    observed_paths = {}
    # Recovered topic chunks expose persisted document order. Legacy chunks
    # fall back to page and retrieval order without asserting exact positioning.
    document_order = {str(chunk.document_id): index for index, chunk in reversed(list(enumerate(chunks)))}
    ordered_chunks = sorted(enumerate(chunks), key=lambda pair: (
        document_order[str(pair[1].document_id)], getattr(pair[1], "page", None) or 0,
        getattr(pair[1], "chunk_index", None) if getattr(pair[1], "chunk_index", None) is not None else pair[0]))
    for rank, (_, chunk) in enumerate(ordered_chunks):
        doc = str(chunk.document_id)
        content = str(chunk.content or "")
        graph_quote = getattr(chunk, "knowledge_graph_quote", None)
        if graph_quote and graph_quote not in content:
            # An invented graph quotation must never escape in the returned
            # provenance, even if its passage ranked well on other signals.
            continue
        path = tuple(getattr(chunk, "heading_path", None) or ())
        matching = [root for root in roots.get(str(chunk.document_id), []) if path[:len(root)] == root]
        root = min(matching, key=len) if matching else ()
        if not focus and roots and path and not matching:
            continue
        relative_path = _semantic_path(path, root) if root else ()
        depth = len(relative_path)
        if root:
            structured = True
        kind = str(getattr(chunk, "element_type", "") or "")
        if kind in ("header", "footer") or _RUNNING_LINES.fullmatch(content.strip()):
            continue
        context_id = getattr(chunk, "topic_context_id", None)
        context_kind = getattr(chunk, "topic_context_kind", None)
        segment = (doc, context_id if focus else root)
        child = next((label for label in relative_path
                      if not _ORG_LABEL.match(label.strip()) and len(label.split()) <= 10
                      and not _STEP_NUMBER.match(label)), None)
        prefix_end = _after_running_prefix(content)
        type_match = _NATIVE_TYPE_LABEL.match(content[prefix_end:]) if focus else None
        body_offset = 0
        if type_match is not None:
            label = type_match[1].strip()
            left = content.index(label, prefix_end + type_match.start(1))
            body_offset = left + len(label)
            body_offset += len(content[body_offset:]) - len(content[body_offset:].lstrip(" :\t\r\n"))
            type_key = (*segment, label.casefold())
            active_types[segment] = type_key
            native_types.add(type_key)
            cluster_names[type_key] = label
            cluster_headings.setdefault(type_key, (rank, chunk, (doc,), 1,
                                                   left, left + len(label), label, "source_heading"))
            active_headings[segment] = cluster_headings[type_key]

        cluster = None
        if count is not None and context_kind == "adaptive_topic" and context_id:
            cluster = (doc, context_id)
            if path:
                label = child or path[0]
                cluster_names.setdefault(cluster, label.strip())
                offsets = _prefix_heading_span(content, path, label)
                if offsets:
                    left, right = offsets
                    cluster_headings.setdefault(cluster, (rank, chunk, (doc,), max(depth, 1),
                                                          left, right, content[left:right], "source_heading"))
        elif focus and segment in active_types:
            cluster = active_types[segment]
        elif child and root:
            cluster = (doc, root, child.casefold())
            cluster_names.setdefault(cluster, child)
        elif intent == "comparison" and root:
            cluster = (doc, root)
            cluster_names.setdefault(cluster, root[-1])
        cluster_by_rank[rank] = cluster

        heading = _focus_heading(chunk, content) if not body_offset else None
        if heading:
            start, end = heading
            label = content[start:end]
            observed_heading = (rank, chunk, (doc,), depth,
                                start, end, label, "source_heading")
            active_headings[segment] = observed_heading
            observed_paths[(doc, path)] = observed_heading
            if cluster and not _ORG_LABEL.match(label):
                if cluster not in cluster_headings and context_kind == "adaptive_topic":
                    cluster_names[cluster] = label
                cluster_headings.setdefault(cluster, observed_heading)
            continue
        headings[rank] = active_headings.get(segment) if focus else next(
            (observed_paths[(doc, path[:size])] for size in range(len(path), 0, -1)
             if (doc, path[:size]) in observed_paths), None,
        )
        if root and len(path) > len(root) and not relative_path and kind == "heading":
            continue
        topic = (str(chunk.document_id), root, path, getattr(chunk, "topic_context_id", None))
        units = _focused_units(content, path, kind) if focus else _units(content, path, kind)
        for start, end in units:
            start = max(start, body_offset)
            if start >= end:
                continue
            text = content[start:end]
            if focus:
                continuation = re.match(r"\s*conversion[ \t]*\n", text, re.I)
                if continuation:
                    start += continuation.end()
                    text = content[start:end]
                if len(text.split()) < 5:
                    continue
            list_item = bool(re.match(r"(?:[-*•]|\d+[.)])\s+", text))
            # An unheaded list is selected only when the same source
            # passage anchors the requested topic. Do not infer a tree.
            anchor_terms = decisive_terms or terms
            local_anchor = bool(anchor_terms & set(content_tokens(content)))
            paragraph_start = content.rfind("\n\n", 0, start) + 2
            if paragraph_start == 1:
                paragraph_start = 0
            paragraph_end = content.find("\n\n", end)
            if paragraph_end < 0:
                paragraph_end = len(content)
            paragraph_terms = set(content_tokens(content[paragraph_start:paragraph_end]))
            minimum_matches = min(len(anchor_terms), 2) if definition_intent else 1
            paragraph_anchor = bool(anchor_terms) and len(anchor_terms & paragraph_terms) >= minimum_matches
            scoped_root = root
            if (definition_intent or subject) and decisive_terms and not (
                decisive_terms & set(content_tokens(" ".join(root)))
            ):
                scoped_root = ()
            explicit_part = any(pattern.search(text) for _, pattern in required_parts)
            if not focus and not scoped_root and not paragraph_anchor and not explicit_part and not (
                list_item and local_anchor and not definition_intent
            ):
                continue
            unit_topic = topic
            if list_item and not focus:
                unit_topic = (*topic, start)
                if intent == "enumeration" and count is None:
                    # A name/list prompt does not need the explanation for
                    # a clearly delimited item; explain prompts do.
                    delimiter = re.search(r":|\s[–—]\s", text)
                    if delimiter:
                        end = start + delimiter.start()
                        text = content[start:end]
            candidates.append((rank, chunk, unit_topic, depth, start, end, text, "source_span"))
    if definition_intent or relation_intent or focus:
        # Only reorder exact source units. A definitional cue never creates or
        # rewrites a definition, and requires overlap with the asked concept.
        candidates.sort(key=priority)

    # Build a broad, relevant evidence pool from whole units. This intermediate
    # pool is intentionally distinct from the concise final response.
    first, rest, topics = [], [], set()
    for candidate in candidates:
        # Separate passages can describe different requested entities under the
        # same heading. Give each relevant chunk one turn before revisiting a
        # long passage, so the first chunk cannot consume the entire pool.
        key = (candidate[2], str(candidate[1].chunk_id))
        (rest if key in topics else first).append(candidate)
        topics.add(key)
    pool = []
    pool_words = 0
    pool_chars = 0
    for candidate in first + rest:
        rank, chunk, topic, depth, start, end, text, kind = candidate
        fingerprint = (str(chunk.document_id), text)
        if fingerprint in seen:
            continue
        if len(text) > 12000 or pool_chars + len(text) > MAX_POOL_CHARACTERS:
            omitted += 1
            continue
        seen.add(fingerprint)
        pool_words += len(text.split())
        pool_chars += len(text)
        pool.append(candidate)
    if focus:
        pool.sort(key=lambda item: (*priority(item), item[0], item[4] or 0))
    elif definition_intent or relation_intent:
        pool.sort(key=priority)

    by_topic = {}
    for candidate in sorted(pool, key=lambda item: (item[0], item[4])):
        cluster = cluster_by_rank.get(candidate[0])
        if cluster:
            by_topic.setdefault(cluster, []).append(candidate)
    # Repeated headings from multiple PDFs do not count as different examples.
    groups = {}
    topic_names = set()
    for key, group in by_topic.items():
        label = cluster_names.get(key, "").strip()
        normalized = " ".join(content_tokens(label))
        if not normalized or count is not None and normalized in topic_names:
            continue
        groups[key] = group
        topic_names.add(normalized)
        if count is not None and len(groups) >= count:
            break
    include_topics = bool(groups and (count is not None or intent in ("explanation", "enumeration", "comparison")))
    chosen = []
    selected_spans = set()
    selected_claims = set()
    selected_headings = set()
    covered = set()

    def identity(item):
        return (str(item[1].chunk_id), item[4], item[5])

    def add(candidate, *, extra_allowance=0):
        """Spend the word budget on whole passages and their observed headings."""
        nonlocal total_words
        cluster = cluster_by_rank.get(candidate[0])
        label = cluster_headings.get(cluster)
        nearby = headings.get(candidate[0])
        entries = []
        heading_keys = set()
        for item in (label, nearby, candidate):
            if item is None or identity(item) in selected_spans or any(identity(item) == identity(entry) for entry in entries):
                continue
            if item[7] == "source_heading" and item[0] > candidate[0]:
                continue
            if item[7] == "source_span" and _claim_key(item[6]) in selected_claims:
                continue
            if item[7] == "source_heading":
                key = (cluster, tuple(content_tokens(item[6])))
                if key in selected_headings or key in heading_keys:
                    continue
                heading_keys.add(key)
            entries.append(item)
        if not entries or entries[-1] != candidate:
            return False
        words = sum(len(item[6].split()) for item in entries)
        if total_words + words > ceiling + extra_allowance:
            return False
        for item in entries:
            selected_spans.add(identity(item))
            if item[7] == "source_span":
                selected_claims.add(_claim_key(item[6]))
            else:
                selected_headings.add((cluster, tuple(content_tokens(item[6]))))
        chosen.extend(entries)
        total_words += words
        if cluster and candidate[7] == "source_span":
            covered.add(cluster)
        return True

    def excerpt(candidate):
        # Isolated explanatory points are exact excerpts; the source numbering
        # stays intact only in a consecutive, explicitly selected procedure.
        if intent != "enumeration" and (number := _STEP_NUMBER.match(candidate[6])):
            rank, chunk, topic, depth, start, end, text, kind = candidate
            return (rank, chunk, topic, depth, start + number.end(), end, text[number.end():], kind)
        return candidate

    depth_limit = {5: 1, 10: 3, 15: 8}.get(marks, 3)
    for _, pattern in required_parts:
        if any(pattern.search(item[6]) for item in chosen if item[7] == "source_span"):
            continue
        for item in sorted((item for item in pool if pattern.search(item[6])), key=lambda item: len(item[6].split())):
            if add(excerpt(item), extra_allowance=35):
                break
    direct_definition = next((item for item in pool if definition_pattern and definition_pattern.match(item[6])), None)
    process = []
    if focus and not include_topics and not direct_definition:
        process = _process_excerpt(pool, headings, target,
                                   prioritize_stages=topic_context.requests_process_stages(question))
    if direct_definition and add(direct_definition, extra_allowance=35):
        # A definition can stand on its own. Retain its immediate explanatory
        # continuation and short, balanced subtype descriptions where present.
        companion = next((item for item in pool if item[0] == direct_definition[0]
                          and item[4] > direct_definition[5]
                          and not str(item[1].content)[direct_definition[5]:item[4]].strip()
                          and re.match(r"(?:It|They|This)\b", item[6], re.I)), None)
        if companion:
            add(companion)
        if marks >= 10:
            principle = next((item for item in pool if _WORKING_PRINCIPLE.search(item[6])), None)
            if principle:
                add(excerpt(principle))
        type_leads = [excerpt(group[0]) for key, group in groups.items() if key in native_types]
        if len(type_leads) >= 2:
            cost = sum(len(item[6].split()) + sum(len(heading[6].split()) for heading in (
                cluster_headings.get(cluster_by_rank[item[0]]), headings.get(item[0]),
            ) if heading) for item in type_leads)
            if total_words + cost <= ceiling:
                for item in type_leads:
                    add(item)
    elif process:
        for candidate in process:
            add(candidate)
    elif not required_parts or intent == "comparison":
        # Lead with the actual definition when available. Reserve the shortest
        # supported explanation for each requested example before taking detail.
        if count is None and (definition_intent or intent == "explanation"):
            exact_definition = next((item for item in pool if item[7] == "source_span"
                and ((subject and re.match(rf"\s*{re.escape(subject)}\s+(?:is|are|means|refers to)\b", item[6], re.I))
                     or (definition_intent and _is_explicit_definition(item[6], definition_terms)))), None)
            if exact_definition:
                add(exact_definition, extra_allowance=35)
        if include_topics:
            if count is None and intent == "explanation":
                flow = next((item for item in pool if len(re.findall(r"→|⇒|->", item[6])) >= 2
                             and not _STEP_NUMBER.match(item[6])), None)
                if flow:
                    add(flow)
            topic_details = []
            for key, group in groups.items():
                if not focus:
                    shallow = [item for item in group if item[3] <= depth_limit]
                    if shallow:
                        group = shallow
                if intent == "enumeration" and key in cluster_headings:
                    if add(cluster_headings[key]):
                        covered.add(key)
                    continue
                explanations = [item for item in group
                                if _MECHANISM.search(item[6]) and not item[6].rstrip().endswith(":")
                                and not (count is None and len(re.findall(r"→|⇒|->", item[6])) >= 2)]
                if count is not None:
                    explanations.sort(key=lambda item: len(item[6].split()))
                introductory = group[0]
                leads = [introductory] if (count is None and intent == "explanation"
                                           and not _STEP_NUMBER.match(introductory[6])) else []
                for candidate in (*leads, *explanations, *group):
                    if (len(candidate[6].split()) >= 3 and not candidate[6].rstrip().endswith(":")
                            and add(excerpt(candidate))):
                        break
                if count is None:
                    topic_details.append(explanations)
            # Keep room for every sibling's first supported point before
            # adding a second mechanism from any single section.
            for details in topic_details:
                for candidate in details:
                    if add(excerpt(candidate)):
                        break

        # Rotate over the supported topic pools for additional detail rather
        # than letting the longest section consume all remaining answer space.
        scoped = set(groups)
        ordered = []
        for item in pool:
            key = cluster_by_rank.get(item[0])
            if count is not None and key not in scoped:
                continue
            if include_topics and intent == "enumeration" and key in covered:
                continue
            if not focus and item[3] > depth_limit:
                continue
            if identity(excerpt(item)) in selected_spans or item[6].rstrip().endswith(":"):
                continue
            ordered.append(item)
        if include_topics and intent != "enumeration":
            queues = {}
            for item in ordered:
                queues.setdefault(cluster_by_rank.get(item[0]), []).append(item)
            ordered = []
            for offset in range(max(map(len, queues.values()), default=0)):
                for queue in queues.values():
                    if offset < len(queue):
                        ordered.append(queue[offset])
        for candidate in ordered:
            if total_words >= target:
                break
            add(excerpt(candidate))
        if not chosen and count is None and ordered:
            # Prefer a complete long sentence over an empty response when the
            # closest source-supported answer is just outside the soft target.
            for candidate in ordered:
                if add(excerpt(candidate), extra_allowance=35):
                    break

    chosen.sort(key=lambda item: (
        0 if definition_intent and item[7] == "source_span" and _is_explicit_definition(item[6], definition_terms) else 1,
        item[0], -1 if item[4] is None else item[4],
    ))
    source_indices: dict[str, int] = {}
    lines = []
    for rank, chunk, topic, depth, start, end, text, kind in chosen:
        identity = str(chunk.chunk_id)
        if identity not in source_indices:
            source_indices[identity] = len(result.sources) + 1
            result.sources.append(chunk)
        index = source_indices[identity]
        selected.append({"source": index, "chunkId": identity, "kind": kind,
                         "start": start, "end": end, "text": text, "depth": depth,
                         "headingPath": list(getattr(chunk, "heading_path", None) or ()),
                         "chunkIndex": getattr(chunk, "chunk_index", None)})
        lines.append(f"{text} [{index}]")
    for index, chunk in enumerate(result.sources, 1):
        # Simplifier sees only selected evidence, not discarded source content.
        body = "\n".join(unit["text"] for unit in selected if unit["source"] == index)
        result.blocks.append(EvidenceBlock(index=index, content=body, chunk_id=str(chunk.chunk_id),
            document_id=str(chunk.document_id), document_name=chunk.document_name, page=chunk.page,
            heading_path=getattr(chunk, "heading_path", None), section=getattr(chunk, "section", None)))
    covered_names = [cluster_names[key] for key in groups if key in covered]
    count_supported = count is None or len(covered_names) >= count
    question_part_coverage = [{"query": query, "covered": any(pattern.search(unit["text"])
                              for unit in selected if unit["kind"] == "source_span")}
                              for query, pattern in required_parts]
    missing_parts = [part["query"] for part in question_part_coverage if not part["covered"]]
    delivery_status = ("insufficient_requested_examples" if not count_supported else
                       "insufficient_question_parts" if missing_parts else
                       "source_answer" if lines else "insufficient_evidence")
    result.answer = "\n\n".join(lines) if delivery_status == "source_answer" else ""
    length_status = ("shorter_evidence" if total_words < target - WHOLE_SPAN_ALLOWANCE else
                     "whole_passage_over_target" if total_words > ceiling else "within_target")
    result.selection = {"policy": "adaptive-source-depth-v3", "marks": marks, "units": selected,
                        "wordCount": total_words, "answerStatus": delivery_status,
                        "evidencePoolStatus": "sufficient" if delivery_status == "source_answer" else "insufficient",
                        "answerLengthStatus": length_status,
                        "answerWordTarget": target,
                        "evidencePoolWordCount": pool_words,
                        "topicCoverage": {"requestedExamples": count, "coveredExamples": len(covered_names) if count is not None else None,
                                          "topics": covered_names},
                        "omittedUnits": omitted,
                        "hierarchy": "extracted_heading_paths" if structured else "unavailable",
                        "coverage": "bounded_selection", "offsetBasis": "stored_chunk_text", "ordering": "document_page_then_chunk_index_with_retrieval_fallback"}
    if question_part_coverage:
        result.selection["questionPartCoverage"] = question_part_coverage
    result.warnings = ["Excerpts preserve stored document text; extraction/OCR accuracy and complete topic coverage are not guaranteed."]
    if not count_supported:
        result.warnings.append(
            f"The selected sources supported {len(covered_names)} of the {count} requested distinct examples."
        )
    elif missing_parts:
        result.warnings.append("The selected sources did not provide a supported passage for every requested part.")
    elif not lines:
        result.warnings.append("No intact source passage was available to answer this question.")
    if not structured:
        result.warnings.append("A reliable matching topic hierarchy was unavailable; relevant local excerpts are shown.")
    if omitted:
        result.warnings.append("Some retrieved evidence was omitted for the requested depth or output budget.")
    return result
