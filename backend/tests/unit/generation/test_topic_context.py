"""Topic expansion retains provenance and reports bounded/inferred coverage."""
from contextlib import asynccontextmanager
import json
from uuid import uuid4

import pytest

from chat.rag import SourceChunk
from generation.topic_context import assemble_topic_context, expand_topic_context, select_topic_heading_path


def seed(cid="last", **kw):
    return SourceChunk(cid, f"Exact original content for {cid}.", .91, "document-1", "manual.pdf", 12,
                       heading_path=("Calibration",), **kw)


def row(seed_id, cid, index, *, group="document-1:0", kind="section", total=None, content=None):
    content = content or f"Exact original content for {cid}."
    return dict(seed_id=seed_id, id=cid, content=content, page=index,
                heading_path=["Calibration"], section="Calibration", element_type="paragraph",
                token_count=None, chunker_version="structure-v2", chunk_index=index,
                group_id=group, context_kind=kind, total_bytes=total or len(content.encode()))


def test_late_match_recovers_a_complete_topic_and_keeps_its_graph_provenance():
    original = seed(knowledge_graph_path="Rig calibrates Sensor", knowledge_graph_quote="Exact original content for last.")
    rows = [row("last", str(i), i) for i in range(1, 12)] + [row("last", "last", 12)]
    total = sum(len(r["content"].encode()) for r in rows)
    for r in rows:
        r["total_bytes"] = total
    expanded, coverage = assemble_topic_context([original], rows)
    assert len(expanded) == 12 and coverage["status"] == "complete"
    assert [chunk.page for chunk in expanded] == list(range(1, 13))
    assert expanded[-1].knowledge_graph_path == original.knowledge_graph_path
    assert expanded[-1].chunk_id == original.chunk_id
    assert all(chunk.topic_context_complete for chunk in expanded)


def test_duplicate_seed_ranges_do_not_duplicate_passages():
    seeds = [seed("one"), seed("two")]
    rows = [row(s.chunk_id, cid, i, total=80) for s in seeds for i, cid in enumerate(("one", "two"), 1)]
    expanded, _ = assemble_topic_context(seeds, rows)
    assert [chunk.chunk_id for chunk in expanded] == ["one", "two"]


def test_distinct_occurrences_of_the_same_heading_keep_separate_groups():
    seeds = [seed("early"), seed("later")]
    rows = [row("early", "early", 1, group="document-1:0"),
            row("later", "later", 10, group="document-1:9")]
    expanded, coverage = assemble_topic_context(seeds, rows)
    assert coverage["groups"] == 2
    assert expanded[0].topic_context_id != expanded[1].topic_context_id


def test_byte_bound_does_not_drop_a_late_seed_in_an_already_seen_group():
    seeds = [seed("early"), seed("later")]
    rows = [row("early", "early", 1, total=1000), row("later", "early", 1, total=1000),
            row("later", "later", 20, total=1000)]
    expanded, coverage = assemble_topic_context(seeds, rows, max_bytes=10)
    assert {chunk.chunk_id for chunk in expanded} == {"early", "later"}
    assert coverage["status"] == "partial"
    assert not any(chunk.topic_context_complete for chunk in expanded)


def test_headingless_neighbours_never_claim_a_complete_topic():
    original = seed()
    expanded, coverage = assemble_topic_context([original], [row("last", "last", 12, kind="neighbour")])
    assert not expanded[0].topic_context_complete
    assert expanded[0].topic_context_kind == "neighbour"
    assert coverage["status"] != "complete"


def test_unexpanded_seed_prevents_global_complete_coverage():
    expanded, coverage = assemble_topic_context([seed("known"), seed("unknown")], [row("known", "known", 1)])
    assert {chunk.chunk_id for chunk in expanded} == {"known", "unknown"}
    assert coverage["status"] != "complete"


@pytest.mark.asyncio
async def test_expand_uses_one_parameter_bound_owner_scoped_request():
    owner, cid = str(uuid4()), str(uuid4())
    calls = []

    class Database:
        @asynccontextmanager
        async def begin_nested(self):
            yield

        async def execute(self, sql, params):
            calls.append((str(sql), params))
            class Result:
                def fetchall(self):
                    return [row(cid, cid, 12)]
            return Result()

    await expand_topic_context(Database(), owner, [seed(cid), seed(cid)])
    assert len(calls) == 1
    sql, params = calls[0]
    assert params["user_id"] == owner and cid in params["seed_ids"]
    assert owner not in sql and cid not in sql
    assert "d.user_id=CAST(:user_id AS uuid)" in sql


@pytest.mark.parametrize(("question", "expected"), [("Explain VAWT", ["VAWT"]), ("", None)])
@pytest.mark.asyncio
async def test_root_heading_prefix_is_bound_even_when_it_equals_seed_path(question, expected):
    cid = str(uuid4())
    calls = []

    class Database:
        @asynccontextmanager
        async def begin_nested(self):
            yield

        async def execute(self, sql, params):
            calls.append(params)
            class Result:
                def fetchall(self):
                    return []
            return Result()

    source = SourceChunk(cid, "A VAWT has a vertical rotor axis.", .9, "doc", "notes.pdf", 1,
                         heading_path=("VAWT",))
    await expand_topic_context(Database(), str(uuid4()), [source], question=question)
    assert json.loads(calls[0]["topic_paths"]).get(cid) == expected


