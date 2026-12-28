"""Measured spatial source context is bounded and remains owner-scoped."""
from __future__ import annotations

import pytest

from chat.rag import SourceChunk
from documents.models import DocumentPageExtraction
from generation.spatial_retrieval import enrich_spatial_sources, is_spatial_query, select_spatial_regions
from tests.fixtures.graph_data import create_document_with_chunks


def layout(text="Figure 1. Calibration reference rig"):
    return {"coordinates": "normalized-top-left", "visual_embeddings": False, "regions": [
        {"id": "figure", "kind": "figure", "bbox": [.1, .1, .9, .5], "text": "", "reading_order": 0},
        {"id": "caption", "kind": "text", "bbox": [.1, .52, .9, .57], "text": text, "reading_order": 1, "caption_for": "figure"},
    ]}


@pytest.mark.parametrize("question, expected", [
    ("What does the line graph show?", True),
    ("Which group is isolated in the scatterplot?", True),
    ("How does Alpha connect to Beta in the knowledge graph?", False),
])
def test_plot_cues_activate_visual_discovery_without_treating_every_graph_as_a_plot(question, expected):
    assert is_spatial_query(question) is expected


def test_region_selection_keeps_measured_boxes_and_caption_link():
    regions = select_spatial_regions(layout(), "Which caption is below the figure?")
    assert [item["id"] for item in regions] == ["figure", "caption"]
    assert regions[0]["bbox"] == [.1, .1, .9, .5]
    assert regions[1]["caption_for"] == "figure"
    assert regions[1]["text"] == "Figure 1. Calibration reference rig"
    diagram = select_spatial_regions(layout(), "Explain calibration with a diagram")
    figure = next(region for region in diagram if region["id"] == "figure")
    assert figure["association"] == "caption"
    assert figure["associatedText"] == regions[1]["text"]


def test_invalid_boxes_are_dropped_and_selection_is_capped():
    data = layout()
    data["regions"].extend([
        {"id": "outside", "kind": "figure", "bbox": [-1, 0, 1, 1], "text": "figure"},
        {"id": "reversed", "kind": "figure", "bbox": [.8, 0, .2, 1], "text": "figure"},
        {"id": "nonnumeric", "kind": "figure", "bbox": ["x", 0, 1, 1], "text": "figure"},
    ])
    selected = select_spatial_regions(data, "Explain the figure", limit=999)
    assert {item["id"] for item in selected} == {"figure", "caption"}
    assert len(selected) <= 6


def test_diagram_request_retains_observed_figure_amid_relevant_text():
    regions = [{"id": f"text-{i}", "kind": "text", "bbox": [.1, .1, .3, .2],
                "text": "wind turbine diagram", "reading_order": i} for i in range(6)]
    regions.append({"id": "figure-1", "kind": "figure", "bbox": [.1, .2, .8, .9],
                    "text": "", "reading_order": 6})
    selected = select_spatial_regions({"regions": regions}, "Explain wind turbine with diagram")
    assert len(selected) <= 4
    assert any(item["id"] == "figure-1" for item in selected)


def test_matching_caption_wins_when_only_one_figure_fits():
    data = {"regions": [
        {"id": "steam", "kind": "figure", "bbox": [.1, .1, .8, .3], "reading_order": 0},
        {"id": "steam-caption", "kind": "text", "bbox": [.1, .31, .8, .35], "text": "Steam turbine", "caption_for": "steam", "reading_order": 1},
        {"id": "wind", "kind": "figure", "bbox": [.1, .5, .8, .7], "reading_order": 2},
        {"id": "wind-caption", "kind": "text", "bbox": [.1, .71, .8, .75], "text": "Wind turbine", "caption_for": "wind", "reading_order": 3},
    ]}
    regions = select_spatial_regions(data, "Explain wind turbine with a diagram", limit=1)
    assert [region["id"] for region in regions] == ["wind"]


@pytest.mark.parametrize(
    ("right", "working_title", "linked"),
    [
        (.8, "Working of HAWT", True),
        (.8, "Working of VAWT", False),
        (.18, "Working of HAWT", False),
    ],
)
def test_uncaptioned_diagram_requires_a_matching_subtype_on_both_sides(right, working_title, linked):
    introduction = "Horizontal Axis Wind Turbines (HAWT) use a rotor on a horizontal shaft."
    data = {"regions": [
        {"id": "intro", "kind": "text", "bbox": [.1, .21, .8, .27], "text": introduction},
        {"id": "rotor", "kind": "figure", "bbox": [.27, .281, .73, .66]},
        {"id": "working", "kind": "heading", "bbox": [.1, .672, right, .69], "text": working_title},
    ]}
    regions = select_spatial_regions(data, "Explain wind energy with a neat diagram")
    figure = next(item for item in regions if item["id"] == "rotor")
    assert figure["bbox"] == [.27, .281, .73, .66]
    if linked:
        assert figure["association"] == "adjacent_text"
        assert figure["associatedText"] == introduction
    else:
        assert "association" not in figure
        assert "associatedText" not in figure


