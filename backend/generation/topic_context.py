"""Recover document topic context after small-chunk retrieval.

Sections are contiguous ranges in one authenticated owner's document. Repeated
headings in a later range never get joined to a previous topic. Persisted source
element membership recovers unheaded paragraphs; unknown metadata permits only
a labelled neighbour window, never a claim of completeness.
"""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import replace
from typing import Any, Sequence

from sqlalchemy import text

from chat.rag import SourceChunk, coerce_heading_path

MAX_CONTEXT_BYTES = 128_000
_MAX_EXAMPLE_BRANCHES = 12

_FORM_WORDS = frozenset("explain describe define discuss compare contrast evaluate what which how why with the a an of and or is are in for to its their following neat diagram diagrams draw sketch illustrate marks mark detail detailed working principle operation construction conversion".split())

_DIAGRAM_FORMAT = re.compile(r"\b(?:with|using)\s+(?:(?:a|an|neat|labelled|labeled|clear)\s+){0,4}diagrams?\b", re.I)
_EXPLAIN_SUBJECT = re.compile(r"\s*[,;:]?\s*(?:explain|describe)\s+(?:the\s+)?([\w-]+(?:\s+[\w-]+){0,5})[?.!]?\s*", re.I)
_DEPENDENT_EXPLANATION = re.compile(
    r"(?:explain|describe)\s+(?:the\s+)?(?P<topic>[\w-]+(?:\s+[\w-]+){0,5}?)"
    r"(?:,\s*|\s+and\s+)(?P<details>(?:its|their)\s+.+)", re.I,
)
_EXPLAIN_PROCESS = re.compile(
    r"(?:explain|describe)\s+(?:the\s+)?(?:working|operation|process)(?:\s+principle)?\s+of\s+"
    r"(?:the\s+)?(?P<topic>[\w-]+(?:\s+[\w-]+){0,5}?)(?P<stages>\s+from\s+.+\s+to\s+.+)?", re.I,
)
_DEPENDENT_CATEGORY = re.compile(
    r"(?:the\s+)?(?:\w+\s+)?(?:main\s+)?(?:types|forms|kinds|categories)\s+of\s+(.+)", re.I,
)
_DEFINITION_SUBJECT = re.compile(
    r"(?:what\s+is|define)\s+(?:the\s+)?([\w-]+(?:\s+[\w-]+){0,5})", re.I,
)
_BROAD_TOPIC_TERMS = frozenset("energy power system technology process method resource design application conversion".split())
_COUNT_WORDS = {name: i for i, name in enumerate(
    "one two three four five six seven eight nine ten eleven twelve".split(), 1
)}
_EXAMPLE_REQUEST = re.compile(
    r"^\s*(?:(?:explain|describe|identify|list|name|give|state)\s+)+(?:any\s+)?"
    r"(\d{1,2}|" + "|".join(_COUNT_WORDS) + r")\s+"
    r"(?:examples?|types?|forms?|kinds?|categories)\s+of\s+(?:the\s+)?"
    r"([\w-]+(?:\s+[\w-]+){0,7})[?.!]?\s*$", re.I,
)


def _example_request(question: str) -> tuple[int, str] | None:
    match = _EXAMPLE_REQUEST.fullmatch(_DIAGRAM_FORMAT.sub(" ", question))
    if not match:
        return None
    count_text, subject = match.groups()
    count = int(count_text) if count_text.isdecimal() else _COUNT_WORDS[count_text.casefold()]
    return (count, " ".join(subject.casefold().split())) if count else None


def requested_examples(question: str) -> int | None:
    """Return the explicit number of separate examples or types requested."""
    request = _example_request(question)
    return request[0] if request else None


def example_subject(question: str) -> str | None:
    request = _example_request(question)
    return request[1] if request else None


def explanation_subject(question: str) -> str | None:
    """Find a single named subject for a direct or same-subject explanation."""
    cleaned = without_diagram_format(question)
    dependent = _DEPENDENT_EXPLANATION.fullmatch(cleaned)
    match = dependent or _EXPLAIN_PROCESS.fullmatch(cleaned) or _EXPLAIN_SUBJECT.fullmatch(cleaned)
    if not match:
        return None
    subject = match.group(1).strip().casefold()
    terms = _normalized_terms(subject)
    if terms & {"and", "or", "versus", "vs", "working", "principle", "difference", "diagram"}:
        return None
    distinctive = terms - _BROAD_TOPIC_TERMS
    if not distinctive:
        return None
    if dependent:
        # A dependent clause can name the requested aspects of the same topic.
        # Never turn a request for a second independent subject into one root.
        for detail in re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+", dependent["details"], flags=re.I):
            if re.match(r"(?:its|their)\s+", detail, re.I):
                continue
            category = _DEPENDENT_CATEGORY.fullmatch(detail)
            if not category or not distinctive & _normalized_terms(category[1]):
                return None
    return subject


