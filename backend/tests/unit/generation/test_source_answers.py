"""Source assembly depth, scope, provenance and incomplete-structure behavior."""
import re
from dataclasses import replace

import pytest
from chat.rag import SourceChunk
from generation.source_answers import assemble_source_answer


def chunk(key, body, path):
    return SourceChunk(key, body, .9, "doc", "learning.pdf", 1, heading_path=path)


def test_counted_example_requires_a_validated_member():
    result = assemble_source_answer("Give one example of renewable energy", [
        chunk("history", "Renewable energy has a long history across many countries.",
              ("Renewable Energy", "History")),
    ], 5)

    assert not result.answer
    assert result.selection["answerStatus"] == "insufficient_requested_examples"


def test_conversion_claims_about_different_subjects_stay_in_the_answer():
    alternator = "The alternator converts mechanical energy into electrical energy."
    dynamo = "The dynamo converts mechanical energy into electrical energy."
    result = assemble_source_answer("Compare the alternator and dynamo", [
        chunk("a", alternator, ("Alternator",)),
        chunk("d", dynamo, ("Dynamo",)),
    ], 10)

    assert alternator in result.answer
    assert dynamo in result.answer


@pytest.fixture
def hierarchy():
    return [
        chunk("overview", "Machine learning studies how computers improve performance through experience. It uses observations to identify patterns and make predictions.", ("Machine Learning",)),
        chunk("supervised", "Supervised learning uses labelled examples to learn a mapping between inputs and outputs.", ("Machine Learning", "Supervised Learning")),
        chunk("classification", "Classification assigns an input to a category. For example, a classifier labels a message as spam or legitimate.", ("Machine Learning", "Supervised Learning", "Classification")),
        chunk("unsupervised", "Unsupervised learning discovers patterns in data without labelled target outputs.", ("Machine Learning", "Unsupervised Learning")),
        chunk("reinforcement", "Reinforcement learning uses rewards to learn which actions to take.", ("Machine Learning", "Reinforcement Learning")),
    ]


def selected_text(result):
    return "\n".join(unit["text"] for unit in result.selection["units"])


def test_marks_select_basic_facts_then_nested_examples(hierarchy):
    five, ten, fifteen = [assemble_source_answer("Explain machine learning", hierarchy, marks) for marks in (5, 10, 15)]
    for name in ("Supervised Learning", "Unsupervised Learning", "Reinforcement Learning"):
        assert name.casefold() in selected_text(five).casefold()
    assert "uses labelled examples" in selected_text(five)
    assert "uses labelled examples" in selected_text(ten)
    assert "Classification assigns" not in selected_text(five)
    assert "Classification assigns" in selected_text(ten)
    assert "Classification assigns" in selected_text(fifteen)
    assert "spam or legitimate" in selected_text(fifteen)
    assert five.selection["wordCount"] < ten.selection["wordCount"] <= fifteen.selection["wordCount"]
    assert all(result.answer and result.selection["evidencePoolWordCount"] < 600 for result in (five, ten, fifteen))


@pytest.mark.parametrize("marks", [5, 10, 15])
def test_every_excerpt_has_exact_stored_source_offsets(hierarchy, marks):
    result = assemble_source_answer("Explain machine learning", hierarchy, marks)
    originals = {c.chunk_id: c for c in hierarchy}
    for unit in result.selection["units"]:
        source = originals[unit["chunkId"]]
        if unit["kind"] == "source_span":
            assert source.content[unit["start"]:unit["end"]] == unit["text"]
        else:
            assert unit["text"] in source.heading_path
    assert result.selection["offsetBasis"] == "stored_chunk_text"
    assert result.selection["coverage"] == "bounded_selection"


def test_specific_subtype_does_not_include_other_learning_types(hierarchy):
    result = assemble_source_answer("Explain supervised learning", hierarchy, 15)
    assert "uses labelled examples" in selected_text(result)
    assert "Classification assigns" in selected_text(result)
    assert "Unsupervised learning" not in selected_text(result)
    assert "Reinforcement learning" not in selected_text(result)


def test_unstructured_source_reports_unknown_hierarchy_and_keeps_whole_sentence():
    text = "Calibration requires inspecting all sensors before use, even when a previous inspection was successful."
    result = assemble_source_answer("Explain calibration", [chunk("c", text, ())], 5)
    assert text in selected_text(result)
    assert text in result.answer
    assert result.selection["hierarchy"] == "unavailable"
    assert any("hierarchy" in warning for warning in result.warnings)


