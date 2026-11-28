"""Exercise authenticated visual quantity questions against stored crop evidence."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from PIL import Image, ImageDraw
from sqlalchemy.exc import DBAPIError

from auth.routes import create_access_token
from chat.rag import SourceChunk
from config import get_settings
from documents.models import DocumentPageExtraction
from generation import service as generation_service
from generation import visual_quantities
from orchestration import service as orchestration_service
from tests.fixtures.graph_data import create_document_with_chunks


@pytest.fixture
async def visual_chat(client, create_test_user, monkeypatch):
    owner = await create_test_user(email=f"visual-quantity-{uuid4().hex}@example.com")
    headers = {"Authorization": f"Bearer {create_access_token(str(owner.id))}"}
    session = await client.post("/api/chat/sessions", json={"workspace": "student"}, headers=headers)
    assert session.status_code == 201

    # Nearby document prose can contain a different number for the same item.
    # The image-specific route must neither consult it nor call a hosted model.
    text_retrieval = AsyncMock(side_effect=AssertionError("Unexpected text retrieval"))
    monkeypatch.setattr(generation_service, "retrieve_evidence", text_retrieval)

    async def hosted_generation(*args, **kwargs):
        pytest.fail("Image quantity answers must not call the hosted provider")
        yield

    monkeypatch.setattr(orchestration_service, "stream_answer", hosted_generation)

    async def ask(question, *documents, mode="original"):
        response = await client.post(
            f"/api/conversation/{session.json()['id']}/messages",
            headers=headers,
            json={"question": question, "answerMode": mode, "documentIds": [str(doc.id) for doc in documents]},
        )
        assert response.status_code == 200, response.text
        text_retrieval.assert_not_awaited()
        return response.json()

    return owner, ask


def _ocr_inventory(bolts):
    rows = [
        ("Item", "Quantity", "Price"),
        ("Hex bolts", f"{bolts} pcs", "99"),
        ("Spring washers", "18 pcs", "88"),
        ("Lock nuts", "-5 pcs", "77"),
        ("Lubricant", "2.5 mL", "66"),
    ]
    return [
        {"text": text, "bbox": [x, y, x + width, y + .06], "confidence": .99}
        for row, y in zip(rows, (.10, .24, .38, .52, .66))
        for text, x, width in zip(row, (.08, .48, .77), (.24, .13, .12))
    ]


async def _source(db, user_id, name, *, ocr, page=1, path=None):
    document, _ = await create_document_with_chunks(
        db, user_id, name=name,
        chunks=[] if path else [{"content": "Old stock has 99 hex bolts.", "page": page}],
    )
    if path:
        document.file_type = path.suffix.lstrip(".")
        document.stored_path = str(path)
        document.status = "partial"
        document.embedding_status = "not_applicable"
    db.add(DocumentPageExtraction(
        document_id=document.id, page_number=page, method="none" if path else "native",
        spatial_layout={"method": "raster-image-ocr" if path else "native", "regions": [
            {"id": "figure-1", "kind": "figure", "bbox": [0, 0, 1, 1], "ocr_regions": ocr},
            {"id": "caption-1", "kind": "text", "bbox": [0, .9, .5, 1],
             "text": "Figure 1. Inventory sample.", "caption_for": "figure-1"},
        ]},
    ))
    await db.flush()
    return document


@pytest.mark.asyncio
async def test_image_quantity_pairs_rows_and_ignores_adjacent_prose(visual_chat, db_session):
    owner, ask = visual_chat
    source = await _source(db_session, owner.id, "stock.pdf", ocr=_ocr_inventory(24), page=60)
    db_session.add_all([
        DocumentPageExtraction(
            document_id=source.id, page_number=page, method="native",
            spatial_layout={"method": "native", "regions": [
                {"id": "text", "kind": "text", "bbox": [0, 0, 1, .1], "text": "Warehouse notes"},
            ]},
        )
        for page in range(1, 60)
    ])
    await db_session.commit()

    for question, expected in (
        ("What is the quantity of hex bolts in the image?", "24 pcs"),
        ("How many spring washers are listed in Figure 1?", "18 pcs"),
        ("What is the quantity of lock nuts in the image?", "-5 pcs"),
        ("What amount of lubricant does the image show?", "2.5 mL"),
    ):
        result = await ask(question, source)
        assert not result["abstained"]
        assert expected in result["answer"]
        assert "99" not in result["answer"]
        assert result["evidenceSelection"]["answerStatus"] == "visual_quantity_answer"
        assert result["evidenceSelection"]["visualQuantityMethod"] == "image_ocr"
        evidence, = result["sources"]
        assert evidence["documentId"] == str(source.id) and evidence["page"] == 60
        assert evidence["spatialRegions"][0]["id"] == "figure-1"

    missing = await ask("How many rivets are listed in the image?", source)
    assert missing["abstained"] and not missing["sources"]
    assert missing["evidenceSelection"]["answerStatus"] == "insufficient_visual_quantity"


@pytest.mark.asyncio
async def test_quantity_uses_only_selected_owned_figures_and_declines_ambiguity(
    visual_chat, db_session, create_test_user,
):
    owner, ask = visual_chat
    other = await create_test_user(email="visual-quantity-other@example.com")
    first = await _source(db_session, owner.id, "first.pdf", ocr=_ocr_inventory(24))
    second = await _source(db_session, owner.id, "second.pdf", ocr=_ocr_inventory(42))
    foreign = await _source(db_session, other.id, "foreign.pdf", ocr=_ocr_inventory(666))
    await db_session.commit()

    question = "How many hex bolts are shown in the picture?"
    scoped = await ask(question, first, foreign)
    assert "24 pcs" in scoped["answer"]
    assert [source["documentId"] for source in scoped["sources"]] == [str(first.id)]
    assert (await ask(question, foreign))["abstained"]
    ambiguous = await ask(question, first, second)
    assert ambiguous["abstained"] and not ambiguous["sources"]
    assert ambiguous["evidenceSelection"]["visualQuantityReason"] == "multiple_images"


@pytest.mark.asyncio
async def test_implicit_quantity_prefers_supported_text_and_explicit_image_request_uses_ocr(
    visual_chat, db_session, monkeypatch, tmp_path,
):
    owner, ask = visual_chat
    image = await _source(db_session, owner.id, "stock.png", path=tmp_path / "stock.png",
                          ocr=_ocr_inventory(24))
    text = "The workshop currently has 8 hex bolts."
    document, (chunk,) = await create_document_with_chunks(
        db_session, owner.id, name="current-stock.pdf", chunks=[{"content": text, "page": 1}],
    )
    await db_session.commit()
    retrieve = AsyncMock(return_value=[
        SourceChunk("image-chunk", "Hex bolts 24 pcs", .99, str(image.id), image.name, 1),
        SourceChunk(str(chunk.id), text, .91, str(document.id), document.name, 1),
    ])
    monkeypatch.setattr(generation_service, "retrieve_evidence", retrieve)

    generic = await ask("How many hex bolts?", image, document)
    assert text in generic["answer"]
    assert [source["documentId"] for source in generic["sources"]] == [str(document.id)]
    retrieve.assert_awaited_once()

    specific = await ask("How many hex bolts are shown in the image?", image, document)
    assert "24 pcs" in specific["answer"]
    assert [source["documentId"] for source in specific["sources"]] == [str(image.id)]
    retrieve.assert_awaited_once()


@pytest.mark.asyncio
async def test_image_quantity_rejects_far_right_value_when_header_is_missing(visual_chat, db_session):
    owner, ask = visual_chat
    source = await _source(db_session, owner.id, "stock.pdf", ocr=[
        {"text": text, "bbox": box, "confidence": .99}
        for text, box in [
            ("Item", [.08, .10, .18, .16]),
            ("Qty", [.45, .10, .52, .16]),
            ("Hex bolts", [.08, .24, .29, .30]),
            ("19", [.82, .24, .87, .30]),
            ("Spring washers", [.08, .38, .31, .44]),
            ("18 pcs", [.50, .38, .57, .44]),
        ]
    ])
    await db_session.commit()

    missing = await ask("How many hex bolts are shown in the image?", source)
    assert missing["abstained"] and not missing["sources"]
    right_aligned = await ask("How many spring washers are shown in the image?", source)
    assert not right_aligned["abstained"]
    assert "18 pcs" in right_aligned["answer"]


@pytest.mark.asyncio
@pytest.mark.parametrize("separate_outer_column", [False, True], ids=["wide-quantity", "missing-price-header"])
async def test_ruled_inventory_uses_column_geometry_for_a_far_right_value(
    visual_chat, db_session, monkeypatch, tmp_path, separate_outer_column,
):
    owner, ask = visual_chat
    monkeypatch.setattr(get_settings(), "upload_dir", str(tmp_path))
    owner_dir = tmp_path / str(owner.id)
    owner_dir.mkdir()
    path = owner_dir / "inventory.png"
    with Image.new("RGB", (600, 400), "white") as image:
        draw = ImageDraw.Draw(image)
        dividers = [30, 252, 570]
        if separate_outer_column:
            dividers.insert(-1, 450)
        for x in dividers:
            draw.line((x, 24, x, 260), fill="black", width=2)
        for y in (24, 76, 132, 260):
            draw.line((dividers[0], y, dividers[-1], y), fill="black", width=2)
        draw.text((60, 40), "Item", fill="black")
        draw.text((300, 40), "Quantity", fill="black")
        draw.text((60, 96), "Hex bolts", fill="black")
        draw.text((510, 96), "19", fill="black")
        image.save(path)
    source = await _source(db_session, owner.id, path.name, path=path, ocr=[
        {"text": text, "bbox": box, "confidence": .99}
        for text, box in [
            ("Item", [.10, .10, .20, .16]),
            ("Quantity", [.50, .10, .60, .16]),
            ("Hex bolts", [.10, .24, .29, .30]),
            ("19", [.85, .24, .90, .30]),
        ]
    ])
    await db_session.commit()

    result = await ask("How many hex bolts are shown in the image?", source)
    if separate_outer_column:
        assert result["abstained"] and not result["sources"]
    else:
        assert not result["abstained"]
        assert result["evidenceSelection"]["visualQuantityMethod"] == "image_ocr"
        assert "Hex bolts  19" in result["answer"]


@pytest.mark.asyncio
async def test_implicit_quantity_reports_lookup_failure_unless_text_supports_the_value(
    visual_chat, db_session, monkeypatch, tmp_path,
):
    owner, ask = visual_chat
    image = await _source(db_session, owner.id, "stock.png", path=tmp_path / "stock.png",
                          ocr=_ocr_inventory(24))
    text = "The workshop currently has 8 hex bolts."
    document, (chunk,) = await create_document_with_chunks(
        db_session, owner.id, name="current-stock.pdf", chunks=[{"content": text, "page": 1}],
    )
    await db_session.commit()
    image_evidence = SourceChunk("image-chunk", "Hex bolts 24 pcs", .99, str(image.id), image.name, 1)
    retrieve = AsyncMock(side_effect=[
        [image_evidence],
        [image_evidence, SourceChunk(str(chunk.id), text, .91, str(document.id), document.name, 1)],
    ])
    error_detail = "internal visual index failure"
    visual_lookup = AsyncMock(side_effect=DBAPIError(None, None, RuntimeError(error_detail)))
    monkeypatch.setattr(generation_service, "retrieve_evidence", retrieve)
    monkeypatch.setattr(visual_quantities, "resolve_visual_quantity", visual_lookup)

    failed = await ask("How many hex bolts?", image, document)
    assert failed["abstained"] and not failed["sources"]
    assert failed["evidenceSelection"]["answerStatus"] == "insufficient_visual_quantity"
    assert failed["evidenceSelection"]["visualQuantityReason"] == "unavailable"
    assert "24 pcs" not in failed["answer"] and error_detail not in failed["answer"]
    visual_lookup.assert_awaited_once()

    supported = await ask("How many hex bolts?", image, document)
    assert not supported["abstained"] and text in supported["answer"]
    assert [source["documentId"] for source in supported["sources"]] == [str(document.id)]
    visual_lookup.assert_awaited_once()


@pytest.mark.asyncio
async def test_counts_separated_marks_and_returns_their_boxes(visual_chat, db_session, monkeypatch, tmp_path):
    owner, ask = visual_chat
    monkeypatch.setattr(get_settings(), "upload_dir", str(tmp_path))
    owner_dir = tmp_path / str(owner.id)
    owner_dir.mkdir()
    path = owner_dir / "marks.png"
    with Image.new("RGB", (480, 300), "white") as image:
        draw = ImageDraw.Draw(image)
        for x, y in ((70, 60), (210, 60), (350, 60), (70, 190), (210, 190)):
            draw.ellipse((x, y, x + 36, y + 36), fill="black")
        image.save(path)
    source = await _source(db_session, owner.id, path.name, path=path, ocr=[
        {"text": ":", "bbox": [.01, .01, .99, .99],
         "reading_bbox": [.01, .01, .99, .99], "confidence": .93},
    ])
    await db_session.commit()

    result = await ask("How many items are shown in the image?", source, mode="simple")
    assert not result["abstained"]
    assert "5 visibly separate items" in result["answer"]
    assert result["evidenceSelection"]["visualQuantityMethod"] == "visible_object_count"
    evidence, = result["sources"]
    region, = evidence["spatialRegions"]
    assert len(region["itemBoxes"]) == 5
    assert region["itemBoxCoordinates"] == "normalized-in-crop"