def definition_subject(question: str) -> str | None:
    """Return the named subject of a direct definition request."""
    match = _DEFINITION_SUBJECT.fullmatch(without_diagram_format(question))
    if not match:
        return None
    subject = " ".join(match[1].casefold().split())
    terms = _normalized_terms(subject)
    if terms & {"and", "or", "versus", "vs", "this", "that", "these", "those", "it"}:
        return None
    return subject if terms - _BROAD_TOPIC_TERMS else None


def requests_process_stages(question: str) -> bool:
    """Whether the question expressly asks for a sequence of stages."""
    match = _EXPLAIN_PROCESS.fullmatch(without_diagram_format(question))
    return bool(match and match["stages"])


def without_diagram_format(question: str) -> str:
    return _DIAGRAM_FORMAT.sub(" ", question).strip(" \t\r\n,:;.!?")


def _heading_subject(label: str) -> str:
    # Some PDF running headers are split across two blocks and attach a bare
    # continuation word to the first real heading on the page.
    return " ".join(re.sub(r"^\s*conversion\s*\n", "", label, flags=re.I).casefold().split()).rstrip(": ")


def _unlabelled_heading_subject(label: str) -> str:
    """Recognize an exact section title when its source uses list numbering."""
    return re.sub(r"^(?:\d{1,3}(?:\.\d{1,3})*[.)]\s+)", "", _heading_subject(label))


_EXPLANATION_SECTION = text(r"""
WITH anchor AS (
 SELECT c.document_id,c.chunk_index,c.page
 FROM document_chunks seed
 JOIN documents d ON d.id=seed.document_id
 JOIN document_chunks c ON c.document_id=d.id
 WHERE seed.id=CAST(:seed_id AS uuid) AND d.user_id=CAST(:user_id AS uuid)
   AND c.element_type='heading' AND c.chunk_index<=seed.chunk_index
   AND c.content=:heading
 ORDER BY c.chunk_index DESC LIMIT 1
)
SELECT c.id::text,c.document_id::text,c.content,c.page,c.heading_path,c.section,
       c.element_type,c.token_count,c.chunker_version,c.chunk_index
FROM anchor a JOIN document_chunks c ON c.document_id=a.document_id
WHERE c.chunk_index>=a.chunk_index
ORDER BY c.chunk_index,c.id LIMIT 240
""")


