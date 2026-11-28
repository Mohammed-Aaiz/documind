"""Count clearly separated, repeated marks in a source image."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import math

import cv2
import numpy as np


@dataclass(frozen=True)
class VisualCount:
    """A count and the corresponding boxes in crop-relative coordinates."""

    boxes: tuple[tuple[float, float, float, float], ...]

    @property
    def count(self) -> int:
        return len(self.boxes)


def _foreground(image: np.ndarray) -> np.ndarray | None:
    if (not isinstance(image, np.ndarray) or image.dtype != np.uint8
            or image.ndim not in (2, 3)
            or (image.ndim == 3 and image.shape[2] != 3)):
        return None
    height, width = image.shape[:2]
    if min(height, width) < 32 or height * width > 16_000_000:
        return None
    if max(height, width) > 768:
        scale = 768 / max(height, width)
        extent = round(width * scale), round(height * scale)
        if min(extent) < 32:
            return None
        image = cv2.resize(image, extent, interpolation=cv2.INTER_AREA)
    if image.ndim == 2:
        image = image[..., None]
    border = np.concatenate((image[0], image[-1], image[:, 0], image[:, -1]))
    background = np.median(border, axis=0)
    distance = np.abs(image.astype(np.int16) - background.astype(np.int16)).max(axis=2)
    if (np.mean(np.abs(border.astype(np.int16) - background).max(axis=1) <= 18) < .92
            or np.mean(distance <= 18) < .60):
        return None
    return distance


def _components(mask: np.ndarray) -> list[tuple[int, int, int, int]] | None:
    height, width = mask.shape
    nlabels, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if nlabels < 3 or nlabels > 256:
        return None
    minimum_area = max(48, height * width // 2750)
    major_labels = np.flatnonzero(stats[1:, cv2.CC_STAT_AREA] >= minimum_area) + 1
    if not 2 <= len(major_labels) <= 96:
        return None

    major = stats[major_labels]
    minor_area = int(stats[1:, cv2.CC_STAT_AREA].sum()) - int(major[:, cv2.CC_STAT_AREA].sum())
    if minor_area > .10 * major[:, cv2.CC_STAT_AREA].sum():
        return None
    sizes = major[:, [cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT, cv2.CC_STAT_AREA]]
    middle = np.median(sizes, axis=0)
    if (middle[:2].min() < 12 or np.any(sizes < middle * [.72, .72, .64])
            or np.any(sizes > middle * [1.28, 1.28, 1.36])):
        return None

    reference = None
    boxes = []
    for label, (left, top, columns, rows, _) in zip(major_labels, major):
        right, bottom = left + columns, top + rows
        if left < 2 or top < 2 or right > width - 2 or bottom > height - 2:
            return None
        glyph = (labels[top:bottom, left:right] == label).astype(np.uint8)
        shape = cv2.resize(glyph, (24, 24), interpolation=cv2.INTER_NEAREST).astype(bool)
        if reference is None:
            reference = shape
        elif np.count_nonzero(shape & reference) < .74 * np.count_nonzero(shape | reference):
            return None
        boxes.append((int(left), int(top), int(right), int(bottom)))
    return sorted(boxes, key=lambda box: (box[1], box[0]))


def count_visible_items(
    image: np.ndarray, *, text_boxes: Sequence[Sequence[float]] = (),
) -> VisualCount | None:
    """Find repeated marks on a plain background without inferring their identity.

    Connected, incomplete, mixed, or low-contrast marks may have no reliable
    count. The caller must establish the requested object from the source
    description or limit the answer to generic visible marks.
    """
    distance = _foreground(image)
    if distance is None:
        return None
    height, width = distance.shape
    for box in text_boxes:
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        try:
            x0, y0, x1, y1 = map(float, box)
        except (TypeError, ValueError, OverflowError):
            continue
        if (not all(math.isfinite(value) and 0 <= value <= 1 for value in (x0, y0, x1, y1))
                or x0 >= x1 or y0 >= y1):
            continue
        # A small border removes glyph antialiasing outside the OCR box.
        distance[max(0, int(y0 * height) - 2):math.ceil(y1 * height) + 2,
                 max(0, int(x0 * width) - 2):math.ceil(x1 * width) + 2] = 0

    full = _components((distance >= 27).astype(np.uint8))
    core = _components((distance >= 45).astype(np.uint8))
    if not full or not core or len(full) != len(core):
        return None
    # Compare by center proximity rather than row order because rasterization
    # can shift one of two adjacent marks by a pixel at the stronger threshold.
    if any(not any(max(abs(a - b) for a, b in zip(box, other)) <= 3 for other in core)
           for box in full):
        return None
    boxes = tuple((x0 / width, y0 / height, x1 / width, y1 / height)
                  for x0, y0, x1, y1 in full)
    return VisualCount(boxes)