def test_subject_words_split_across_headings_select_the_named_topic():
    assert select_topic_heading_path("Explain wind energy", ("Energy", "Wind", "Working steps")) == ("Energy", "Wind")
    assert select_topic_heading_path("Explain tidal energy", ("Energy", "Wind", "Working steps")) == ()


@pytest.mark.parametrize("parent", ["Wind Energy", "CONVERSION\nWind Energy"])
def test_broad_topic_uses_concise_parent_instead_of_definition_leaf(parent):
    leaf = "Wind energy is renewable energy captured from moving air."
    assert select_topic_heading_path("Explain wind energy with a neat diagram", (parent, leaf)) == (parent,)


@pytest.mark.parametrize("parent", ["Wind and tidal energy", "WIND TIDAL OCEAN THERMAL ENERGY"])
def test_broad_topic_does_not_expand_a_mixed_subject_parent(parent):
    leaf = "Wind energy is renewable energy captured from moving air."
    assert select_topic_heading_path("Explain wind energy with a neat diagram", (parent, leaf)) != (parent,)


def test_retrieved_formula_can_recover_its_named_wind_subtopic():
    parent = "Vertical Axis Wind Turbines (VAWT)"
    formula = "Wind energy → mechanical energy → electrical energy"
    assert select_topic_heading_path("Explain wind energy", (parent, formula)) == (parent,)


@pytest.mark.parametrize("parent", ["Wind and tidal energy systems (WTES)", "Tidal energy systems (TES)"])
def test_formula_cannot_expand_mixed_or_unrelated_named_subtopic(parent):
    formula = "Wind energy → mechanical energy → electrical energy"
    assert select_topic_heading_path("Explain wind energy", (parent, formula)) != (parent,)


def test_named_acronym_does_not_expand_a_different_turbine_on_shared_words():
    query = "Explain the working of Horizontal Axis Wind Turbines (HAWT) with a neat diagram."
    wrong_topic = (
        "CONVERSION\nVertical Axis Wind Turbines (VAWT): Less common, with blades perpendicular to the ground.",
        "Working steps",
    )
    assert select_topic_heading_path(query, wrong_topic) == ()


def test_named_acronym_recognizes_the_source_plural():
    query = "Explain HAWT working with a diagram."
    path = (
        "CONVERSION\n4. Gearbox increases speed: In conventional HAWTs, a gearbox increases rotational speed.",
        "Generator conversion",
    )
    selected = select_topic_heading_path(query, path)
    assert selected and selected[0] == path[0]


@pytest.mark.parametrize("leaf", [
    "1. Wind strikes the rotor : Wind approaches the vertically arranged blades or buckets.\n"
    "Depending on the type of VAWT, the rotor operates mainly using lift or drag forces .",
    "5. No continuous wind alignment is required : Since the rotor axis is vertical, the turbine\n"
    "can accept wind from different directions without a yaw mechanism.",
])
def test_full_vawt_question_recovers_parent_despite_partial_term_repetition_in_step(leaf):
    parent = ("CONVERSION\nVertical Axis Wind Turbines (VAWT) : Less common, with blades perpendicular to the\n"
              "ground.")
    question = "Explain Vertical Axis Wind Turbines (VAWT) with a neat diagram."
    assert select_topic_heading_path(question, (parent, leaf)) == (parent,)
@pytest.mark.asyncio
async def test_heading_only_focused_recovery_retains_broader_explanation(monkeypatch):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from uuid import uuid4
    from generation import topic_context
    from chat.rag import SourceChunk

    doc_a, doc_b, seed_id, other_id = (str(uuid4()) for _ in range(4))
    heading = SourceChunk(seed_id, "Wind energy", .9, doc_a, "a.pdf", 1,
                          heading_path=("Wind energy",), element_type="heading")
    explanation = SourceChunk(other_id, "Wind energy uses moving air to turn a rotor.", .8,
                              doc_b, "b.pdf", 1, heading_path=("Wind energy",))
    row = {"id": seed_id, "document_id": doc_a, "chunk_index": 0, "content": "Wind energy",
           "page": 1, "heading_path": ["Wind energy"], "section": "Wind energy",
           "element_type": "heading"}

    class DB:
        @asynccontextmanager
        async def begin_nested(self):
            yield

        async def execute(self, *args):
            return SimpleNamespace(fetchall=lambda: [row])

    monkeypatch.setattr(topic_context, "assemble_topic_context", lambda *args, **kwargs: ([heading, explanation], {"status": "partial"}))
    monkeypatch.setattr(topic_context, "_explanation_rows", lambda rows, subject: rows)
    result, _ = await topic_context.expand_topic_context(DB(), str(uuid4()), [heading, explanation], question="Explain wind energy")
    assert explanation in result
