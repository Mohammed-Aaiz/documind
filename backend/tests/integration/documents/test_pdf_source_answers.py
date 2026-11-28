"""Born-digital PDF -> actual extraction/structure/chunking -> source selection.

These deliberately avoid DB/index/model dependencies: all extracted chunks are
provided as candidates, so this is not a vector-retrieval recall measurement.
The injected word counter keeps tests offline; it does not test MiniLM tokens.
"""
import fitz
import pytest

from chat.rag import SourceChunk
from documents.processing import extract_pdf
from documents.parser import parse_extracted_elements
from documents.chunking import chunk_elements
from generation.source_answers import assemble_source_answer


@pytest.fixture
def parsed_learning_pdf(tmp_path):
    path = tmp_path / "learning.pdf"
    pages = [
        [("Machine Learning", 16, True),
         ("Machine learning finds patterns in observations to make predictions.", 10, False),
         ("Supervised Learning", 13, True),
         ("Supervised learning learns from labelled input and output examples.", 10, False)],
        [("Labels provide the target outputs used during model training.", 10, False),
         ("Classification", 11, True),
         ("Classification assigns inputs to categories such as spam and legitimate mail.", 10, False),
         ("Unsupervised Learning", 13, True),
         ("Unsupervised learning finds patterns without labelled target outputs.", 10, False),
         ("Reinforcement Learning", 13, True),
         ("Reinforcement learning selects actions using rewards from an environment.", 10, False),
         ("Computer Networks", 16, True),
         ("Computer networks connect devices to exchange data.", 10, False)],
    ]
    with fitz.open() as document:
        for blocks in pages:
            page = document.new_page(width=595, height=842)
            y = 55
            for text, size, bold in blocks:
                page.insert_text((45, y), text, fontsize=size, fontname="hebo" if bold else "helv")
                y += 40
        document.save(path)
    extracted = extract_pdf(path)
    parsed = parse_extracted_elements(extracted, page_count=2, source="learning.pdf")
    chunks = chunk_elements(extracted, max_tokens=256, count_tokens=lambda value: len(value.split()))
    candidates = [SourceChunk(str(index), part.content, .9, "learning", "learning.pdf", part.meta.page,
        heading_path=part.meta.heading_path, section=part.meta.section,
        element_type=part.meta.element_type) for index, part in enumerate(chunks)]
    return parsed, candidates


def test_pdf_hierarchy_and_page_continuation_have_real_source_parents(parsed_learning_pdf):
    parsed, candidates = parsed_learning_pdf
    sections = {element.content: element for element in parsed.elements if element.element_type == "section"}
    assert sections["Supervised Learning"].parent_source_id == sections["Machine Learning"].source_id
    assert sections["Classification"].parent_source_id == sections["Supervised Learning"].source_id
    continuation = next(element for element in parsed.elements if element.content.startswith("Labels provide"))
    assert continuation.page_number == 2
    assert continuation.parent_source_id == sections["Supervised Learning"].source_id
    result = assemble_source_answer("Explain supervised learning", candidates, 15)
    assert result.answer  # A short section can still directly answer the question.
    selected = "\n".join(unit["text"] for unit in result.selection["units"])
    assert "labelled input" in selected and "Labels provide" in selected
    assert "spam and legitimate" in selected
    assert "Unsupervised learning" not in selected
    assert "Computer networks" not in selected
    assert {source.page for source in result.sources} == {1, 2}


@pytest.mark.parametrize("marks", [5, 10, 15])
def test_pdf_mark_depth_and_source_spans_survive_actual_chunk_prefixes(parsed_learning_pdf, marks):
    parsed, candidates = parsed_learning_pdf
    result = assemble_source_answer("Explain machine learning", candidates, marks)
    assert result.answer
    assert result.selection["evidencePoolWordCount"] < 600
    selected = "\n".join(unit["text"] for unit in result.selection["units"])
    assert "Machine learning finds patterns" in selected
    assert "learns from labelled" in selected
    assert ("spam and legitimate" in selected) == (marks != 5)
    assert "Computer networks" not in selected
    originals = {chunk.chunk_id: chunk for chunk in candidates}
    for unit in result.selection["units"]:
        if unit["kind"] == "source_span":
            original = originals[unit["chunkId"]]
            assert original.content[unit["start"]:unit["end"]] == unit["text"]
            assert " > " not in unit["text"]