def test_no_evidence_does_not_invent_overview_or_types():
    result = assemble_source_answer("Explain machine learning", [], 15)
    assert result.answer == ""
    assert result.sources == []
    assert result.selection["units"] == []


def test_short_retrieved_passage_with_only_generic_overlap_is_not_an_answer():
    source = chunk("tidal", "Tidal energy uses the rise and fall of seawater to generate electricity.", ())
    result = assemble_source_answer("What is geothermal energy?", [source], 5)
    assert not result.answer
    assert source.content not in selected_text(result)


@pytest.mark.parametrize("question", [
    "What is wind energy?",
    "With neat diagram what is wind energy?",
    "What is wind energy with a neat diagram?",
])
def test_wind_definition_leads_without_page_headers_or_full_procedure(question):
    root = ("CONVERSION\nWind Energy",)
    definition = ("Wind energy is a form of renewable energy harnessed from the movement of air (wind)\n"
                  "using mechanical systems like wind turbines or windmills.")
    working = "Wind strikes the blades and causes the rotor to rotate."
    sources = [
        replace(chunk("title", root[0], root), element_type="heading"),
        chunk("definition", definition + " It is clean and sustainable.", root),
        replace(chunk("running", "MODULE 4", root), element_type="heading"),
        replace(chunk("working", working, root + ("Working steps",)), page=2),
    ]
    result = assemble_source_answer(question, sources, 10)

    units = result.selection["units"]
    prose = [unit["text"] for unit in units if unit["kind"] == "source_span"]
    assert result.answer and prose[0] == definition
    assert working not in prose
    assert "MODULE 4" not in result.answer and "CONVERSION" not in result.answer
    originals = {source.chunk_id: source.content for source in sources}
    assert all(originals[unit["chunkId"]][unit["start"]:unit["end"]] == unit["text"] for unit in units)


def test_wind_definition_with_diagram_keeps_both_native_type_names_and_source_evidence():
    root = ("CONVERSION\nWind Energy",)
    definition = "Wind energy is renewable energy captured from moving air using turbines."
    principle = "The basic working principle is the conversion of wind energy → mechanical energy → electrical energy."
    procedure = "Wind strikes the blades. The lift force causes the blades and rotor to rotate."
    hawt = "Horizontal Axis Wind Turbines (HAWT)"
    vawt = "Vertical Axis Wind Turbines (VAWT)"
    source_figure = {"id": "wind-diagram", "kind": "figure", "bbox": [.1, .3, .9, .7],
                     "associatedText": f"{hawt} diagram showing the wind energy turbine."}
    inputs = [
        replace(chunk("title", root[0], root), element_type="heading"),
        replace(chunk("definition", definition, root), spatial_regions=[source_figure]),
        chunk("principle", principle, root),
        chunk("hawt", hawt + " : Most common, with rotor blades facing the wind.", root),
        chunk("procedure", procedure, root),
        replace(chunk("page-banner", "MODULE 4", root), element_type="heading"),
        chunk("vawt", "CONVERSION\n" + vawt + " : Less common, with blades perpendicular to the ground.", root),
    ]
    sources = [replace(source, chunk_index=i, topic_context_id="wind", topic_context_kind="focused_section")
               for i, source in enumerate(inputs)]
    result = assemble_source_answer("With neat diagram what is wind energy?", sources, 10)

    assert definition in result.answer and principle in result.answer
    assert hawt in result.answer and vawt in result.answer
    assert procedure not in result.answer and "MODULE 4" not in result.answer and "CONVERSION" not in result.answer
    assert any(source_figure in (source.spatial_regions or []) for source in result.sources)
    originals = {source.chunk_id: source.content for source in sources}
    assert all(originals[unit["chunkId"]][unit["start"]:unit["end"]] == unit["text"]
               for unit in result.selection["units"])


