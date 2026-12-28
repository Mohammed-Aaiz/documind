"""Persisted-session authorization and provider-turn transactions (SQLite only)."""
import json
import uuid
from unittest.mock import AsyncMock

import pytest

from auth.routes import create_access_token
from chat.rag import RETRIEVAL_KNOWLEDGE_GRAPH, SourceChunk
from generation.providers import ProviderDelta
from generation.types import GenerationUnavailableError
import generation.service
import orchestration.service
from tests.fixtures.source_answer_evidence import sufficient_sources


@pytest.fixture
async def account(client, create_test_user):
    user = await create_test_user(email=f"workspace-{uuid.uuid4().hex}@test.com")
    headers = {"Authorization": "Bearer " + create_access_token(str(user.id))}
    sessions = {}
    for mode in ("student", "research"):
        response = await client.post("/api/chat/sessions", json={"workspace": mode}, headers=headers)
        assert response.status_code == 201, response.text
        sessions[mode] = response.json()["id"]
    return headers, sessions


@pytest.mark.asyncio
async def test_workspace_lists_are_disjoint_and_legacy_defaults_to_student(client, account):
    headers, sessions = account
    for mode in sessions:
        response = await client.get("/api/chat/sessions", params={"workspace": mode}, headers=headers)
        assert response.status_code == 200
        assert {s["id"] for s in response.json()["sessions"]} == {sessions[mode]}
        assert all(s["workspace"] == mode for s in response.json()["sessions"])
    default = await client.get("/api/chat/sessions", headers=headers)
    assert [s["id"] for s in default.json()["sessions"]] == [sessions["student"]]


@pytest.mark.parametrize("action", ["history", "ask", "stream", "clear", "delete-session", "legacy-history"])
@pytest.mark.asyncio
async def test_wrong_workspace_denied_before_provider(client, account, monkeypatch, action):
    headers, sessions = account
    session = sessions["research"]
    retrieval = AsyncMock(side_effect=AssertionError("unauthorized retrieval"))
    monkeypatch.setattr(generation.service, "retrieve_evidence", retrieval)
    base = f"/api/conversation/{session}"
    if action == "history":
        response = await client.get(base, params={"workspace": "student"}, headers=headers)
    elif action in ("ask", "stream"):
        response = await client.post(base + ("/messages" if action == "ask" else "/stream"),
            json={"question": "Explain calibration", "workspace": "student"}, headers=headers)
    elif action == "clear":
        response = await client.delete(base, params={"workspace": "student"}, headers=headers)
    elif action == "delete-session":
        response = await client.delete(f"/api/chat/sessions/{session}", params={"workspace": "student"}, headers=headers)
    else:
        response = await client.get(f"/api/chat/sessions/{session}/messages", params={"workspace": "student"}, headers=headers)
    assert response.status_code == 404, response.text
    retrieval.assert_not_awaited()


@pytest.mark.asyncio
async def test_other_user_cannot_read_or_delete_session(client, account, create_test_user):
    _, sessions = account
    other = await create_test_user(email=f"intruder-{uuid.uuid4().hex}@test.com")
    headers = {"Authorization": "Bearer " + create_access_token(str(other.id))}
    for method, path in (("GET", f"/api/conversation/{sessions['student']}"),
                         ("DELETE", f"/api/chat/sessions/{sessions['student']}")):
        response = await client.request(method, path, headers=headers)
        assert response.status_code == 404


def events(response):
    parsed = []
    for block in response.text.strip().split("\n\n"):
        lines = block.splitlines()
        parsed.append((lines[0].removeprefix("event: "), json.loads(lines[1].removeprefix("data: "))))
    return parsed


def evidence():
    return SourceChunk(chunk_id="source-1", document_id=str(uuid.uuid4()), document_name="manual.pdf", page=4, score=.8,
        content="The lidar calibration interval is six months. " + " ".join(
            item.content for item in sufficient_sources(
                "Calibration", "Technicians inspect the sensor alignment during scheduled maintenance.")))


