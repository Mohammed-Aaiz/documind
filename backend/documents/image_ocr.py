"""Read visual labels locally and preserve their geometry for retrieval."""

from __future__ import annotations

import math
from pathlib import Path

from documents.figures import RASTER_IMAGE_TYPES, parse_figure_box, raster_figure, render_pdf_figure
from documents.ocr import OcrBudgetExhausted, OcrPageFailed, OcrPolicy, OcrSession, OcrUnavailable


MAX_FIGURE_OCR_REGIONS = 200
MAX_FIGURE_OCR_PIXELS = 3_000_000
MAX_FIGURES_PER_PAGE = 4
MAX_FIGURES_PER_DOCUMENT = 16


def _figure_lines(session: OcrSession, image, box: list[float]) -> list[dict]:
    x0, y0, x1, y1 = box
    regions = []
    for line in session.read(image).regions[:MAX_FIGURE_OCR_REGIONS]:
        lx0, ly0, lx1, ly1 = line["bbox"]
        regions.append({
            **line,
            "text": line["text"][:256],
            "bbox": [x0 + lx0 * (x1 - x0), y0 + ly0 * (y1 - y0),
                     x0 + lx1 * (x1 - x0), y0 + ly1 * (y1 - y0)],
        })
    return regions


def read_figure_ocr(path: Path, page_number: int, bbox: list[float], *, settings=None) -> list[dict]:
    """Read a previously recorded figure, returning page-relative boxes and local reading boxes."""
    import numpy as np

    box = parse_figure_box(bbox)
    policy = OcrPolicy.from_settings() if settings is None else OcrPolicy(
        engine=settings.ocr_engine, dpi=settings.ocr_dpi,
        page_timeout_s=settings.ocr_page_timeout_seconds, budget_s=settings.ocr_document_budget_seconds,
    )
    session = OcrSession(policy)
    if not session.enabled:
        raise OcrUnavailable("OCR is disabled")
    if path.suffix.lower().lstrip(".") in RASTER_IMAGE_TYPES:
        with raster_figure(path, page_number, box, max_pixels=MAX_FIGURE_OCR_PIXELS) as image:
            return _figure_lines(session, np.asarray(image), box)

    import fitz

    with fitz.open(path) as pdf:
        if not 1 <= page_number <= len(pdf):
            raise ValueError("Page unavailable")
        return read_pdf_figure_ocr(pdf[page_number - 1], box, session)


def read_pdf_figure_ocr(page, bbox: list[float], session: OcrSession) -> list[dict]:
    import numpy as np

    box = parse_figure_box(bbox)
    pixmap = render_pdf_figure(page, box, scale=session.policy.dpi / 72,
                               max_pixels=MAX_FIGURE_OCR_PIXELS)
    pixels = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.height, pixmap.width, 3)
    return _figure_lines(session, pixels, box)


def mark_countable_pdf_figures(page, layout: dict, *, limit: int) -> int:
    """Record countable raster figures on otherwise unreadable PDF pages."""
    import numpy as np

    from documents.visual_count import count_visible_items

    candidates = [region for region in layout["regions"] if region["kind"] == "figure"][:limit]
    for region in candidates:
        try:
            box = parse_figure_box(region["bbox"])
            pixmap = render_pdf_figure(page, box, scale=1.5, max_pixels=2_000_000)
            pixels = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.height, pixmap.width, 3)
            if count_visible_items(pixels) is not None:
                region["countable_items"] = True
        except (ValueError, RuntimeError):
            continue
    return len(candidates)


def enrich_pdf_image_ocr(page, layout: dict, session: OcrSession, remaining: int) -> int:
    """Read larger raster figures on digital pages, independent of full-page OCR."""
    candidates = []
    for region in layout["regions"]:
        if region["kind"] != "figure":
            continue
        try:
            box = parse_figure_box(region["bbox"])
        except ValueError:
            continue
        width = (box[2] - box[0]) * page.rect.width
        height = (box[3] - box[1]) * page.rect.height
        if width >= 48 and height >= 24 and math.isfinite(width * height):
            candidates.append((width * height, region))

    attempted = 0
    for _, region in sorted(candidates, key=lambda candidate: -candidate[0])[:min(MAX_FIGURES_PER_PAGE, remaining)]:
        if session.pages_left() <= 0:
            break
        attempted += 1
        try:
            regions = read_pdf_figure_ocr(page, region["bbox"], session)
        except (OcrUnavailable, OcrBudgetExhausted):
            # No further figures can be read by this document's session.
            return remaining
        except (OcrPageFailed, ValueError, RuntimeError):
            region["ocr_status"] = "unreadable"
        else:
            region["ocr_status"] = "recognized" if regions else "no_text"
            region["ocr_regions"] = regions
            if regions:
                # The label boxes are kept separate for value/row association.
                region["text"] = "\n".join(line["text"] for line in regions)[:8000]
    return attempted