@pytest.mark.parametrize("marks", [5, 10])
def test_generic_types_container_does_not_hide_learning_types(marks):
    root = ("Machine Learning",)
    sources = [chunk("overview", "Machine learning learns patterns from observations.", root),
               chunk("types", "Types", root + ("Types",)),
               chunk("supervised", "Supervised learning uses labelled examples.", root + ("Types", "Supervised Learning")),
               chunk("unsupervised", "Unsupervised learning discovers unlabelled patterns.", root + ("Types", "Unsupervised Learning"))]
    result = assemble_source_answer("Explain machine learning", sources, marks)
    assert "uses labelled examples" in selected_text(result)
    assert "discovers unlabelled" in selected_text(result)


def test_wrapped_sentence_is_kept_intact_and_index_prefix_is_not_quoted():
    body = "Machine learning identifies patterns in data and\nuses these patterns to make predictions."
    source = chunk("wrapped", "Machine Learning\n\n" + body, ("Chapter One", "Machine Learning"))
    result = assemble_source_answer("Explain machine learning", [source], 5)
    spans = [unit["text"] for unit in result.selection["units"] if unit["kind"] == "source_span"]
    assert spans == [body]


def test_sufficient_evidence_returns_bounded_exact_answer():
    from tests.fixtures.source_answer_evidence import sufficient_sources
    sources = sufficient_sources()
    result = assemble_source_answer("What is VAWT?", sources, 15)
    assert result.answer.startswith("VAWT is")
    assert result.selection["evidencePoolWordCount"] >= result.selection["wordCount"] > 0
    assert result.selection["answerWordTarget"] == 170
    for unit in result.selection["units"]:
        source = next(item for item in sources if item.chunk_id == unit["chunkId"])
        assert source.content[unit["start"]:unit["end"]] == unit["text"]


def _wind_operation_record(index):
    # Each record contains separate source facts. Repeating the same sentence
    # across chunks would exercise deduplication instead of supplying a pool.
    return (
        f"Wind turbine inspection {index} records the rotor speed, shaft movement, and generator output at different wind speeds. "
        f"The operator for inspection {index} records the control mode and checks that the rotor remains within its normal range. "
        f"Measurements from inspection {index} are kept with the date and time for comparison with a later reading under similar conditions. "
        f"The report for inspection {index} describes how the change in air speed changes the force on the blades and the power at the shaft. "
        f"The electrical output during inspection {index} can also vary when the generator controller changes its operating point."
    )


def test_diagram_request_uses_focused_subject_across_broken_page_headings():
    banner = "Wind, Tidal and Ocean Thermal Energy"
    definition = "Wind energy is the useful power obtained by capturing the motion of air with a turbine."
    conversion = "The rotating rotor drives a shaft that carries mechanical power to the generator."
    electricity = "The generator converts the shaft's movement into electrical power for an isolated load or the grid."
    tidal = SourceChunk(
        "tidal", "Tidal generators use the movement of seawater. Unlike wind energy, tidal current timing follows the rise and fall of the sea.",
        .98, "energy", "energy.pdf", 1, heading_path=(banner, "Tidal Generation"),
    )
    # The real subject is explicit at its start. The following pages have
    # working steps under the running banner instead of the parent heading.
    overview = SourceChunk("overview", definition, .8, "energy", "energy.pdf", 10,
        heading_path=("CONVERSION\nWind Energy",), topic_context_id="topic", topic_context_kind="focused_section")
    working = SourceChunk(
        "working", f"{conversion} {electricity} A controller adjusts the orientation of the nacelle as the wind direction changes. "
        "The blades are designed so moving air creates a force that causes the rotor to turn. "
        "A brake allows a technician to hold the rotor still when the machine is out of service.",
        .75, "energy", "energy.pdf", 11, heading_path=(banner, "Working of the turbine"),
        topic_context_id="topic", topic_context_kind="focused_section",
    )
    details = [SourceChunk(
        f"operation-{index}", _wind_operation_record(index),
        .7, "energy", "energy.pdf", 12 + index // 3, heading_path=(banner, "Turbine operation"),
        topic_context_id="topic", topic_context_kind="focused_section",
    ) for index in range(14)]

    sources = [tidal, overview, working, *details]
    result = assemble_source_answer("With a neat diagram explain wind energy", sources, 10)

    assert result.answer.startswith(definition)
    assert conversion in result.answer and electricity in result.answer
    assert result.selection["evidencePoolWordCount"] > 1000
    assert 110 <= result.selection["wordCount"] <= 150
    assert {10, 11} <= {source.page for source in result.sources}
    assert tidal.chunk_id not in {source.chunk_id for source in result.sources}
    originals = {source.chunk_id: source.content for source in sources}
    for unit in result.selection["units"]:
        assert originals[unit["chunkId"]][unit["start"]:unit["end"]] == unit["text"]


