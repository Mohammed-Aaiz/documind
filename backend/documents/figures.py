"""Render recorded figure geometry for PDFs and validated raster uploads."""

from contextlib import contextmanager
from io import BytesIO
import math
from pathlib import Path


RASTER_IMAGE_TYPES = {"png": "PNG", "jpg": "JPEG", "jpeg": "JPEG"}
MAX_RASTER_IMAGE_PIXELS = 12_000_000
MAX_RASTER_IMAGE_SIDE = 12_000


def parse_figure_box(bbox: object) -> list[float]:
    """Validate a normalized display-coordinate box before rasterization."""
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise ValueError("Invalid figure geometry")
    try:
        box = [float(value) for value in bbox]
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Invalid figure geometry") from exc
    if (not all(math.isfinite(value) and 0 <= value <= 1 for value in box)
            or box[0] >= box[2] or box[1] >= box[3]):
        raise ValueError("Invalid figure geometry")
    return box


def render_pdf_figure(page, box: list[float], *, scale: float, max_pixels: int):
    import fitz

    rect = page.rect
    width, height = float(rect.width), float(rect.height)
    if not math.isfinite(width * height) or width <= 0 or height <= 0:
        raise ValueError("Invalid page geometry")
    clip = fitz.Rect(rect.x0 + width * box[0], rect.y0 + height * box[1],
                     rect.x0 + width * box[2], rect.y0 + height * box[3])
    area = clip.width * clip.height
    if not math.isfinite(area) or area <= 0:
        raise ValueError("Invalid figure geometry")
    # Cap dimensions as well as area before rendering pathological thin figures.
    scale = min(scale, math.sqrt(max_pixels / area), 4096 / max(clip.width, clip.height))
    return page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=clip,
                           colorspace=fitz.csRGB, alpha=False)


def validate_raster_image(image, expected_format: str) -> None:
    """Reject mismatched or oversized image headers before a pixel decode."""
    width, height = image.size
    if (image.format != expected_format or width < 1 or height < 1
            or max(width, height) > MAX_RASTER_IMAGE_SIDE
            or width * height > MAX_RASTER_IMAGE_PIXELS
            or getattr(image, "n_frames", 1) != 1):
        raise ValueError("Invalid or oversized raster image")


@contextmanager
def raster_figure(path: Path, page_number: int, box: list[float], *, max_pixels: int):
    from PIL import Image, ImageOps

    expected_format = RASTER_IMAGE_TYPES.get(path.suffix.lower().lstrip("."))
    if page_number != 1 or not expected_format:
        raise ValueError("Image page unavailable")
    with Image.open(path, formats=[expected_format]) as source:
        validate_raster_image(source, expected_format)
        with ImageOps.exif_transpose(source) as oriented:
            width, height = oriented.size
            with oriented.crop((math.floor(box[0] * width), math.floor(box[1] * height),
                                math.ceil(box[2] * width), math.ceil(box[3] * height))) as crop:
                scale = min(1.0, math.sqrt(max_pixels / (crop.width * crop.height)),
                            4096 / max(crop.width, crop.height))
                if scale < 1:
                    crop.thumbnail((max(1, int(crop.width * scale)), max(1, int(crop.height * scale))),
                                   Image.Resampling.LANCZOS)
                with crop.convert("RGBA") as rgba:
                    with Image.new("RGB", crop.size, "white") as pixels:
                        pixels.paste(rgba, mask=rgba.getchannel("A"))
                        yield pixels


def render_figure_png(path: Path, page_number: int, bbox: object) -> bytes:
    """Render one validated normalized display-coordinate box to a bounded PNG."""
    box = parse_figure_box(bbox)
    if path.suffix.lower().lstrip(".") in RASTER_IMAGE_TYPES:
        with raster_figure(path, page_number, box, max_pixels=2_000_000) as image:
            output = BytesIO()
            image.save(output, format="PNG")
            return output.getvalue()

    import fitz

    with fitz.open(path) as pdf:
        if not 1 <= page_number <= len(pdf):
            raise ValueError("Page unavailable")
        pix = render_pdf_figure(pdf[page_number - 1], box, scale=1.5, max_pixels=2_000_000)
        return pix.tobytes("png")
