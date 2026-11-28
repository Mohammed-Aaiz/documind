"""Source figure access stays owner-scoped and renders recorded geometry only."""

import math

import fitz
import pytest

from auth.routes import create_access_token
from documents.figures import render_figure_png
from documents.models import DocumentPageExtraction
from tests.fixtures.graph_data import create_document_with_chunks


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_render_recorded_display_coordinates_with_rotation(tmp_path, rotation):
    path = tmp_path / "figure.pdf"
    with fitz.open() as pdf:
        page = pdf.new_page(width=200, height=300)
        original = fitz.Rect(30, 40, 90, 110)
        page.draw_rect(original, color=(1, 0, 0), fill=(1, 0, 0))
        page.set_rotation(rotation)
        rect = page.rect
        display = original * page.rotation_matrix
        bbox = [display.x0 / rect.width, display.y0 / rect.height,
                display.x1 / rect.width, display.y1 / rect.height]
        pdf.save(path)
    png = render_figure_png(path, 1, bbox)
    pixmap = fitz.Pixmap(png)
    assert pixmap.width * pixmap.height <= 2_000_000
    center = pixmap.pixel(pixmap.width // 2, pixmap.height // 2)
    assert center[0] > 200 and center[1] < 50 and center[2] < 50


@pytest.mark.parametrize("bbox", [[0, 0, 0, 1], [-.1, 0, 1, 1],
                                   [0, 0, math.nan, 1], [0, 1, 1], None])
def test_render_rejects_invalid_geometry(tmp_path, bbox):
    with pytest.raises(ValueError):
        render_figure_png(tmp_path / "absent.pdf", 1, bbox)


@pytest.mark.asyncio
async def test_figure_api_checks_owner_recorded_region_and_page(
    client, db_session, create_test_user, monkeypatch, tmp_path
):
    import documents.routes as routes

    owner = await create_test_user(email="figure-owner@example.com")
    other = await create_test_user(email="figure-other@example.com")
    monkeypatch.setattr(routes.settings, "upload_dir", str(tmp_path))
    owner_dir = tmp_path / str(owner.id)
    owner_dir.mkdir()
    path = owner_dir / "source.pdf"
    with fitz.open() as pdf:
        page = pdf.new_page(width=200, height=300)
        page.draw_rect(fitz.Rect(30, 40, 90, 110), fill=(1, 0, 0))
        pdf.save(path)
    document, _ = await create_document_with_chunks(db_session, owner.id, chunks=[])
    document.stored_path = str(path)
    db_session.add(DocumentPageExtraction(
        document_id=document.id, page_number=1, method="native", spatial_layout={
            "regions": [
                {"id": "figure-1", "kind": "figure", "bbox": [.15, .13, .45, .37]},
                {"id": "text-1", "kind": "text", "bbox": [.1, .1, .2, .2]},
                {"id": "bad-1", "kind": "figure", "bbox": [0, 0, 3, 1]},
            ]
        },
    ))
    await db_session.commit()
    def auth(user):
        return {"Authorization": f"Bearer {create_access_token(str(user.id))}"}
    url = f"/api/documents/{document.id}/pages/1/figures/figure-1"
    result = await client.get(url, headers=auth(owner))
    assert result.status_code == 200
    assert result.headers["content-type"] == "image/png"
    assert "no-store" in result.headers["cache-control"]
    assert result.content.startswith(b"\x89PNG\r\n\x1a\n")
    assert (await client.get(url, headers=auth(other))).status_code == 404
    assert (await client.get(url)).status_code == 401
    for page, region in [(0, "figure-1"), (2, "figure-1"), (1, "text-1"),
                         (1, "missing"), (1, "bad-1"), (1, "x" * 65)]:
        response = await client.get(f"/api/documents/{document.id}/pages/{page}/figures/{region}", headers=auth(owner))
        assert response.status_code == 404
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(path.read_bytes())
    document.stored_path = str(outside)
    await db_session.commit()
    assert (await client.get(url, headers=auth(owner))).status_code == 404