@pytest.mark.skipif(not __import__("os").environ.get("DOCUMIND_TEST_POSTGRES_CONTAINER"),
                    reason="Requires opt-in PostgreSQL container for read-only synthetic SQL")
def test_pdf_topic_sql_recovers_other_page_and_excludes_foreign_owner(parsed_learning_pdf):
    from uuid import UUID
    from tests.integration.generation.test_topic_context_postgres import (
        OWNER, DOC, FOREIGN_DOC, DOCUMENTS, execute_topic_query,
    )
    from generation.topic_context import assemble_topic_context
    parsed, candidates = parsed_learning_pdf
    rows = [dict(id=str(UUID(int=i + 1000)), document_id=DOC,
                 chunk_index=i, content=source.content, page=source.page,
                 heading_path=list(source.heading_path), section=source.section,
                 element_type=source.element_type, token_count=30,
                 chunker_version="structure-v2", source_element_indices=[i])
            for i, source in enumerate(candidates)]
    seed = next(row for row in rows if "labelled input" in row["content"])
    foreign = dict(seed, id=str(UUID(int=9000)), document_id=FOREIGN_DOC, content="PRIVATE SOURCE")
    returned = execute_topic_query(rows + [foreign], [seed["id"], foreign["id"]],
                                   question="Explain supervised learning")
    assert "PRIVATE SOURCE" not in str(returned)
    source = SourceChunk(seed["id"], seed["content"], .9, DOC, "learning.pdf", seed["page"],
                         heading_path=tuple(seed["heading_path"]), section=seed["section"])
    expanded, coverage = assemble_topic_context([source], returned)
    result = assemble_source_answer("Explain supervised learning", expanded, 15)
    assert result.answer
    selected = "\n".join(unit["text"] for unit in result.selection["units"])
    assert "labelled input" in selected and "Labels provide" in selected
    assert "spam and legitimate" in selected
    assert "Unsupervised learning" not in selected
    assert {item.page for item in result.sources} == {1, 2}
    assert coverage["status"] == "complete"


@pytest.mark.parametrize("marks", [5, 10, 15])
def test_long_pdf_delivers_bounded_verbatim_answer(tmp_path, marks):
    path = tmp_path / "calibration.pdf"
    with fitz.open() as pdf:
        for page_number in range(3):
            page = pdf.new_page()
            page.insert_text((45, 45), "Sensor Calibration", fontsize=16, fontname="hebo")
            paragraphs = [
                f"Sensor calibration is the process of comparing a reading with a known reference and correcting the measured difference. "
                f"During calibration step {i}, the operator records the reference value, the sensor value, and the difference between these values. "
                f"Calibration record {i} includes the instrument identity, the date of measurement, and the environmental conditions used during this check. "
                f"In calibration check {i}, a stable reference helps the operator distinguish a persistent measurement error from an accidental fluctuation in the observed reading."
                for i in range(page_number * 4 + 1, page_number * 4 + 5)
            ]
            assert page.insert_textbox(fitz.Rect(45, 80, 550, 790), "\n\n".join(paragraphs), fontsize=10) >= 0
        pdf.save(path)
    parts = chunk_elements(extract_pdf(path), max_tokens=256, count_tokens=lambda text: len(text.split()))
    candidates = [SourceChunk(str(i), part.content, .9, "calibration", path.name, part.meta.page,
        heading_path=part.meta.heading_path, section=part.meta.section, element_type=part.meta.element_type)
        for i, part in enumerate(parts)]
    result = assemble_source_answer("What is sensor calibration?", candidates, marks)
    assert result.answer.startswith("Sensor calibration is")
    assert result.selection["evidencePoolWordCount"] >= result.selection["wordCount"] > 0
    assert result.selection["answerWordTarget"] == {5: 110, 10: 140, 15: 170}[marks]
    originals = {chunk.chunk_id: chunk.content for chunk in candidates}
    for unit in result.selection["units"]:
        assert originals[unit["chunkId"]][unit["start"]:unit["end"]] == unit["text"]