# A direct child heading sharing the category's final word can identify a
# subtype (for example, Solar Energy under Renewable Energy). This lexical
# cue is heuristic; explicit source membership or an examples heading gives
# stronger evidence, and names without the shared word need that evidence.
_EXAMPLE_SECTIONS = text(r"""
WITH scoped AS (
 SELECT c.id,c.document_id,c.chunk_index,c.content,c.page,c.heading_path,c.section,
        c.element_type,c.token_count,c.chunker_version,d.name AS document_name,
        ARRAY(SELECT trim(trailing ': ' from lower(regexp_replace(
            regexp_replace(btrim(value), '^(conversion[ \t]*\n\s*|[0-9]+[.)]\s*)', '', 'i'), '\s+', ' ', 'g')))
              FROM jsonb_array_elements_text(CASE WHEN jsonb_typeof(c.heading_path::jsonb)='array'
                        THEN c.heading_path::jsonb ELSE '[]'::jsonb END)) AS labels
 FROM documents d JOIN document_chunks c ON c.document_id=d.id
 WHERE d.user_id=CAST(:user_id AS uuid) AND d.embedding_status='ready'
   AND d.status IN ('ready','partial')
   AND (CAST(:document_ids AS jsonb)='null'::jsonb OR d.id::text IN (
     SELECT value FROM jsonb_array_elements_text(CASE WHEN jsonb_typeof(CAST(:document_ids AS jsonb))='array'
               THEN CAST(:document_ids AS jsonb) ELSE '[]'::jsonb END)))
), structural_members AS (
 SELECT c.*, branch.depth, branch.priority,
        c.labels[branch.depth] AS child, c.labels[1:branch.depth] AS branch_path
 FROM scoped c
 CROSS JOIN LATERAL (
   SELECT CASE WHEN c.labels[p.i+1] IN ('examples','types','kinds','forms','categories',
                  'examples of ' || :subject, 'types of ' || :subject, 'kinds of ' || :subject,
                  'forms of ' || :subject, 'categories of ' || :subject)
                 THEN p.i+2 ELSE p.i+1 END AS depth,
          CASE WHEN c.labels[p.i]<>:subject OR
                    c.labels[p.i+1] IN ('examples','types','kinds','forms','categories',
                       'examples of ' || :subject, 'types of ' || :subject, 'kinds of ' || :subject,
                       'forms of ' || :subject, 'categories of ' || :subject)
               THEN 0 ELSE 2 END AS priority
   FROM generate_subscripts(c.labels,1) p(i)
   WHERE c.labels[p.i] IN (:subject, 'examples of ' || :subject, 'types of ' || :subject,
                         'forms of ' || :subject, 'kinds of ' || :subject, 'categories of ' || :subject)
     AND p.i<cardinality(c.labels)
   ORDER BY p.i LIMIT 1
 ) branch
 WHERE c.element_type NOT IN ('header','footer')
), explicitly_named AS (
 SELECT DISTINCT c.document_id,c.labels[1:p.i] AS branch_path,p.i AS depth,c.labels[p.i] AS child
 FROM scoped c
 CROSS JOIN LATERAL regexp_split_to_table(c.content, '\n[ \t]*\n') paragraph(body)
 CROSS JOIN LATERAL regexp_match(
    regexp_replace(btrim(paragraph.body), '\s+', ' ', 'g'), :membership_pattern, 'i') member(parts)
 CROSS JOIN LATERAL generate_subscripts(c.labels,1) p(i)
 WHERE c.labels[p.i]=lower(btrim(member.parts[1]))
   AND c.labels[p.i] !~ '\m(and|or|versus)\M'
   AND c.element_type NOT IN ('header','footer')
   AND position(split_part(:subject, ' ', 1) in lower(c.content))>0
), explicit_members AS (
 SELECT c.*, member.depth, 1 AS priority,member.child,member.branch_path
 FROM explicitly_named member JOIN scoped c ON c.document_id=member.document_id
                                   AND c.labels[1:member.depth]=member.branch_path
 WHERE c.element_type NOT IN ('header','footer')
), named AS (
 SELECT DISTINCT ON(document_id,id,branch_path) * FROM (
    SELECT * FROM structural_members UNION ALL SELECT * FROM explicit_members
 ) branches ORDER BY document_id,id,branch_path,priority
), eligible AS (
 SELECT * FROM named
 WHERE (priority < 2 OR (priority = 2 AND child LIKE '% ' || split_part(:subject, ' ', array_length(string_to_array(:subject, ' '), 1))))
   AND child IS NOT NULL AND child<>:subject AND char_length(child) BETWEEN 2 AND 100
   AND child !~ '[.!?]$'
   AND child !~ '^(definitions?|introductions?|overview|working|principles?|mechanisms?|characteristics|features|advantages|disadvantages|benefits|limitations|applications|history|background|conclusions?|summary|references|factors)(\M|$)'
   AND child NOT IN ('examples','types','kinds','forms','categories')
), running_bytes AS (
 SELECT *, sum(octet_length(content)) OVER (PARTITION BY document_id,branch_path
        ORDER BY chunk_index,id) AS used_bytes
 FROM eligible
), bounded AS (
 SELECT * FROM running_bytes WHERE used_bytes<=:per_cluster_bytes
), branch_options AS (
 SELECT document_id,branch_path,child,MIN(priority) AS priority,MIN(chunk_index) AS first_index
 FROM bounded GROUP BY document_id,branch_path,child
 HAVING bool_or(element_type IS DISTINCT FROM 'heading' AND btrim(content)<>'')
), deduplicated AS (
 SELECT DISTINCT ON(child) * FROM branch_options ORDER BY child,priority,document_id,first_index
), chosen AS (
 SELECT * FROM deduplicated ORDER BY priority,document_id,first_index,child LIMIT :cluster_limit
)
SELECT source.id::text,source.document_id::text,source.document_name,source.chunk_index,source.content,
       source.page,source.heading_path,source.section,source.element_type,source.token_count,source.chunker_version,
       c.document_id::text || ':' || c.first_index::text || ':' || 'example' AS group_id
FROM chosen c JOIN bounded source ON source.document_id=c.document_id AND source.branch_path=c.branch_path
ORDER BY c.priority,c.document_id,c.first_index,source.chunk_index,source.id
""")


_PARENTHESIZED_ALIAS = re.compile(r"\(([A-Z][A-Z0-9]{1,8})\)")
_ALIAS_HEADING_WORDS = _FORM_WORDS | frozenset(
    "types forms kinds classes categories features characteristics advantages disadvantages "
    "benefits limitations applications components parts overview introduction steps procedure".split()
)


def _matches_alias_heading(label: str, aliases: dict[str, set[str]]) -> bool:
    for alias in aliases.keys() & _normalized_terms(label):
        expansion, parenthesis, _ = label.partition(f"({alias})")
        # An abbreviation can continue a section under an organizational
        # heading. A different named variant sharing that abbreviation cannot.
        if parenthesis and (not expansion.strip() or expansion.strip() in aliases[alias]):
            return True
        if not parenthesis and (_normalized_terms(label) - {alias} <= _ALIAS_HEADING_WORDS):
            return True
    return False