@pytest.mark.parametrize("layout", ["separate", "wrapped_step", "grouped_steps"])
def test_diagram_explanation_preserves_native_heading_and_contiguous_working_steps(layout):
    title = "Wind Energy"
    procedure = "Working of HAWT"
    definition = (
        "Wind energy is power obtained from moving air with turbines that capture the motion of the wind, "
        "allowing an installation to supply electricity to nearby users."
    )
    principle = "The working principle converts wind energy into mechanical energy and then into electricity."
    steps = [
        "1. Moving air exerts a force on the shaped blades as it passes the rotor, allowing the rotor to turn.",
        "2. The blades rotate together around the horizontal axis and the hub turns with the blades to drive the low-speed shaft.",
        "3. The shaft carries the motion through the nacelle and turns the gearbox so that the generator shaft rotates faster.",
        "4. The generator converts the mechanical power from the rotating shaft into electricity that can be supplied to the local distribution grid during normal operation.",
    ]
    unrelated_procedure = "The vertical rotor converts motion into electricity by directly driving a generator near ground level."

    def focused(index, body, *, heading=False, page=10):
        return SourceChunk(
            f"wind-{index}", body, .8, "energy", "energy.pdf", page, chunk_index=index,
            heading_path=("CONVERSION\nWind Energy",),
            element_type="heading" if heading else "paragraph",
            topic_context_id="wind-section", topic_context_kind="focused_section",
        )

    sources = [
        focused(0, "CONVERSION\nWind Energy", heading=True),
        focused(1, definition),
        focused(2, procedure, heading=True),
        focused(3, principle),
        focused(4, "Working steps", heading=True),
        *(focused(5 + index, step, page=10 + index // 2) for index, step in enumerate(steps)),
        focused(9, "Working of VAWT", heading=True, page=12),
        focused(10, unrelated_procedure, page=12),
        *(focused(11 + index, _wind_operation_record(index), page=13 + index // 3) for index in range(8)),
    ]
    if layout == "wrapped_step":
        # Extraction marked the first line on the new page as a heading.
        # The indexed chunk contains the original working step as its leaf.
        path = ("Wind, Tidal and Ocean Thermal Energy", steps[2])
        sources[7] = replace(
            sources[7], heading_path=path,
            content=" > ".join(path) + "\n\nThe rotating assembly is supported by bearings inside the nacelle.",
        )
    if layout == "grouped_steps":
        sources[5:9] = [replace(sources[5], content="\n".join(steps))]
    result = assemble_source_answer("With a neat diagram explain wind energy", sources, 10)
    units = result.selection["units"]
    paragraphs = [unit["text"] for unit in units if unit["kind"] == "source_span"]
    headings = [unit["text"] for unit in units if unit["kind"] == "source_heading"]

    assert result.answer
    assert paragraphs[0] == definition
    assert headings == [title, procedure, "Working steps"]
    assert [int(value) for value in re.findall(r"(?m)^(\d+)\. ", "\n".join(paragraphs))] == [1, 2, 3, 4]
    assert all(step in paragraphs for step in steps)
    assert unrelated_procedure not in result.answer
    assert result.selection["evidencePoolWordCount"] >= result.selection["wordCount"]
    assert 110 <= sum(len(unit["text"].split()) for unit in units) == result.selection["wordCount"] <= 150
    originals = {source.chunk_id: source.content for source in sources}
    for unit in units:
        assert originals[unit["chunkId"]][unit["start"]:unit["end"]] == unit["text"]


@pytest.mark.parametrize("quote_is_supported", [True, False])
def test_late_graph_quote_is_selected_only_when_source_supported(quote_is_supported):
    from chat.rag import RETRIEVAL_KNOWLEDGE_GRAPH
    topic = ("Sensor Calibration",)
    contexts = [SourceChunk(
        f"context-{index}",
        f"Sensor calibration inspection {index} records the reference value and the instrument reading under controlled conditions, including the instrument identity, the operator name, the measurement date, the reference equipment, the room temperature, and the observed reading, so another trained operator can repeat the same inspection using the recorded procedure and compare the results with the earlier observation without assuming that different instruments or different environmental conditions produce directly comparable measurements during routine maintenance activities.",
        .9, "manual", "manual.pdf", index, heading_path=topic,
    ) for index in range(1, 13)]
    quote = "Sensor calibration connects the reference value to the instrument reading through a recorded correction."
    late = SourceChunk(
        "late-relation", quote, .7, "manual", "manual.pdf", 70,
        heading_path=topic, retrieval_path=RETRIEVAL_KNOWLEDGE_GRAPH,
        knowledge_graph_quote=quote if quote_is_supported else "An invented relation that never appears in this source.",
        knowledge_graph_path="reference value -> correction -> instrument reading",
    )
    result = assemble_source_answer(
        "How does sensor calibration connect the reference value to the instrument reading?",
        [*contexts, late], 15,
    )
    assert result.answer
    assert result.selection["evidencePoolWordCount"] >= result.selection["wordCount"] > 0
    assert result.selection["answerWordTarget"] == 170
    assert (quote in result.answer) is quote_is_supported
    assert any(source.chunk_id == late.chunk_id for source in result.sources) is quote_is_supported
    originals = {source.chunk_id: source for source in [*contexts, late]}
    for unit in result.selection["units"]:
        source = originals[unit["chunkId"]]
        assert source.content[unit["start"]:unit["end"]] == unit["text"]
    if quote_is_supported:
        retained = next(source for source in result.sources if source.chunk_id == late.chunk_id)
        assert retained.retrieval_path == RETRIEVAL_KNOWLEDGE_GRAPH
        assert retained.knowledge_graph_quote == quote


@pytest.mark.parametrize("chain_status", ["complete", "invalid_source", "length_limit"])
def test_explicit_graph_chain_keeps_verbatim_evidence_across_unrelated_headings(chain_status):
    quote1 = "Alpha supplies Bridge.\nBridge transfers power to Relay."
    if chain_status == "length_limit":
        quote1 += " " + " ".join(f"Reading {index} is distinct." for index in range(40))
    quote2 = "Relay drives Omega."
    graph_path = "Alpha supplies Bridge transfers power to Relay drives Omega"
    sources = [
        replace(chunk("first-two-hops", "Supply notes. " + quote1 + " End of notes.", ("Supply",)),
                page=9, knowledge_graph_path=graph_path, knowledge_graph_hops=2,
                knowledge_graph_quote=quote1, knowledge_graph_complete_chain=True),
        replace(chunk("last-hop", "Operation. " + quote2 + " End of notes.", ("Actuators",)),
                page=2, knowledge_graph_path=graph_path, knowledge_graph_hops=3,
                knowledge_graph_quote="An unsupported statement." if chain_status == "invalid_source" else quote2,
                knowledge_graph_complete_chain=True),
        chunk("distractor", "Alpha bypasses Omega in maintenance mode.", ("Alpha",)),
    ]
    result = assemble_source_answer("How does Alpha connect to Omega through Bridge?", sources, 5)

    assert result.selection["knowledgeGraphChainStatus"] == chain_status
    if chain_status != "complete":
        assert not result.answer
        assert not result.selection["units"]
        return

    assert result.answer
    assert [source.chunk_id for source in result.sources] == ["first-two-hops", "last-hop"]
    units = result.selection["units"]
    assert [unit["text"] for unit in units] == [quote1, quote2]
    for unit, source in zip(units, sources):
        assert unit["chunkId"] == source.chunk_id
        assert source.content[unit["start"]:unit["end"]] == unit["text"]


def test_wind_explanation_reserves_space_for_both_types_at_each_mark_depth():
    wind = ("Renewable Energy", "Wind Energy")
    hawt = wind + ("Horizontal Axis Wind Turbines (HAWT)",)
    vawt = wind + ("Vertical Axis Wind Turbines (VAWT)",)
    definition = "Wind energy is useful power captured from the motion of air."
    conversion = "The rotor turns a shaft, and the generator converts that rotation into electricity."
    horizontal = "A HAWT uses a rotor mounted on a horizontal axis and faces the wind to capture lift."
    vertical = "A VAWT has a vertical rotor shaft and can accept wind from different directions."
    passages = [
        ("definition", wind, definition),
        ("conversion", wind, conversion),
        ("horizontal", hawt, horizontal),
        ("vertical", vawt, vertical),
        ("yaw", hawt + ("Yaw control",), "A yaw controller senses changes in wind direction and turns the nacelle to align the horizontal rotor with the wind."),
        ("rotor", vawt + ("Rotor operation",), "Wind flows around the vertical rotor so the blades produce torque even as the wind direction varies during normal operation."),
        ("generator", hawt + ("Transmission",), "A rotating shaft transfers wind power from the hub to the generator while the support bearings carry the mechanical load."),
        ("installation", vawt + ("Installation",), "A vertical shaft can carry wind power to a generator near the base, making some maintenance points accessible from ground level."),
        ("brake", hawt + ("Rotor brake",), "The HAWT rotor brake holds the shaft motionless during maintenance after the operator disconnects the electrical equipment."),
        ("support", vawt + ("Rotor supports",), "A set of bearings supports the VAWT rotor shaft and allows the blades to rotate without moving the stationary tower."),
        ("distractor", ("Renewable Energy", "Tidal Energy"), "Tidal energy is the power obtained from the predictable motion of water in the sea."),
    ]
    sources = [
        SourceChunk(
            key, text, .85, "renewables", "renewables.pdf", index + 1,
            chunk_index=index, heading_path=path,
        )
        for index, (key, path, text) in enumerate(passages)
    ]
    outputs = [assemble_source_answer("Explain wind energy", sources, marks) for marks in (5, 10, 15)]
    for answer, target in zip(outputs, (110, 140, 170)):
        assert answer.answer and answer.selection["answerWordTarget"] == target
        assert all(text in answer.answer for text in (definition, conversion, horizontal, vertical))
        assert "Tidal energy" not in answer.answer
        assert answer.selection["wordCount"] <= target + 15
        for unit in answer.selection["units"]:
            original = next(source for source in sources if source.chunk_id == unit["chunkId"])
            if unit["kind"] == "source_span":
                assert original.content[unit["start"]:unit["end"]] == unit["text"]
    assert outputs[0].selection["wordCount"] < outputs[1].selection["wordCount"] < outputs[2].selection["wordCount"]


@pytest.mark.parametrize("has_third_example", [True, False])
def test_counted_explanations_cover_distinct_children_before_repeating_details(has_third_example):
    meanings = {
        "Solar Energy": "Solar energy can be converted to electricity when light strikes photovoltaic cells.",
        "Wind Energy": "Wind energy can be converted to electricity when the wind turns a turbine connected to a generator.",
        "Tidal Energy": "Tidal energy can be converted to electricity when moving seawater drives a turbine.",
    }
    if not has_third_example:
        del meanings["Tidal Energy"]
    parent = ("Renewable Energy", "Examples")
    sources = [
        SourceChunk(f"section-{i}", body, .9, "guide", "guide.pdf", i + 1, chunk_index=i,
                    heading_path=parent + (heading,), topic_context_id=f"example:{i}",
                    topic_context_kind="adaptive_topic")
        for i, (heading, body) in enumerate(meanings.items())
    ]
    # Two passages about solar energy must never count as two examples.
    sources.insert(1, replace(sources[0], chunk_id="more-solar",
                              content="A solar module combines several photovoltaic cells in one enclosure."))
    unrelated = chunk("irrelevant", "Energy storage uses batteries to hold electricity for later use.", ("Battery Storage",))
    answer = assemble_source_answer("Explain 3 examples of renewable energy", [*sources, unrelated], 5)
    assert answer.selection["topicCoverage"]["requestedExamples"] == 3
    assert answer.selection["topicCoverage"]["coveredExamples"] == len(meanings)
    assert len({source.heading_path[-1] for source in answer.sources}) == len(meanings)
    originals = {source.chunk_id: source.content for source in sources}
    paragraphs = [unit for unit in answer.selection["units"] if unit["kind"] == "source_span"]
    assert set(meanings.values()) <= {unit["text"] for unit in paragraphs}
    assert all(originals[unit["chunkId"]][unit["start"]:unit["end"]] == unit["text"] for unit in paragraphs)
    assert answer.selection["evidencePoolWordCount"] < 600
    if has_third_example:
        assert all(body in answer.answer for body in meanings.values())
        assert unrelated.content not in answer.answer
    else:
        assert not answer.answer
        assert answer.selection["answerStatus"] == "insufficient_requested_examples"
        assert any("2 of the 3" in warning for warning in answer.warnings)