@pytest.mark.asyncio
async def test_stream_final_persists_single_pair_and_does_not_leak_to_other_mode(client, account, monkeypatch):
    headers, sessions = account
    graph_evidence = evidence()
    graph_evidence.retrieval_path = RETRIEVAL_KNOWLEDGE_GRAPH
    graph_evidence.knowledge_graph_path = "Lidar array uses calibration"
    graph_evidence.knowledge_graph_hops = 2
    graph_evidence.knowledge_graph_predicate = "requires"
    graph_evidence.knowledge_graph_quote = "The lidar calibration interval is six months."
    monkeypatch.setattr(generation.service, "retrieve_evidence", AsyncMock(return_value=[graph_evidence]))
    async def answer(*args, **kwargs):
        yield ProviderDelta(text="The lidar calibration interval is six months [1].", model="test-provider")
        yield ProviderDelta(done=True, model="test-provider", finish_reason="stop")
    monkeypatch.setattr(orchestration.service, "stream_answer", answer)
    response = await client.post(f"/api/conversation/{sessions['student']}/stream",
        json={"question": "What is the lidar calibration interval?", "workspace": "student", "answerFormat": "5"}, headers=headers)
    assert response.status_code == 200
    stream = events(response)
    assert [name for name, _ in stream] == ["meta", "delta", "final"]
    final = stream[-1][1]
    assert final["workspace"] == "student" and final["marks"] == 5
    assert final["memoryBackend"] == "postgresql"
    assert final["sources"][0]["documentName"] == "manual.pdf"
    assert final["firstTokenMs"] is None  # Source assembly has no model token timing.
    assert final["engine"] == "source"
    history = await client.get(f"/api/conversation/{sessions['student']}", headers=headers)
    assert [m["role"] for m in history.json()["messages"]] == ["user", "assistant"]
    stored_messages = await client.get(
        f"/api/chat/sessions/{sessions['student']}/messages", headers=headers
    )
    assert stored_messages.status_code == 200, stored_messages.text
    persisted_evidence = stored_messages.json()["messages"][1]["metadata"]["sources"][0]
    assert persisted_evidence["knowledgeGraphPath"] == "Lidar array uses calibration"
    assert persisted_evidence["knowledgeGraphHops"] == 2
    assert persisted_evidence["knowledgeGraphQuote"] == graph_evidence.knowledge_graph_quote
    assert persisted_evidence["retrievalPath"] == RETRIEVAL_KNOWLEDGE_GRAPH
    # The SSE final and saved chat view must expose the same citation fields.
    assert final["sources"][0]["retrievalPath"] == persisted_evidence["retrievalPath"]
    assert final["sources"][0]["knowledgeGraphPath"] == persisted_evidence["knowledgeGraphPath"]
    assert final["sources"][0]["knowledgeGraphHops"] == persisted_evidence["knowledgeGraphHops"]
    assert final["sources"][0]["knowledgeGraphQuote"] == persisted_evidence["knowledgeGraphQuote"]
    other_history = await client.get(f"/api/conversation/{sessions['research']}", params={"workspace": "research"}, headers=headers)
    assert other_history.json()["messages"] == []