def _explanation_rows(rows: Sequence[Any], subject: str) -> list[dict]:
    """Keep a contiguous run of pages with subject evidence in their headings."""
    pages: dict[int, list[dict]] = {}
    for row in rows:
        item = dict(row._mapping) if hasattr(row, "_mapping") else dict(row)
        pages.setdefault(item["page"], []).append(item)
    subject_pattern = re.compile(rf"(?<!\w){re.escape(subject)}(?!\w)")
    aliases: dict[str, set[str]] = {}
    recovered: list[dict] = []
    section_roots: set[str] = {subject}
    for items in pages.values():
        # Validate continuity using nearby real subject labels on each page.
        # Numeric steps, long false headings and repeated running headers
        # cannot independently establish that a different page is on topic.
        labels = [line for item in items if item["element_type"] == "heading"
                  for line in [_heading_subject(item["content"])]
                  if 1 <= len(line.split()) <= 24 and not line.startswith(("[date]", "module "))]
        # Matching paths preserve continuity on text-only continuation pages.
        # A shared word (e.g. solar) cannot establish a new root (e.g. panel maintenance).
        matching = [label for label in labels if (subject_pattern.search(label) or _matches_alias_heading(label, aliases))
                    and not re.search(r"[,;]|\b(?:and|or|versus|compared to|unlike)\b", label)]
        path_match = any(
            _heading_subject(label) in section_roots
            for item in items for label in (coerce_heading_path(item.get("heading_path")) or ())
        )
        if recovered and not matching and not path_match:
            break
        section_roots.update(matching)
        for item in items:
            body = item["content"].strip()
            if item["element_type"] in ("header", "footer") or re.match(r"(?i)^(?:\[date\]|module\s+\d+$)", body):
                continue
            if body.casefold() == "conversion":
                continue
            path = coerce_heading_path(item.get("heading_path")) or ()
            title = _heading_subject(body)
            if (recovered and item["element_type"] == "heading" and len(path) == 1
                    and _heading_subject(path[0]) == title and title not in section_roots
                    and 1 <= len(title.split()) <= 12 and not re.search(r"[.!?]$|^\d+[.)]", title)):
                # A new standalone heading on the same page is a boundary
                # too. An incidental mention in its body cannot reopen it.
                return recovered
            recovered.append(item)
            # Only adopt documented aliases from headings in the current topic.
            if item["element_type"] == "heading" and (
                title in section_roots or any(_heading_subject(label) in section_roots for label in path)
            ):
                for match in _PARENTHESIZED_ALIAS.finditer(body):
                    expansion = _heading_subject(body[:match.start()])
                    if expansion:
                        aliases.setdefault(match[1].casefold(), set()).add(expansion)
    return recovered


async def expand_example_context(db, user_id: str, question: str,
                                 seeds: Sequence[SourceChunk], *,
                                 document_ids: Sequence[str] | None = None,
                                 max_bytes: int = MAX_CONTEXT_BYTES) -> tuple[list[SourceChunk], dict]:
    """Recover separate stated children of the requested parent in exact scope.

    Recover siblings from recorded heading ancestry or a positive membership
    definition naming the source heading. Divide the byte budget so later
    examples still have room when the first source section is long.
    """
    request = _example_request(question)
    if not request:
        return list(seeds), {"status": "not_requested"}
    count, subject = request
    limit = min(count, _MAX_EXAMPLE_BRANCHES)
    name = re.escape(subject).replace(r"\ ", " ")
    # Flat documents can state a membership explicitly in a positive
    # definition. Its subject must match an indexed heading exactly. A mere
    # category mention, contrast, hypothetical or negation cannot qualify it.
    membership_pattern = (
        r"^\s*([^.!?:;]{2,96}?)\s+(?:is|are)\s+(?:a|an)\s+"
        r"(?:form|type|kind|source|example)\s+of\s+" + name
        + r"(?:[.!,;:]|\s+(?:that|which|derived|harnessed|produced|generated|from|by|using|captured|obtained)\M|\s*$)"
    )
    async with db.begin_nested():
        result = await db.execute(_EXAMPLE_SECTIONS, {
            "subject": subject, "user_id": str(user_id), "cluster_limit": limit,
            "membership_pattern": membership_pattern,
            "document_ids": json.dumps(list(document_ids) if document_ids is not None else None),
            "per_cluster_bytes": max_bytes // limit,
        })
        rows = result.fetchall()

    existing = {str(seed.chunk_id): seed for seed in seeds}
    groups = set()
    clustered = []
    for raw in rows:
        row = dict(raw._mapping) if hasattr(raw, "_mapping") else dict(raw)
        chunk_id = str(row["id"])
        group = str(row["group_id"])
        groups.add(group)
        source = existing.get(chunk_id) or SourceChunk(
            chunk_id, row["content"], 0.0, str(row["document_id"]), row["document_name"], row["page"],
            heading_path=coerce_heading_path(row.get("heading_path")), section=row.get("section"),
            element_type=row.get("element_type"), token_count=row.get("token_count"),
            chunker_version=row.get("chunker_version"), retrieval_path="section",
        )
        clustered.append(replace(source, topic_context_id=group, topic_context_kind="adaptive_topic",
                                 topic_context_complete=False, chunk_index=row["chunk_index"]))
    # No fallback labels are synthesized from loosely related semantic hits.
    # Those hits may remain inspectable, but cannot count as examples.
    values = clustered or list(seeds)
    return values, {"status": "available" if groups else "unavailable", "strategy": "adaptive_examples",
                    "requestedExamples": count, "supportedExampleClusters": len(groups),
                    "groups": len(groups), "returnedChunks": len(values), "maxBytes": max_bytes}