@pytest.mark.asyncio
async def test_spatial_enrichment_never_fetches_another_owners_page_geometry(db_session, create_test_user):
    owner = await create_test_user(email="spatial-owner@example.com")
    other = await create_test_user(email="spatial-other@example.com")
    own_doc, own_chunks = await create_document_with_chunks(db_session, owner.id, name="own.pdf", chunks=[{"content": "Calibration rig.", "page": 1}])
    foreign_doc, foreign_chunks = await create_document_with_chunks(db_session, other.id, name="private.pdf", chunks=[{"content": "Other document.", "page": 1}])
    db_session.add_all([
        DocumentPageExtraction(document_id=own_doc.id, page_number=1, method="native", spatial_layout=layout()),
        DocumentPageExtraction(document_id=foreign_doc.id, page_number=1, method="native", spatial_layout=layout("Figure 1. PRIVATE OWNER CAPTION")),
    ])
    await db_session.flush()
    chunks = [
        SourceChunk(str(own_chunks[0].id), "Calibration rig.", .8, str(own_doc.id), "own.pdf", 1),
        SourceChunk(str(foreign_chunks[0].id), "Other document.", .8, str(foreign_doc.id), "private.pdf", 1),
    ]
    enriched, status = await enrich_spatial_sources(db_session, str(owner.id), "Which caption is below the figure?", chunks)
    assert status == "available"
    assert enriched[0].spatial_regions
    assert enriched[0].content == "Calibration rig."
    assert enriched[1].spatial_regions is None
    assert enriched[1].content == "Other document."
    assert "PRIVATE OWNER CAPTION" not in str(enriched)


@pytest.mark.asyncio
async def test_learned_crop_geometry_is_not_replaced_by_nearby_layout_regions(db_session, create_test_user):
    owner = await create_test_user(email="patch-geometry@example.com")
    document, _ = await create_document_with_chunks(db_session, owner.id, chunks=[])
    db_session.add(DocumentPageExtraction(document_id=document.id, page_number=1,
        method="native", spatial_layout=layout("Different neighbouring caption")))
    await db_session.flush()
    original = [{"id": "actual-crop", "bbox": [.2, .3, .6, .7], "visual_embedding": True,
                 "encoder_model": "clip512:fixture", "text": "Exact crop caption"}]
    source = SourceChunk("visual:patch1", "Exact crop caption", .8, str(document.id), "figure.pdf", 1,
        evidence_kind="visual_patch", retrieval_path="visual_spatial", spatial_regions=original)
    enriched, _ = await enrich_spatial_sources(db_session, str(owner.id), "Which figure is below?", [source])
    assert enriched[0].spatial_regions == original
    assert enriched[0].content == "Exact crop caption"


@pytest.mark.asyncio
async def test_learned_crop_inherits_reading_order_from_its_own_region(db_session, create_test_user):
    owner = await create_test_user(email="patch-reading-order@example.com")
    document, _ = await create_document_with_chunks(db_session, owner.id, chunks=[])
    data = layout()
    data["regions"].append({"id": "right", "bbox": [.55, .1, .9, .3], "text": "Layout text",
                            "kind": "text", "column": 1, "reading_order": 4})
    db_session.add(DocumentPageExtraction(document_id=document.id, page_number=1,
        method="native", spatial_layout=data))
    await db_session.flush()
    crop = {"id": "right", "bbox": [.54, .11, .88, .31], "text": "Exact crop text",
            "visual_embedding": True, "encoder_model": "clip512:fixture"}
    source = SourceChunk("visual:right", "Exact crop text", .8, str(document.id), "columns.pdf", 1,
        evidence_kind="visual_patch", retrieval_path="visual_spatial", spatial_regions=[crop])

    enriched, status = await enrich_spatial_sources(db_session, str(owner.id), "What is in the right column?", [source])

    assert status == "available"
    assert enriched[0].spatial_regions == [{**crop, "reading_order": 4, "column": 1}]
    assert enriched[0].content == source.content