@pytest.mark.asyncio
async def test_failed_stream_sanitizes_error_and_persists_no_partial_turn(client, account, monkeypatch):
    headers, sessions = account
    # A retrieval failure still aborts the turn; a simplifier failure now
    # returns the intact original instead (covered separately below).
    monkeypatch.setattr(generation.service, "retrieve_evidence",
        AsyncMock(side_effect=GenerationUnavailableError("private-provider-key")))
    response = await client.post(f"/api/conversation/{sessions['student']}/stream",
        json={"question": "What is the calibration interval?"}, headers=headers)
    stream = events(response)
    assert [name for name, _ in stream] == ["meta", "error"]
    assert "private-provider-key" not in response.text
    history = await client.get(f"/api/conversation/{sessions['student']}", headers=headers)
    assert history.json()["messages"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("answer_mode", ["original", "simple"])
async def test_no_evidence_abstains_without_calling_provider(client, account, monkeypatch, answer_mode):
    headers, sessions = account
    monkeypatch.setattr(generation.service, "retrieve_evidence", AsyncMock(return_value=[]))
    async def forbidden(*args, **kwargs):
        pytest.fail("Provider must not be called without evidence")
        yield
    monkeypatch.setattr(orchestration.service, "stream_answer", forbidden)
    response = await client.post(f"/api/conversation/{sessions['research']}/messages",
        json={"question": "Compare the methods", "workspace": "research", "task": "comparison", "answerMode": answer_mode}, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["abstained"] is True
    assert response.json()["marks"] == 0
    assert response.json()["sources"] == []
    assert response.json()["simplificationStatus"] == ("no_evidence" if answer_mode == "simple" else "not_requested")


@pytest.mark.asyncio
async def test_student_research_task_mismatch_rejected(client, account, monkeypatch):
    headers, sessions = account
    retrieval = AsyncMock(side_effect=AssertionError("invalid-task retrieval"))
    monkeypatch.setattr(generation.service, "retrieve_evidence", retrieval)
    response = await client.post(f"/api/conversation/{sessions['student']}/messages",
        json={"question": "Compare methods", "workspace": "student", "task": "comparison"}, headers=headers)
    assert response.status_code == 400
    retrieval.assert_not_awaited()


@pytest.mark.asyncio
async def test_original_default_bypasses_model_and_persists_source_selection(client, account, monkeypatch):
    headers, sessions = account
    original = evidence()
    retrieval = AsyncMock(return_value=[original])
    monkeypatch.setattr(generation.service, "retrieve_evidence", retrieval)
    async def forbidden(*args, **kwargs):
        pytest.fail("Original mode must not use answer generation")
        yield
    monkeypatch.setattr(orchestration.service, "stream_answer", forbidden)
    response = await client.post(f"/api/conversation/{sessions['student']}/messages",
        json={"question": "What is the calibration interval?"}, headers=headers)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["answerMode"] == "original"
    assert result["answer"] == result["originalAnswer"]
    assert result["engine"] == "source"
    assert result["hosted"] is False
    assert result["simplificationStatus"] == "not_requested"
    assert retrieval.await_args.kwargs["allow_router_model"] is False
    for unit in result["evidenceSelection"]["units"]:
        assert original.content[unit["start"]:unit["end"]] == unit["text"]
    history = await client.get(f"/api/conversation/{sessions['student']}", headers=headers)
    saved = history.json()["messages"][-1]["metadata"]
    assert saved["answerMode"] == "original"
    assert saved["originalAnswer"] == result["originalAnswer"]
    assert saved["evidenceSelection"] == result["evidenceSelection"]


@pytest.mark.asyncio
@pytest.mark.parametrize("answer_mode", ["original", "simple"])
async def test_multipart_definition_and_location_keep_both_source_spans(client, account, monkeypatch, answer_mode):
    headers, sessions = account
    doc_id = str(uuid.uuid4())
    definition = "Photosynthesis is the process by which plants use light to produce sugars."
    location = "Photosynthesis occurs in the chloroplasts of plant cells."
    sources = [
        SourceChunk("definition", definition, .9, doc_id, "biology.pdf", 1, heading_path=("Photosynthesis",)),
        SourceChunk("location", location, .9, doc_id, "biology.pdf", 2, heading_path=("Site of Photosynthesis",)),
    ]
    retrieve = AsyncMock(return_value=sources)
    monkeypatch.setattr(generation.service, "retrieve_evidence", retrieve)

    async def simplify(messages, **kwargs):
        assert answer_mode == "simple"
        prompt = json.loads(messages[-1]["content"])
        spans = {str(unit["id"]): unit["text"] for unit in prompt["passages"] if unit["kind"] == "source_span"}
        assert set(spans.values()) == {definition, location}
        drafts = {key: value.replace("is the process by which plants use", "is how plants use")
                  for key, value in spans.items()}
        yield ProviderDelta(text=json.dumps(drafts), model="test-provider")
        yield ProviderDelta(done=True, model="test-provider", finish_reason="stop")

    monkeypatch.setattr(orchestration.service, "stream_answer", simplify)
    response = await client.post(f"/api/conversation/{sessions['student']}/messages", headers=headers,
        json={"question": "What is photosynthesis and where does it occur?", "answerMode": answer_mode,
              "documentIds": [doc_id]})
    assert response.status_code == 200, response.text
    result = response.json()
    assert not result["abstained"] and result["answerMode"] == answer_mode
    assert [part["covered"] for part in result["evidenceSelection"]["questionPartCoverage"]] == [True, True]
    assert result["originalAnswer"].index(definition) < result["originalAnswer"].index(location)
    assert location in result["answer"]
    assert ("Photosynthesis is how plants use light" if answer_mode == "simple" else definition) in result["answer"]
    originals = {source.chunk_id: source.content for source in sources}
    units = [u for u in result["evidenceSelection"]["units"] if u["kind"] == "source_span"]
    assert {u["text"] for u in units} == {definition, location}
    for unit in units:
        assert originals[unit["chunkId"]][unit["start"]:unit["end"]] == unit["text"]
        assert result["sources"][unit["source"] - 1]["chunkId"] == unit["chunkId"]
    assert all(call.kwargs.get("document_ids") == [doc_id] for call in retrieve.await_args_list)


@pytest.mark.asyncio
@pytest.mark.parametrize("has_second_subject", [False, True])
async def test_named_comparison_requires_evidence_for_both_subjects(client, account, monkeypatch, has_second_subject):
    headers, sessions = account
    solar = "Solar energy is energy from sunlight. Solar panels use sunlight to generate electricity."
    wind = "Wind energy is energy from moving air. Moving air turns the turbine blades."
    doc_id = str(uuid.uuid4())
    sources = [SourceChunk("solar", solar, .9, doc_id, "energy.pdf", 1, heading_path=("Solar Energy",))]
    if has_second_subject:
        sources.append(SourceChunk("wind", wind, .9, doc_id, "energy.pdf", 2, heading_path=("Wind Energy",)))
    monkeypatch.setattr(generation.service, "retrieve_evidence", AsyncMock(return_value=sources))
    response = await client.post(f"/api/conversation/{sessions['student']}/messages", headers=headers,
        json={"question": "Compare solar energy and wind energy", "answerMode": "original"})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["abstained"] is (not has_second_subject)
    assert [part["covered"] for part in result["evidenceSelection"]["questionPartCoverage"]] == [True, has_second_subject]
    if has_second_subject:
        assert "Solar energy is energy from sunlight." in result["answer"]
        assert "Wind energy is energy from moving air." in result["answer"]
        assert {s["chunkId"] for s in result["sources"]} == {"solar", "wind"}
    else:
        assert result["evidenceSelection"]["answerStatus"] == "insufficient_question_parts"
        assert "Solar energy is energy from sunlight." not in result["answer"]


@pytest.mark.asyncio
@pytest.mark.parametrize(("question", "fact", "answer_mode"), [
    ("How many hex bolts are in stock?", "The warehouse has 8 hex bolts in stock.", "original"),
    ("How many hex bolts are in stock?", "The warehouse has 8 hex bolts in stock.", "simple"),
    ("What is the amount of lubricant for the blower?",
     "The amount of lubricant for the blower is 2.5 mL under load.", "original"),
    ("What is the amount of lubricant for the blower?",
     "The amount of lubricant for the blower must not exceed 2.5 mL under load.", "original"),
    ("What is the correction amount for the sensor?",
     "The correction amount for the sensor is −2.5 mL under load.", "original"),
])
async def test_direct_text_quantity_selects_only_the_intact_numeric_fact(
    client, account, monkeypatch, question, fact, answer_mode,
):
    headers, sessions = account
    content = "A shipment was checked on April 12. " + fact + " The warehouse has 20 washers."
    source = SourceChunk("stock", content, .9, str(uuid.uuid4()), "stock.pdf", 4, heading_path=("Inventory",))
    retrieve = AsyncMock(return_value=[source])
    monkeypatch.setattr(generation.service, "retrieve_evidence", retrieve)

    async def simplify(messages, **kwargs):
        assert answer_mode == "simple"
        spans = json.loads(messages[-1]["content"])["passages"]
        assert [span["text"] for span in spans if span["kind"] == "source_span"] == [fact]
        yield ProviderDelta(text=json.dumps({str(span["id"]): fact.replace("in stock", "on hand")
            for span in spans if span["kind"] == "source_span"}), model="test-provider")
        yield ProviderDelta(done=True, model="test-provider", finish_reason="stop")

    monkeypatch.setattr(orchestration.service, "stream_answer", simplify)
    response = await client.post(f"/api/conversation/{sessions['student']}/messages", headers=headers,
        json={"question": question, "answerMode": answer_mode, "documentIds": [source.document_id]})
    assert response.status_code == 200, response.text
    result = response.json()
    assert not result["abstained"]
    assert fact in result["originalAnswer"]
    assert (fact.replace("in stock", "on hand") if answer_mode == "simple" else fact) in result["answer"]
    assert "April 12" not in result["originalAnswer"] and "20 washers" not in result["originalAnswer"]
    unit, = [u for u in result["evidenceSelection"]["units"] if u["kind"] == "source_span"]
    assert content[unit["start"]:unit["end"]] == unit["text"] == fact
    assert result["sources"][unit["source"] - 1]["documentId"] == source.document_id
    assert all(call.kwargs.get("document_ids") == [source.document_id] for call in retrieve.await_args_list)


@pytest.mark.asyncio
async def test_direct_text_quantity_marks_disagreeing_counts_unavailable(client, account, monkeypatch):
    headers, sessions = account
    sources = [SourceChunk(str(count), f"The warehouse has {count} hex bolts in stock.", .9, str(uuid.uuid4()),
                           f"stock-{count}.pdf", 1, heading_path=("Inventory",)) for count in (8, 24)]
    monkeypatch.setattr(generation.service, "retrieve_evidence", AsyncMock(return_value=sources))
    response = await client.post(f"/api/conversation/{sessions['student']}/messages", headers=headers,
        json={"question": "How many hex bolts are in stock?", "answerMode": "original"})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["abstained"]
    assert result["evidenceSelection"]["answerStatus"] == "insufficient_text_quantity"
    assert "8 hex bolts" not in result["answer"] and "24 hex bolts" not in result["answer"]


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["malformed", "unsupported", "unavailable"])
async def test_simple_failure_returns_original_without_streaming_bad_draft(client, account, monkeypatch, failure):
    headers, sessions = account
    monkeypatch.setattr(generation.service, "retrieve_evidence", AsyncMock(return_value=[evidence()]))
    async def rewrite(messages, **kwargs):
        if failure == "unavailable":
            raise GenerationUnavailableError("private-provider-key")
        prompt = json.loads(messages[-1]["content"])
        bad_draft = "Elephants can fly and calibration takes 999 years."
        payload = bad_draft if failure == "malformed" else json.dumps({
            str(unit["id"]): bad_draft for unit in prompt["passages"] if unit["kind"] == "source_span"
        })
        yield ProviderDelta(text=payload, model="test-provider")
        yield ProviderDelta(done=True, model="test-provider", finish_reason="stop")
    monkeypatch.setattr(orchestration.service, "stream_answer", rewrite)
    response = await client.post(f"/api/conversation/{sessions['student']}/stream",
        json={"question": "What is the calibration interval?", "answerMode": "simple"}, headers=headers)
    assert response.status_code == 200
    stream = events(response)
    final = stream[-1][1]
    assert final["answerMode"] == "simple"
    assert final["simplificationStatus"] == ("unavailable" if failure == "unavailable" else "rejected")
    assert final["answer"] == final["originalAnswer"]
    assert "six months" in final["answer"]
    assert "Elephants" not in response.text
    assert "private-provider-key" not in response.text
    history = await client.get(f"/api/conversation/{sessions['student']}", headers=headers)
    saved = history.json()["messages"][-1]
    assert saved["content"] == final["originalAnswer"]
    assert saved["metadata"]["simplificationStatus"] == final["simplificationStatus"]


@pytest.mark.asyncio
async def test_invalid_answer_mode_rejected_before_retrieval(client, account, monkeypatch):
    headers, sessions = account
    retrieval = AsyncMock(side_effect=AssertionError("Invalid mode must not retrieve"))
    monkeypatch.setattr(generation.service, "retrieve_evidence", retrieval)
    response = await client.post(f"/api/conversation/{sessions['student']}/messages",
        json={"question": "Explain calibration", "answerMode": "invent"}, headers=headers)
    assert response.status_code == 422
    retrieval.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("rewrite_kind", ["valid", "swapped_values", "lost_sign", "lost_negation", "missing_source"])
async def test_simple_preserves_cited_numbers_negation_and_all_sources(client, account, monkeypatch, rewrite_kind):
    headers, sessions = account
    context = sufficient_sources("Sensor operating limits", "Sensor operating limits require careful inspection of the instrument.")
    explanation = (" The operator must inspect the instrument before starting a measurement and record the reference reading in the maintenance log, keeping the same units throughout the procedure and checking the environmental conditions carefully so that another trained operator can repeat the observation using the documented reference, the same equipment settings, and the recorded calibration procedure without guessing which operating conditions were used during the original measurement.")
    primary_a = "Sensor A must not operate below -30 degrees;" + explanation.lstrip()
    primary_b = "Sensor B operates at 50 degrees;" + explanation.lstrip()
    chunks = [
        SourceChunk("sensor-a", primary_a + " " + " ".join(c.content for c in context[:6]), .9, "manual", "manual.pdf", 1, heading_path=("Sensor operating limits", "Sensor A")),
        SourceChunk("sensor-b", primary_b + " " + " ".join(c.content for c in context[6:]), .8, "manual", "manual.pdf", 2, heading_path=("Sensor operating limits", "Sensor B")),
    ]
    monkeypatch.setattr(generation.service, "retrieve_evidence", AsyncMock(return_value=chunks))
    async def rewrite(messages, **kwargs):
        prompt = json.loads(messages[-1]["content"])
        drafts = {str(unit["id"]): unit["text"] for unit in prompt["passages"] if unit["kind"] == "source_span"}
        sensor_a = next(key for key, value in drafts.items() if "Sensor A must not operate below -30 degrees" in value)
        sensor_b = next(key for key, value in drafts.items() if "Sensor B operates at 50 degrees" in value)
        if rewrite_kind == "swapped_values":
            drafts[sensor_a] = drafts[sensor_a].replace("-30", "50")
            drafts[sensor_b] = drafts[sensor_b].replace("50", "-30")
        elif rewrite_kind == "lost_sign":
            drafts[sensor_a] = drafts[sensor_a].replace("-30", "30")
        elif rewrite_kind == "lost_negation":
            drafts[sensor_a] = drafts[sensor_a].replace("must not", "must")
        elif rewrite_kind == "missing_source":
            del drafts[sensor_b]
        yield ProviderDelta(text=json.dumps(drafts), model="test-provider")
        yield ProviderDelta(done=True, model="test-provider", finish_reason="stop")
    monkeypatch.setattr(orchestration.service, "stream_answer", rewrite)
    response = await client.post(f"/api/conversation/{sessions['student']}/messages",
        json={"question": "Explain sensor operating limits", "answerMode": "simple"}, headers=headers)
    assert response.status_code == 200, response.text
    result = response.json()
    expected_status = "unchanged" if rewrite_kind in ("valid", "missing_source") else "rejected"
    assert result["simplificationStatus"] == expected_status
    assert result["answer"] == result["originalAnswer"]
    assert "Sensor A must not operate below -30 degrees" in result["answer"]
    assert "Sensor B operates at 50 degrees" in result["answer"]


@pytest.mark.asyncio
async def test_simple_keeps_definition_working_and_types_in_source_order_at_each_depth(client, account, monkeypatch):
    headers, sessions = account
    wind = ("Renewable Energy", "Wind Energy")
    hawt = wind + ("Horizontal Axis Wind Turbines (HAWT)",)
    vawt = wind + ("Vertical Axis Wind Turbines (VAWT)",)
    definition = "Wind energy is power obtained from the motion of air."
    working = "The rotor turns the shaft, and the generator uses that rotation to make electricity."
    horizontal = "A HAWT has a horizontal rotor shaft and faces the wind."
    vertical = "A VAWT has a vertical rotor shaft and accepts wind from different directions."
    simpler = {
        definition: "Wind energy is power from the motion of air.",
        working: "The rotor turns the shaft. The generator uses that rotation to make electricity.",
    }
    passages = [
        (wind, definition),
        (wind + ("Working",), working),
        (hawt, hawt[-1]),
        (hawt, horizontal),
        (vawt, vawt[-1]),
        (vawt, vertical),
        (hawt + ("Yaw control",), "A yaw controller detects changes in wind direction and turns the nacelle until the horizontal rotor faces the wind."),
        (vawt + ("Rotor operation",), "Moving air flows around the vertical rotor and applies a force to the blades, so the blades produce torque as the wind direction changes."),
        (hawt + ("Transmission",), "The shaft transfers mechanical power from the rotor to the generator while bearings keep it aligned during operation."),
        (vawt + ("Installation",), "A vertical shaft can carry power to a generator near the base, where people can reach the generator for maintenance."),
        (hawt + ("Rotor brake",), "The rotor brake holds the shaft still during maintenance after the operator disconnects the electrical equipment."),
        (vawt + ("Rotor supports",), "Bearings support the vertical rotor shaft while allowing it to rotate without moving the tower."),
        (("Renewable Energy", "Tidal Energy"), "Tidal energy is useful power captured from the movement of seawater."),
    ]
    chunks = [
        SourceChunk(f"wind-{index}", text, .9, "energy", "energy.pdf", index + 1,
                    heading_path=path, chunk_index=index,
                    element_type="heading" if text == path[-1] else "paragraph")
        for index, (path, text) in enumerate(passages)
    ]
    monkeypatch.setattr(generation.service, "retrieve_evidence", AsyncMock(return_value=chunks))
    prompts = []

    async def rewrite(messages, **kwargs):
        prompt = json.loads(messages[-1]["content"])
        prompts.append(prompt)
        # Omit the VAWT explanation and deliberately return the other
        # passages out of order. The server should preserve all selected
        # points in source order and simplify the two safe passages.
        rewrites = {
            str(unit["id"]): simpler.get(unit["text"], unit["text"])
            for unit in reversed(prompt["passages"])
            if unit["kind"] == "source_span" and unit["text"] != vertical
        }
        yield ProviderDelta(text=json.dumps(rewrites), model="test-provider")
        yield ProviderDelta(done=True, model="test-provider", finish_reason="stop")

    monkeypatch.setattr(orchestration.service, "stream_answer", rewrite)
    selected_word_counts = []
    for marks, target in ((5, 110), (10, 140), (15, 170)):
        response = await client.post(
            f"/api/conversation/{sessions['student']}/messages",
            json={"question": "Explain wind energy", "answerMode": "simple", "answerFormat": str(marks)},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["marks"] == marks
        assert result["simplificationStatus"] == "partial"
        assert prompts[-1]["question"] == "Explain wind energy"
        assert prompts[-1]["marks"] == marks
        assert prompts[-1]["targetWords"] == target
        points = [simpler[definition], simpler[working], hawt[-1], horizontal, vawt[-1], vertical]
        offsets = [result["answer"].index(point) for point in points]
        assert offsets == sorted(offsets)
        assert "Tidal energy" not in result["answer"]
        assert definition in result["originalAnswer"]
        assert working in result["originalAnswer"]
        assert all(passage["text"] in result["originalAnswer"] for passage in prompts[-1]["passages"])
        selected_word_counts.append(result["evidenceSelection"]["wordCount"])

    assert selected_word_counts[0] < selected_word_counts[1] < selected_word_counts[2]
    history = await client.get(f"/api/conversation/{sessions['student']}", headers=headers)
    saved = history.json()["messages"][-1]
    assert saved["content"] == result["answer"]
    assert saved["metadata"]["originalAnswer"] == result["originalAnswer"]


@pytest.mark.asyncio
@pytest.mark.parametrize("selected", [[], [str(uuid.UUID(int=7))]])
async def test_selected_document_ids_reach_retrieval_and_saved_selection(client, account, monkeypatch, selected):
    headers, sessions = account
    retrieval = AsyncMock(return_value=[])
    monkeypatch.setattr(generation.service, "retrieve_evidence", retrieval)
    response = await client.post(f"/api/conversation/{sessions['student']}/messages",
        json={"question": "Explain calibration", "documentIds": selected}, headers=headers)
    assert response.status_code == 200, response.text
    assert retrieval.await_args.kwargs["document_ids"] == selected
    assert response.json()["evidenceSelection"]["documentIds"] == selected
    history = await client.get(f"/api/conversation/{sessions['student']}", headers=headers)
    assert history.json()["messages"][-1]["metadata"]["evidenceSelection"]["documentIds"] == selected


@pytest.mark.asyncio
async def test_malformed_document_selection_rejected_before_search(client, account, monkeypatch):
    headers, sessions = account
    retrieval = AsyncMock()
    monkeypatch.setattr(generation.service, "retrieve_evidence", retrieval)
    response = await client.post(f"/api/conversation/{sessions['student']}/messages",
        json={"question": "Explain calibration", "documentIds": ["not-an-id"]}, headers=headers)
    assert response.status_code == 422
    retrieval.assert_not_awaited()