_NAMED_ANCHORS = text("""
WITH subjects AS (
 SELECT upper(value) AS subject, ordinality AS subject_order
 FROM jsonb_array_elements_text(CAST(:subjects AS jsonb)) WITH ORDINALITY
), matches AS (
 SELECT c.id::text, c.document_id::text, d.name AS document_name,
        c.content,c.page,c.heading_path,c.section,c.element_type,c.token_count,c.chunker_version,
        s.subject_order,
        row_number() OVER (PARTITION BY s.subject
          ORDER BY CASE WHEN c.element_type='heading' THEN 0 ELSE 1 END,
                   length(c.content),c.document_id,c.chunk_index,c.id) AS match_rank
 FROM document_chunks c JOIN documents d ON d.id=c.document_id
 CROSS JOIN subjects s
 WHERE d.user_id=CAST(:user_id AS uuid) AND d.status='ready'
   AND length(c.content)<=400
   AND to_tsvector('english'::regconfig,c.content) @@ plainto_tsquery('english'::regconfig,s.subject)
   AND strpos(upper(c.content),'(' || s.subject || ')')>0
)
SELECT * FROM matches WHERE match_rank<=2 ORDER BY subject_order,match_rank
""")


async def add_named_topic_anchors(db, user_id: str, question: str,
                                  seeds: Sequence[SourceChunk]) -> list[SourceChunk]:
    """Recover exact subject definitions lost by a bounded neural candidate cut.

    The lookup is lexical and owner-bound. It does not invent a cosine score or
    change the original score when a matched definition is already a seed.
    """
    subjects = sorted(topic_acronyms(question), key=lambda value: question.casefold().find(value))[:4]
    if not subjects:
        return list(seeds)
    async with db.begin_nested():
        result = await db.execute(_NAMED_ANCHORS, {"subjects": json.dumps(subjects), "user_id": str(user_id)})
        rows = result.fetchall()
    originals = {str(seed.chunk_id): seed for seed in seeds}
    anchors, seen = [], set()
    for raw in rows:
        row = dict(raw._mapping) if hasattr(raw, "_mapping") else dict(raw)
        cid = str(row["id"])
        if cid in seen:
            continue
        anchors.append(originals.get(cid) or SourceChunk(
            cid, row["content"], 0.0, str(row["document_id"]), row["document_name"], row["page"],
            heading_path=coerce_heading_path(row.get("heading_path")), section=row.get("section"),
            element_type=row.get("element_type"), token_count=row.get("token_count"),
            chunker_version=row.get("chunker_version"), retrieval_path="structural",
            structural_relation="exact-subject-heading"))
        seen.add(cid)
    return anchors + [seed for seed in seeds if str(seed.chunk_id) not in seen]


def topic_acronyms(value: str) -> set[str]:
    """Recognize a named abbreviation, including its common plural form."""
    return {match.group(1).casefold() for match in re.finditer(r"\b([A-Z][A-Z0-9]{1,})(?:s)?\b", value)
            if match.group(1).casefold() not in _FORM_WORDS}


def _normalized_terms(value: str) -> set[str]:
    value = re.sub(r"\b([A-Z][A-Z0-9]{1,})s\b", lambda match: match.group(1), value)
    return set(re.findall(r"[a-z][a-z0-9]*", value.casefold()))


def select_topic_window_subject(question: str, heading_path: Sequence[str] | None) -> str | None:
    """Only a broad request for an explicitly named definition can use a window.

    This repairs legacy layouts whose body paragraphs were all classified as
    sibling headings. Specific component questions keep exact heading scope.
    """
    path = tuple(heading_path or ())
    if len(path) < 2 or not question:
        return None
    definition = re.search(r"\(([A-Z][A-Z0-9]{1,})\)", path[-1])
    if not definition:
        return None
    subject = definition.group(1)
    title_words = _normalized_terms(path[-1][:definition.end()]) - _FORM_WORDS
    from generation.provider_prompt import student_question_plan
    _, parts = student_question_plan(question)
    for request in parts or (question,):
        request = re.split(r"[.!?]", request, maxsplit=1)[0]
        words = _normalized_terms(request) - _FORM_WORDS
        if subject.casefold() in topic_acronyms(request) and words and words <= title_words:
            return subject
    return None

_TOPICS = text(r"""
WITH requested AS (
 SELECT value::uuid AS id,
        ARRAY(SELECT jsonb_array_elements_text(COALESCE(
            CAST(:topic_paths AS jsonb)->value, '[]'::jsonb))) AS parent_labels,
        CAST(:window_subjects AS jsonb)->>value AS window_subject
 FROM jsonb_array_elements_text(CAST(:seed_ids AS jsonb))
), owned AS (
 SELECT c.id,c.document_id,c.chunk_index,c.content,c.page,c.heading_path,c.section,
        c.element_type,c.token_count,c.chunker_version,
        CASE WHEN jsonb_typeof(c.heading_path::jsonb)='array'
             THEN c.heading_path::jsonb ELSE '[]'::jsonb END AS headings,
        CASE WHEN jsonb_typeof(c.source_element_indices::jsonb)='array'
             THEN c.source_element_indices::jsonb ELSE '[]'::jsonb END AS elements
 FROM document_chunks c JOIN documents d ON d.id=c.document_id
 WHERE d.user_id=CAST(:user_id AS uuid) AND c.document_id IN
       (SELECT p.document_id FROM document_chunks p JOIN requested r ON r.id=p.id)
), tagged AS (
 SELECT c.*, ARRAY(SELECT jsonb_array_elements_text(headings)) AS heading_labels,
        CASE WHEN jsonb_array_length(headings)>0 THEN headings
                  WHEN NULLIF(section,'') IS NOT NULL THEN jsonb_build_array(section)
                  WHEN jsonb_array_length(elements)>0 AND NOT EXISTS
                    (SELECT 1 FROM jsonb_array_elements(elements) e
                     WHERE jsonb_typeof(e.value)<>'number' OR e.value::text !~ '^[0-9]+$')
                    THEN jsonb_build_object('paragraph', elements)
                  ELSE NULL END AS topic
 FROM owned c
), seeds AS (
 SELECT c.*, CASE WHEN cardinality(r.parent_labels)>0
             AND c.heading_labels[1:cardinality(r.parent_labels)]=r.parent_labels
             THEN r.parent_labels ELSE NULL END AS parent_labels,
        CASE WHEN c.heading_labels=r.parent_labels
             AND r.window_subject ~ '^[A-Z][A-Z0-9]+$'
             AND c.heading_labels[cardinality(c.heading_labels)] ~ ('\(' || r.window_subject || '\)')
             THEN r.window_subject ELSE NULL END AS window_subject
 FROM tagged c JOIN requested r ON r.id=c.id
)
SELECT s.id::text AS seed_id, c.*, s.document_id::text || ':' || bounds.lo::text || ':' ||
       bounds.hi::text || ':' || COALESCE(to_jsonb(s.parent_labels)::text,s.topic::text,'neighbour') AS group_id,
       CASE WHEN s.window_subject IS NOT NULL THEN 'section_window'
            WHEN s.topic IS NULL THEN 'neighbour'
            WHEN jsonb_typeof(s.topic)='object' THEN 'paragraph' ELSE 'section' END AS context_kind
FROM seeds s
CROSS JOIN LATERAL (
 SELECT CASE WHEN s.window_subject IS NOT NULL THEN s.chunk_index-1
             WHEN s.topic IS NULL THEN s.chunk_index-2 ELSE COALESCE(MAX(p.chunk_index)
   FILTER (WHERE p.chunk_index<s.chunk_index),-1) END AS lo,
 CASE WHEN s.window_subject IS NOT NULL THEN LEAST(s.chunk_index+32,
          COALESCE(MIN(p.chunk_index) FILTER (WHERE p.chunk_index>s.chunk_index),s.chunk_index+32))
      WHEN s.topic IS NULL THEN s.chunk_index+2 ELSE COALESCE(MIN(p.chunk_index)
   FILTER (WHERE p.chunk_index>s.chunk_index),2147483647) END AS hi
 FROM tagged p WHERE p.document_id=s.document_id AND
   CASE WHEN s.window_subject IS NOT NULL THEN p.chunk_index>s.chunk_index AND NOT (
        -- A different explicitly named definition is a hard topic boundary.
        NOT EXISTS (SELECT 1 FROM regexp_matches(p.heading_labels::text, '\(([A-Z][A-Z0-9]+)\)', 'g') other
                    WHERE other[1]<>s.window_subject)
        AND (
          p.element_type IN ('header','footer') OR p.content ~* '^\s*(\[?date\]?|module\s+[0-9]+)'
          OR p.heading_labels::text ~* ('\m' || s.window_subject || 's?\M')
          OR p.content ~* ('\m' || s.window_subject || 's?\M')
          OR (p.heading_labels[1:cardinality(s.heading_labels)-1]=s.heading_labels[1:cardinality(s.heading_labels)-1]
              AND (p.content ~ '(?:^|\n|>\s*)[0-9]{1,2}[.)]\s'
                   OR p.content ~* '\m(working|steps?|principle|conversion)\M'
                   OR p.heading_labels[cardinality(p.heading_labels)] ~* '\m(working|steps?|principle|conversion)\M'
                   OR p.content ~ U&'(\2192|->|\21D2)'))
        ))
        WHEN s.parent_labels IS NOT NULL
        THEN p.heading_labels[1:cardinality(s.parent_labels)] IS DISTINCT FROM s.parent_labels
        ELSE p.topic IS DISTINCT FROM s.topic END
) bounds
CROSS JOIN LATERAL (
 SELECT bounded.* FROM (
   SELECT p.id, p.content, p.page, p.heading_path, p.section, p.element_type,
          p.token_count, p.chunker_version, p.chunk_index,
          SUM(octet_length(p.content)) OVER () AS total_bytes,
          SUM(octet_length(p.content)) OVER (ORDER BY p.chunk_index,p.id) AS cumulative_bytes
   FROM tagged p WHERE p.document_id=s.document_id
       AND p.chunk_index>bounds.lo AND p.chunk_index<bounds.hi
 ) bounded WHERE cumulative_bytes<=:max_bytes OR bounded.id=s.id
) c
ORDER BY s.id, c.chunk_index, c.id
""")


def select_topic_heading_path(question: str, heading_path: Sequence[str] | None) -> tuple[str, ...]:
    """Recover a named parent topic, not an unrelated chapter or generic term.

    Some parsers store each working step as a leaf heading. For a question about
    its parent, that exact leaf alone loses the rest of the process. Explicit
    topic words (or an acronym) select the best matching heading; a more
    specific leaf wins over its ancestor. An empty result keeps exact legacy
    matching. SQL bounds any selected prefix to one contiguous occurrence.
    """
    path = tuple(heading_path or ())
    if not path or not question:
        return ()
    requested_acronyms = topic_acronyms(question)
    if requested_acronyms and not requested_acronyms & _normalized_terms(" ".join(path)):
        return ()
    ignored = {"explain", "describe", "define", "discuss", "compare", "contrast", "evaluate",
               "what", "which", "how", "why", "with", "the", "a", "an", "of", "and", "or",
               "is", "are", "in", "for", "to", "its", "their", "following", "neat", "diagram",
               "diagrams", "draw", "sketch", "illustrate", "marks", "mark", "detail", "detailed"}
    def terms(text: str) -> set[str]:
        return _normalized_terms(text) - ignored
    query_terms = terms(question)
    if not query_terms:
        return ()
    # Legacy extraction often marks a definition sentence as a child heading.
    # If a concise ancestor already names the whole requested topic, repeating
    # those same words in the definition is not a reason to narrow the context
    # to that one sentence. Keep this conservative: a multi-subject chapter
    # title with several extra terms must not become the expansion boundary.
    if len(query_terms) >= 2:
        for depth, label in enumerate(path[:-1], 1):
            label_terms = terms(label)
            if query_terms <= label_terms and label_terms - query_terms <= {"conversion", "introduction", "overview", "section", "chapter"}:
                return path[:depth]
        # A formula may sit beneath a separately rooted named subtype rather
        # than the requested topic. Recover that subtype only when its heading
        # explicitly names an acronym and shares a question term, and the
        # formula itself names the entire topic. This does not scan sibling
        # topics; it only expands an already retrieved passage's own parent.
        if re.search(r"(?:[-=]+>|→|⇒)", path[-1]) and query_terms <= terms(path[-1]):
            distinctive = query_terms - {"energy", "system", "process", "technology", "method", "power", "conversion", "resource"}
            for depth, label in enumerate(path[:-1], 1):
                named_subject = label.split("(", 1)[0]
                if (re.search(r"\([A-Z][A-Z0-9]{1,}\)", label)
                        and not re.search(r"\b(?:and|or)\b|[,;/]", named_subject, re.I)
                        and distinctive & terms(named_subject)):
                    return path[:depth]
    matches = []
    prefix_terms: set[str] = set()
    for depth, label in enumerate(path, 1):
        label_terms = terms(label)
        prefix_terms.update(label_terms)
        overlap = query_terms & label_terms
        prefix_overlap = query_terms & prefix_terms
        acronyms = topic_acronyms(label)
        # Topic words can be split across labels (Energy > Wind > Steps).
        # Prefer the label's own subject match. A leaf that repeats only part
        # of the question must not beat its full-topic parent through inheritance.
        if overlap and (len(prefix_overlap) >= 2 or overlap & acronyms or label_terms == query_terms):
            matches.append((len(overlap), len(prefix_overlap), depth))
    if not matches:
        return ()
    return path[:max(matches)[2]]


def assemble_topic_context(seeds: Sequence[SourceChunk], rows: Sequence[Any], *,
                           max_bytes: int = MAX_CONTEXT_BYTES) -> tuple[list[SourceChunk], dict]:
    """Assemble exact chunks with their original identities and per-group coverage."""
    by_seed: dict[str, list] = {}
    for raw in rows:
        row = dict(raw._mapping) if hasattr(raw, "_mapping") else dict(raw)
        by_seed.setdefault(str(row["seed_id"]), []).append(row)
    originals = {str(seed.chunk_id): seed for seed in seeds}
    output, seen, groups = [], set(), {}
    used_bytes = 0
    missing = 0
    for seed in seeds:
        matches = by_seed.get(str(seed.chunk_id), [])
        if not matches:
            missing += 1
            if str(seed.chunk_id) not in seen:
                output.append(seed)
                seen.add(str(seed.chunk_id))
            continue
        group_id = str(matches[0]["group_id"])
        if group_id in groups:
            if str(seed.chunk_id) not in seen:
                output.append(replace(seed, topic_context_id=group_id, topic_context_complete=False,
                                      topic_context_kind=str(matches[0]["context_kind"])))
                seen.add(str(seed.chunk_id))
                groups[group_id] = False
            continue
        group = []
        for row in matches:
            cid = str(row["id"])
            if cid in seen:
                continue
            size = len(str(row["content"]).encode("utf-8"))
            # Matched seeds always survive the bound; expansion is optional.
            if used_bytes + size > max_bytes and cid not in originals:
                continue
            original = originals.get(cid)
            source = original if original is not None else SourceChunk(
                cid, row["content"], seed.score, seed.document_id, seed.document_name, row["page"],
                heading_path=coerce_heading_path(row.get("heading_path")), section=row.get("section"),
                element_type=row.get("element_type"), token_count=row.get("token_count"),
                chunker_version=row.get("chunker_version"), retrieval_path="section")
            source = replace(source, chunk_index=row.get("chunk_index"))
            group.append(source)
            seen.add(cid)
            used_bytes += size
        # A parent and a narrower seed can overlap. Already emitted passages
        # still cover this range; deduplication must not report them as missing.
        included = sum(len(str(row["content"]).encode("utf-8"))
                       for row in matches if str(row["id"]) in seen)
        total = int(matches[0]["total_bytes"])
        kind = str(matches[0]["context_kind"])
        complete = kind in ("section", "paragraph") and included >= total
        groups[group_id] = complete
        output.extend(replace(source, topic_context_id=group_id, topic_context_complete=complete,
                              topic_context_kind=kind) for source in group)
    complete_count = sum(groups.values())
    status = "complete" if groups and complete_count == len(groups) and not missing else "partial" if groups else "unavailable"
    return output, {"status": status, "groups": len(groups), "completeGroups": complete_count,
                    "returnedChunks": len(output), "maxBytes": max_bytes}


async def expand_topic_context(db, user_id: str, seeds: Sequence[SourceChunk], *,
                               question: str = "",
                               max_bytes: int = MAX_CONTEXT_BYTES) -> tuple[list[SourceChunk], dict]:
    """Fetch candidate sections in one database round trip, bounded by bytes."""
    ids, topic_paths, window_subjects = [], {}, {}
    subject = explanation_subject(question) or definition_subject(question)
    focus: tuple[str, str] | None = None
    for seed in seeds:
        if getattr(seed, "evidence_kind", "chunk") != "chunk":
            continue
        try:
            identifier = str(uuid.UUID(str(seed.chunk_id)))
            ids.append(identifier)
            path = coerce_heading_path(getattr(seed, "heading_path", None))
            if subject and focus is None:
                anchor = next((label for label in (path or ()) if _unlabelled_heading_subject(label) == subject), None)
                if anchor:
                    focus = (identifier, anchor)
            selected = select_topic_heading_path(question, path)
            if selected:
                topic_paths[identifier] = selected
                window_subject = select_topic_window_subject(question, path)
                if window_subject and selected == tuple(path or ()):
                    window_subjects[identifier] = window_subject
        except ValueError:
            continue
    if not ids:
        return list(seeds), {"status": "unavailable", "groups": 0, "completeGroups": 0,
                             "returnedChunks": len(seeds), "maxBytes": max_bytes}
    async with db.begin_nested():
        result = await db.execute(_TOPICS, {"seed_ids": json.dumps(list(dict.fromkeys(ids))),
                                          "topic_paths": json.dumps(topic_paths),
                                          "window_subjects": json.dumps(window_subjects),
                                          "user_id": str(user_id), "max_bytes": max_bytes})
        rows = result.fetchall()
    expanded, status = assemble_topic_context(seeds, rows, max_bytes=max_bytes)
    if not focus or not subject:
        return expanded, status
    async with db.begin_nested():
        result = await db.execute(_EXPLANATION_SECTION, {"seed_id": focus[0], "heading": focus[1],
                                                          "user_id": str(user_id)})
        focused_rows = _explanation_rows(result.fetchall(), subject)
    if not focused_rows:
        return expanded, status
    by_id = {str(item.chunk_id): item for item in expanded}
    focused = []
    used_bytes = 0
    group = f"{focused_rows[0]['document_id']}:{focused_rows[0]['chunk_index']}:explanation"
    document = next(seed for seed in seeds if str(seed.chunk_id) == focus[0])
    for row in focused_rows:
        size = len(row["content"].encode("utf-8"))
        if used_bytes + size > max_bytes:
            break
        used_bytes += size
        chunk_id = str(row["id"])
        chunk = by_id.get(chunk_id) or SourceChunk(
            chunk_id, row["content"], 0.0, str(row["document_id"]), document.document_name,
            row["page"], heading_path=coerce_heading_path(row.get("heading_path")),
            section=row.get("section"), element_type=row.get("element_type"),
            token_count=row.get("token_count"), chunker_version=row.get("chunker_version"),
            retrieval_path="section")
        focused.append(replace(chunk, topic_context_id=group, topic_context_kind="focused_section",
                               topic_context_complete=False, chunk_index=row["chunk_index"]))
    if not any(item.element_type != "heading" and item.content.strip() for item in focused):
        return expanded, status
    return focused, {"status": "partial", "strategy": "focused_explanation", "groups": 1,
                     "completeGroups": 0, "focusedChunks": len(focused), "returnedChunks": len(focused),
                     "maxBytes": max_bytes}
