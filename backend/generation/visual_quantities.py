"""Answer explicit quantity questions from an owned source image."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
import re
from time import monotonic
from types import SimpleNamespace
from typing import Sequence
from uuid import UUID

from sqlalchemy import String, cast, func, or_, select
from starlette.concurrency import run_in_threadpool

from documents.models import Document, DocumentPageExtraction
from generation.source_answers import SourceAnswer
from generation.types import EvidenceBlock
from generation.verification import content_tokens, split_sentences


_IMAGE = re.compile(r"\b(?:image|picture|photo(?:graph)?|screenshot|fig(?:ure)?|diagram|chart|illustration|pictograph)s?\b", re.I)
_QUANTITY = re.compile(r"\b(?:how many|how much|quantit(?:y|ies)|amounts?|qty|numbers? of|no\.?\s+of|counts?)\b", re.I)
_REFERENCE = re.compile(r"\b(?:in|on|from|shown|show|visible|depicted|pictured|listed|displayed)\b", re.I)
_CONTEXT_END = re.compile(r"\b(?:(?:are|is|were|was)\s+)?(?:there|shown|visible|depicted|pictured|listed|displayed)\b|\b(?:does|do|did|in|on|from)\s+(?:(?:the|this|that|attached|uploaded|above|below)\s+)*(?:image|picture|photo(?:graph)?|screenshot|figure|diagram|chart|illustration|pictograph|page)s?\b|\b(?:are|is|were|was)\s+available\s*$", re.I)
_NUMERIC = r"[+−-]?\d+(?:,\d{3})*(?:\.\d+)?"
_UNIT = r"(?:pcs?\.?|pieces?|units?|items?|packs?|boxes?|bottles?|sets?|kg|mg|g|mL|L|cm|mm|m|%)"
_VALUE = re.compile(rf"^({_NUMERIC})(?:\s*({_UNIT}))?$", re.I)
_TEXT_VALUE = re.compile(rf"(?<![\w.]){_NUMERIC}(?!\w|[.,]\d)")
_TRAILING = re.compile(rf"^(.+?[\s:|·])({_NUMERIC})(\s*{_UNIT})?$", re.I)
_LEADING = re.compile(rf"^({_NUMERIC})\s+([A-Za-z][^\d]{{1,90}})[.!]?$", re.I)
_LABEL_EXCLUDE = re.compile(r"\b(?:serial|part\s*(?:no|number)|model|sku|price|cost|date|phone|figure|page|chart|table|diagram)\b", re.I)
_GENERIC = set("a an and are at displayed each for from how in is it many much no number of on per please show shown specified the their there these this to total what which with would image images picture pictures photo photos photograph screenshot figure diagram chart illustration pictograph item items object objects quantity quantities amount amounts qty count counts list kind kinds visible listed attached uploaded actual".split())
_IMAGE_TYPES = ("png", "jpg", "jpeg")
_PAGE_LIMIT = 48
_CROP_LIMIT = 6
_LAZY_OCR_BUDGET = 12.0


def _terms(text: str) -> set[str]:
    words = set()
    for word in content_tokens(text):
        word = word.strip(".")
        if word in _GENERIC or word.isdigit():
            continue
        if len(word) > 4 and word.endswith("ies"):
            word = word[:-3] + "y"
        elif word.endswith(("ches", "shes", "xes", "zzes")):
            word = word[:-2]
        elif len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        words.add(word)
    return words


@dataclass(frozen=True)
class QuantityRequest:
    targets: tuple[frozenset[str], ...]
    explicit: bool
    list_all: bool
    count_objects: bool
    page: int | None
    figure: str | None


def quantity_request(question: str) -> QuantityRequest | None:
    intent = _QUANTITY.search(question)
    if not intent:
        return None
    visual = _IMAGE.search(question)
    explicit = bool(visual and _REFERENCE.search(question))
    focus = question[intent.end():].strip(" ?!.,:")
    if re.match(r"^(?:number|quantity|count|no\.?)(?:\s|$)", focus, re.I):
        focus = re.sub(r"^(?:number|quantity|count|no\.?)\s*(?:of|for)?\s*", "", focus, flags=re.I)
    focus = _CONTEXT_END.split(focus, maxsplit=1)[0]
    # In “quantity in the image,” the reference starts the focus. In “how
    # many pictures are in the file,” the images are the subject, not evidence.
    if visual and visual.start() >= intent.end() and _IMAGE.match(focus) and not re.search(r"\b(?:pictured|depicted|visible|shown)\b", question, re.I):
        return None
    targets = tuple(frozenset(value) for part in re.split(r"\s+and\s+|,", focus, flags=re.I)
                    if (value := _terms(part)))
    page = re.search(r"\bpage\s*(\d{1,6})\b", question, re.I)
    figure = re.search(r"\b(?:fig(?:ure)?\.?|image|diagram|chart)\s*(\d+(?:[.\-]\d+)*)\b", question, re.I)
    phrase = intent.group().lower()
    list_all = phrase in {"quantities", "amounts", "counts"} or bool(re.search(r"\b(?:each|list)\b", question, re.I))
    count_objects = phrase not in {"quantity", "quantities", "amount", "amounts", "qty", "how much"} and not list_all
    return QuantityRequest(targets, explicit, list_all, count_objects,
                           int(page.group(1)) if page else None, figure.group(1) if figure else None)


@dataclass(frozen=True)
class ImageRegion:
    document_id: str
    document_name: str
    path: str
    page: int
    region: dict
    caption: str
    layout_method: str
    page_ocr: tuple[dict, ...]


@dataclass(frozen=True)
class QuantityRow:
    label: str
    value: str
    text: str


def _bbox(value) -> tuple[float, float, float, float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        x0, y0, x1, y1 = map(float, value)
    except (TypeError, ValueError, OverflowError):
        return None
    if 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1:
        return x0, y0, x1, y1
    return None


def _caption_number(text: str) -> str | None:
    match = re.match(r"\s*(?:fig(?:ure)?\.?|image|diagram|chart)\s+(\d+(?:[.\-]\d+)*)\b", text, re.I)
    return match.group(1) if match else None


async def _image_regions(db, owner: UUID, selected: list[UUID] | None, request: QuantityRequest,
                         *, pdf_fallback: bool) -> list[ImageRegion]:
    spatial = DocumentPageExtraction.spatial_layout
    statuses = ("ready", "partial", "error") if request.explicit and selected is not None else ("ready", "partial")
    file_types = ("pdf", *_IMAGE_TYPES) if request.explicit else ("pdf",) if pdf_fallback else _IMAGE_TYPES
    statement = select(Document.id, Document.name, Document.stored_path,
                       DocumentPageExtraction.page_number, spatial).join(
        DocumentPageExtraction, DocumentPageExtraction.document_id == Document.id,
    ).where(Document.user_id == owner, Document.status.in_(statuses),
            Document.file_type.in_(file_types),
            # Filter pages before applying the scan budget. Keep this predicate
            # compatible with PostgreSQL and the SQLite test backend, and
            # validate the actual decoded region records before use.
            or_(spatial["method"].as_string() == "rendered-page-ocr",
                func.replace(cast(spatial, String), " ", "").like('%"kind":"figure"%')))
    if selected is not None:
        statement = statement.where(Document.id.in_(selected))
    if request.page is not None:
        statement = statement.where(DocumentPageExtraction.page_number == request.page)
    data = await db.execute(statement.order_by(Document.created_at.desc(), Document.id,
                                                 DocumentPageExtraction.page_number).limit(_PAGE_LIMIT))
    rows = data.all()
    regions = []
    for document_id, name, path, page, layout in rows[:_PAGE_LIMIT]:
        if not isinstance(layout, dict):
            continue
        observed = [region for region in layout.get("regions", [])[:1500]
                    if isinstance(region, dict) and _bbox(region.get("bbox"))]
        captions = {region.get("caption_for"): str(region.get("text", "")) for region in observed
                    if isinstance(region.get("caption_for"), str) and region.get("text")}
        figures = [region for region in observed if region.get("kind") == "figure" and isinstance(region.get("id"), str)]
        if not figures and layout.get("method") == "rendered-page-ocr":
            figures = [{"id": "page-image", "kind": "figure", "bbox": [0, 0, 1, 1]}]
        for region in figures:
            caption = captions.get(region["id"], "")
            if request.figure and _caption_number(caption) != request.figure:
                continue
            image_ocr = tuple(item for item in observed if item.get("kind") == "text" and item.get("text"))
            regions.append(ImageRegion(str(document_id), name, path, page, region, caption,
                                       str(layout.get("method", "")), image_ocr))
    return regions


def is_image_evidence(chunk) -> bool:
    """Standalone image OCR may also appear in ordinary semantic retrieval."""
    extension = Path(chunk.document_name).suffix.lower().lstrip(".")
    return extension in _IMAGE_TYPES or getattr(chunk, "evidence_kind", "") == "visual_patch"


def has_text_quantity(chunks: Sequence, request: QuantityRequest) -> bool:
    """Preserve ordinary text answers when requested items have nearby values."""
    remaining = set(request.targets)
    if not remaining:
        return False
    for chunk in list(chunks)[:64]:
        for line in re.split(r"\n|(?<=[.!?])\s+", str(chunk.content)[:8000]):
            if not _TEXT_VALUE.search(line):
                continue
            words = _terms(line)
            remaining = {target for target in remaining if not target <= words}
            if not remaining:
                return True
    return False


_DIRECT_TEXT_QUANTITY = re.compile(
    r"^(?:how\s+(?P<kind>many|much)\s+|what\s+(?:is|was)\s+(?:the\s+)?"
    r"(?P<metric>(?:[\w-]+\s+){0,2}(?:number|quantity|count|amount))\s+(?:of|for)\s+)"
    r"(?P<focus>.+)$", re.I,
)
_QUESTION_CONTEXT = re.compile(
    r"\s+(?=are\b|is\b|were\b|was\b|do\b|does\b|did\b|can\b|will\b|should\b|"
    r"in\b|at\b|for\b|under\b|above\b|below\b|during\b|before\b|after\b|per\b)", re.I,
)
_TEXT_MEASUREMENT = re.compile(
    rf"(?<![\w.])(?P<number>{_NUMERIC})(?!\d|[.,]\d)"
    rf"(?:\s*(?P<unit>°\s*[CFK]|{_UNIT})(?!\w))?(?!\w)", re.I,
)
_TEXT_LABEL = re.compile(
    r"(?:\b(?:is|are|was|were|equals?|totals?|must\s+not\s+exceed)\b|[:=])\s*"
    r"(?:\b(?:about|approximately|only|at least|at most|up to)\s+)?$", re.I,
)
_QUANTITY_DISTRACTOR = re.compile(
    r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december|"
    r"jan\.?|feb\.?|mar\.?|apr\.?|jun\.?|jul\.?|aug\.?|sep\.?|oct\.?|nov\.?|dec\.?|"
    r"revision|version|model|sku|batch|figure|table|page|step|no\.?|id|not|n't)\s*$", re.I,
)
_COUNT_UNITS = {"pc", "pcs", "piece", "pieces", "unit", "units", "item", "items"}


def _phrase_words(text: str) -> tuple[str, ...]:
    return tuple(term for word in content_tokens(text) for term in _terms(word))


def _exact_text_sentences(content: str):
    # Normalize line wraps in a same-length auxiliary string; cite the original
    # bytes at the resulting offsets, including PDF line breaks.
    searchable = re.sub(r"\n+(?=[a-z0-9(])", lambda match: " " * len(match.group()), content)
    cursor = 0
    for sentence in split_sentences(searchable):
        start = searchable.find(sentence, cursor)
        if start >= 0:
            cursor = start + len(sentence)
            yield start, cursor, content[start:cursor]


def is_tabular_quantity_evidence(chunk) -> bool:
    return (getattr(chunk, "element_type", None) in {"table", "table_row"}
            or getattr(chunk, "evidence_kind", None) == "table_row")


def assemble_text_quantity(question: str, chunks: Sequence, marks: int) -> SourceAnswer | None:
    """Select an exact sentence for a direct prose quantity with explicit evidence."""
    match = _DIRECT_TEXT_QUANTITY.fullmatch(question.strip().rstrip("?.!"))
    if not match or re.search(r"\b(?:and|or|versus|difference|combined|together|more than|less than)\b|[;,?]",
                              match["focus"], re.I):
        return None
    subject, *tail = _QUESTION_CONTEXT.split(match["focus"], maxsplit=1)
    target = _phrase_words(subject)
    if not target or len(target) > 6:
        return None
    qualifier = tail[0] if tail else ""
    required = _terms(qualifier) | _terms(match["metric"] or "")
    if re.search(r"\btotal\b", match["focus"], re.I) or re.search(r"\btotal\b", match["metric"] or "", re.I):
        required.add("total")
    required_values = {m["number"].replace("−", "-") for m in _TEXT_MEASUREMENT.finditer(qualifier)}
    measure = match["kind"] == "much" or (match["metric"] or "").lower().endswith("amount")
    evidence = {}
    unlinked_value = False
    for chunk in chunks[:64]:
        content = str(chunk.content or "")
        if (getattr(chunk, "element_type", None) in {"heading", "header", "footer"}
                or is_tabular_quantity_evidence(chunk)
                or ((quote := getattr(chunk, "knowledge_graph_quote", None)) and quote not in content)):
            continue
        excerpt = content[:8000]
        truncated_end = len(excerpt.rstrip()) if len(content) > len(excerpt) else None
        for start, end, sentence in _exact_text_sentences(excerpt):
            sentence_terms = _terms(sentence)
            if re.search(r"\btotal\b", sentence, re.I):
                sentence_terms.add("total")
            if end == truncated_end or not required <= sentence_terms or len(sentence.split()) > 80:
                continue
            measurements = list(_TEXT_MEASUREMENT.finditer(sentence))
            if not required_values <= {m["number"].replace("−", "-") for m in measurements}:
                continue
            if measurements and set(target) <= sentence_terms:
                unlinked_value = True
            for value in measurements:
                left = re.split(r"[;.!?]|\b(?:and|but|while|whereas)\b", sentence[:value.start()], flags=re.I)[-1]
                unit = re.sub(r"[\s.]", "", (value["unit"] or "").casefold())
                tail_text = sentence[value.end():].lstrip()
                if value["unit"]:
                    tail_text = re.sub(r"^of\s+", "", tail_text, flags=re.I)
                right = tuple(word for token in re.findall(r"[\w-]+", tail_text)[:len(target)]
                              for word in _terms(token)) if re.match(r"[A-Za-z]", tail_text) else ()
                label = _TEXT_LABEL.search(left)
                left_words = _phrase_words(left[:label.start()]) if label else ()
                label_matches = any(left_words[i:i + len(target)] == target
                                    for i in range(len(left_words) - len(target) + 1))
                # The amount must sit next to the item, or follow its numeric
                # predicate. A date or unrelated number in the same paragraph
                # does not establish a quantity.
                negated = re.search(r"\b(?:not|never|without)\b|n't\b", left[:label.start()] if label else left, re.I)
                if (measure and not unit or not measure and unit and unit not in _COUNT_UNITS
                        or _QUANTITY_DISTRACTOR.search(left) or negated
                        or not (right == target or label_matches)):
                    continue
                if unit in _COUNT_UNITS:
                    unit = ""
                number = Decimal(value["number"].replace("−", "-").replace(",", ""))
                evidence.setdefault((number, unit), (chunk, start, end, sentence))
    if not evidence:
        if not unlinked_value:
            return None
        return SourceAnswer(selection={"policy": "direct-text-quantity-v1", "answerStatus": "insufficient_text_quantity",
                                       "textQuantityReason": "unlinked"},
                            warnings=["The number in the retrieved passage is not explicitly tied to the requested quantity."])
    if len(evidence) > 1:
        return SourceAnswer(selection={"policy": "direct-text-quantity-v1", "answerStatus": "insufficient_text_quantity",
                                       "textQuantityReason": "conflicting"},
                            warnings=["The retrieved passages contain different matching quantities."])

    chunk, start, end, sentence = next(iter(evidence.values()))
    words = len(sentence.split())
    block = EvidenceBlock(index=1, content=sentence, chunk_id=str(chunk.chunk_id),
                          document_id=str(chunk.document_id), document_name=chunk.document_name, page=chunk.page,
                          heading_path=getattr(chunk, "heading_path", None), section=getattr(chunk, "section", None))
    unit = {"source": 1, "chunkId": block.chunk_id, "kind": "source_span", "start": start, "end": end,
            "text": sentence, "depth": 0, "headingPath": list(block.heading_path or ()),
            "chunkIndex": getattr(chunk, "chunk_index", None)}
    return SourceAnswer(answer=f"{sentence} [1]", sources=[chunk], blocks=[block], selection={
        "policy": "direct-text-quantity-v1", "answerStatus": "source_answer", "marks": marks, "units": [unit],
        "wordCount": words, "answerWordTarget": words, "evidencePoolWordCount": words,
        "evidencePoolStatus": "sufficient", "answerLengthStatus": "direct_fact", "offsetBasis": "stored_chunk_text",
    })


@dataclass(frozen=True)
class OcrCell:
    text: str
    x0: float
    x1: float
    y0: float
    y1: float


def _line_parts(ocr: Sequence[dict]) -> list[list[OcrCell]]:
    """Group only overlapping, similarly centered OCR boxes into a row."""
    runs = []
    for region in ocr[:192]:
        box = _bbox(region.get("reading_bbox")) or _bbox(region.get("bbox"))
        value = str(region.get("text", "")).strip()
        if not box or not value or len(value) > 180 or "\n" in value:
            continue
        confidence = region.get("confidence")
        if isinstance(confidence, (float, int)) and confidence < .7:
            continue
        x0, y0, x1, y1 = box
        runs.append((y0, y1, x0, x1, value))
    rows: list[list[tuple]] = []
    for run in sorted(runs):
        line = rows[-1] if rows else []
        if line and all(min(run[1], part[1]) - max(run[0], part[0]) >= .6 * min(run[1] - run[0], part[1] - part[0]) for part in line):
            line.append(run)
        else:
            rows.append([run])
    return [[OcrCell(text, x0, x1, y0, y1) for y0, y1, x0, x1, text in sorted(row, key=lambda part: part[2])]
            for row in rows]


_LABEL_HEADER = re.compile(r"(?:item|product|material|part|component)(?:s|\s+(?:name|description))?|description|name", re.I)
_QUANTITY_HEADER = re.compile(rf"(?:qty\.?|quantity|count|amount)(?:\s*\(\s*({_UNIT})\s*\))?", re.I)


def _ruled_quantity_cell(pixels, item_header: OcrCell, quantity_header: OcrCell, value: OcrCell) -> bool:
    """Use continuous ruled columns to disambiguate a distant outer cell."""
    if pixels is None:
        return False
    height, width = pixels.shape
    top = round((quantity_header.y0 + quantity_header.y1) * height / 2)
    bottom = round((value.y0 + value.y1) * height / 2)
    if bottom - top < 12:
        return False
    dark_columns = (pixels[top:bottom] < 145).mean(axis=0) >= .90
    strips = re.finditer(r"1+", "".join("1" if dark else "0" for dark in dark_columns))
    rules = [run.start() / width for run in strips if run.end() - run.start() <= max(3, width * .02)]
    left_border = any(x < item_header.x0 for x in rules)
    separator = any(item_header.x1 < x < min(quantity_header.x0, value.x0) for x in rules)
    right_border = next((x for x in rules if x > quantity_header.x1), None)
    return left_border and separator and right_border is not None and value.x1 < right_border


def _table_rows(lines: Sequence[Sequence[OcrCell]], load_grid: Callable | None = None) -> list[QuantityRow] | None:
    """Pair cells beneath actual Item and Quantity headers when both exist."""
    for index, headers in enumerate(lines):
        labels = [column for column, cell in enumerate(headers) if _LABEL_HEADER.fullmatch(cell.text)]
        values = [column for column, cell in enumerate(headers) if _QUANTITY_HEADER.fullmatch(cell.text)]
        if len(labels) != 1 or len(values) != 1:
            continue
        quantity_column = values[0]
        quantity_header = headers[quantity_column]
        unit = _QUANTITY_HEADER.fullmatch(quantity_header.text).group(1)
        # A short right-aligned numeric cell can start well after the header;
        # split columns by their header centers, not exact text positions.
        anchors = [(cell.x0 + cell.x1) / 2 for cell in headers]
        anchor = anchors[quantity_column]
        padding = max(.06, quantity_header.x1 - quantity_header.x0)
        lower = ((anchors[quantity_column - 1] + anchor) / 2 if quantity_column else
                 max(quantity_header.x0 - padding, anchor - (anchors[1] - anchor) / 2))
        upper = ((anchor + anchors[quantity_column + 1]) / 2 if quantity_column + 1 < len(anchors) else
                 min(quantity_header.x1 + padding, anchor + (anchor - anchors[quantity_column - 1]) / 2))
        result = []
        grid = None
        for line in lines[index + 1:]:
            if any(_QUANTITY_HEADER.fullmatch(cell.text) for cell in line):
                break
            columns: list[list[str]] = [[] for _ in anchors]
            for cell in line:
                center = (cell.x0 + cell.x1) / 2
                column = min(range(len(anchors)), key=lambda col: abs(anchors[col] - center))
                if column == quantity_column and not lower <= center <= upper:
                    # Only extend the outer column when its physical right
                    # edge is visible. OCR can miss a header such as Price.
                    if (quantity_column != len(anchors) - 1 or center < upper
                            or not _VALUE.fullmatch(cell.text)):
                        continue
                    if load_grid is not None:
                        grid = load_grid()
                        load_grid = None
                    if not _ruled_quantity_cell(grid, headers[labels[0]], quantity_header, cell):
                        continue
                columns[column].append(cell.text)
            label = " ".join(columns[labels[0]])
            value = " ".join(columns[quantity_column])
            number = _VALUE.fullmatch(value)
            if label and number and not _LABEL_EXCLUDE.search(label):
                if unit and number.group(2) is None:
                    value += " " + unit
                result.append(QuantityRow(label, value, label + "  " + value))
        return result
    return None


def _quantity_rows(ocr: Sequence[dict], load_grid: Callable | None = None) -> list[QuantityRow]:
    lines = _line_parts(ocr)
    table = _table_rows(lines, load_grid)
    if table is not None:
        return table
    rows = []
    lines = [[cell.text for cell in line] for line in lines]
    has_quantity_column = any(re.search(r"\b(?:quantity|qty|count)\b", " ".join(parts), re.I)
                              and not re.search(r"\d", " ".join(parts)) for parts in lines)
    for parts in lines:
        text = "  ".join(parts)
        trailing = _TRAILING.fullmatch(text)
        leading = _LEADING.fullmatch(text) if not trailing else None
        if trailing:
            label, value, unit = trailing.groups()
            explicit = bool(unit or re.search(r"[:|·]|\s{2,}", label) or has_quantity_column
                            or re.search(r"\b(?:qty|quantity|count|total)\b", label, re.I))
            if not explicit and (len(_terms(label)) > 3 or len(lines) > 1):
                continue
            label, value = label.strip(" :|·\t=–—-"), value + (unit or "")
        elif leading:
            value, label = leading.groups()
            if len(_terms(label)) > 3:
                continue
        else:
            continue
        if (not re.search(r"[A-Za-z]", label) or _LABEL_EXCLUDE.search(label)
                or re.search(r"\d", label) or not _VALUE.fullmatch(value.strip())):
            continue
        rows.append(QuantityRow(label, value.strip(), text))
    return rows


def _match_rows(rows: Sequence[QuantityRow], request: QuantityRequest) -> list[QuantityRow]:
    if request.targets:
        chosen = []
        for target in request.targets:
            matches = [row for row in rows if target <= _terms(row.label)]
            # Broader labels (“bolts”) can match several variants. Return them
            # only when the question asked for the list, never as a single count.
            if not matches or (len(matches) != 1 and not request.list_all):
                return []
            chosen.extend(row for row in matches if row not in chosen)
        return chosen
    if request.list_all:
        return list(rows[:18])
    totals = [row for row in rows if re.search(r"\btotal\b", row.label, re.I)]
    return totals if len(totals) == 1 else list(rows) if len(rows) == 1 else []


def _owner_path(image: ImageRegion, owner: UUID, settings) -> Path:
    root = settings.upload_path.resolve(strict=True)
    owner_dir = (root / str(owner)).resolve(strict=True)
    if owner_dir.relative_to(root).parts != (str(owner),):
        raise ValueError("Image directory does not belong to the requested owner")
    path = Path(image.path).resolve(strict=True)
    path.relative_to(owner_dir)
    return path


def _read_image(image: ImageRegion, owner: UUID, settings, request: QuantityRequest, explicitly_selected: bool,
                ocr_deadline: float):
    from documents.image_ocr import read_figure_ocr
    from documents.ocr import OcrBudgetExhausted, OcrPageFailed, OcrUnavailable

    region = image.region
    ocr = region.get("ocr_regions")
    bbox = region["bbox"]
    if ocr is None and image.layout_method == "rendered-page-ocr" and list(bbox) == [0, 0, 1, 1]:
        ocr = image.page_ocr
    if ocr is None:
        ocr = []
        remaining = ocr_deadline - monotonic()
        if remaining > 0:
            policy_settings = SimpleNamespace(
                ocr_engine=settings.ocr_engine, ocr_dpi=settings.ocr_dpi,
                ocr_page_timeout_seconds=min(settings.ocr_page_timeout_seconds, 6.0, remaining),
                ocr_document_budget_seconds=min(settings.ocr_document_budget_seconds, remaining),
            )
            try:
                ocr = read_figure_ocr(_owner_path(image, owner, settings), image.page, bbox, settings=policy_settings)
            except (OcrBudgetExhausted, OcrPageFailed, OcrUnavailable):
                pass
    ocr = [line for line in ocr if isinstance(line, dict)]

    def load_grid():
        from io import BytesIO

        import numpy as np
        from PIL import Image
        from documents.figures import render_figure_png

        # The rendered crop uses display coordinates. Only trust rule
        # positions when OCR used that same orientation and coordinate frame.
        x0, y0, x1, y1 = bbox
        for line in ocr:
            source_box = _bbox(line.get("bbox"))
            if not source_box:
                return None
            left, top, right, bottom = source_box
            display = ((left - x0) / (x1 - x0), (top - y0) / (y1 - y0),
                       (right - x0) / (x1 - x0), (bottom - y0) / (y1 - y0))
            reading = _bbox(line.get("reading_bbox")) or source_box
            if any(abs(a - b) > .01 for a, b in zip(display, reading)):
                return None
        try:
            png = render_figure_png(_owner_path(image, owner, settings), image.page, bbox)
            with Image.open(BytesIO(png)) as frame:
                frame.thumbnail((900, 900))
                return np.asarray(frame.convert("L"))
        except (OSError, ValueError, RuntimeError):
            return None

    rows = _quantity_rows(ocr, load_grid)
    selected = _match_rows(rows, request)
    if selected:
        return selected, None
    if rows or not request.count_objects or not (request.explicit or explicitly_selected):
        return [], None
    names = _terms(image.caption) | _terms(" ".join(str(line.get("text", "")) for line in ocr))
    round_marks = len(request.targets) == 1 and request.targets[0] in ({"dot"}, {"circle"})
    if request.targets and not round_marks and (len(request.targets) != 1 or not request.targets[0] <= names):
        return [], None
    from io import BytesIO
    import numpy as np
    from PIL import Image
    from documents.figures import render_figure_png
    from documents.visual_count import count_visible_items

    png = render_figure_png(_owner_path(image, owner, settings), image.page, bbox)
    # Sparse pictographs can be misread as a punctuation mark spanning the
    # entire image. Mask only plausible text, using source (not rotated OCR)
    # coordinates converted back into the raster crop's coordinate frame.
    x0, y0, x1, y1 = bbox
    text_boxes = []
    for line in ocr:
        box = _bbox(line.get("bbox"))
        if not box or not any(character.isalnum() for character in str(line.get("text", ""))):
            continue
        left, top, right, bottom = box
        local = _bbox(((left - x0) / (x1 - x0), (top - y0) / (y1 - y0),
                       (right - x0) / (x1 - x0), (bottom - y0) / (y1 - y0)))
        if local and (local[2] - local[0]) * (local[3] - local[1]) < .25:
            text_boxes.append(local)
    with Image.open(BytesIO(png)) as frame:
        count = count_visible_items(np.asarray(frame.convert("RGB")), text_boxes=text_boxes)
    if round_marks and not getattr(count, "round_marks", False) and not request.targets[0] <= names:
        return [], None
    return [], count


def _answer(image: ImageRegion, rows: Sequence[QuantityRow], count) -> SourceAnswer:
    from chat.rag import SourceChunk

    lines = [row.text for row in rows] if rows else [f"{count.count} visibly separate items."]
    content = "\n\n".join(lines)
    region = {"id": image.region["id"], "kind": "figure", "bbox": image.region["bbox"],
              "coordinates": "normalized-top-left", "associatedText": image.caption or image.document_name,
              "association": "visual_quantity", "text": content}
    method = "image_ocr" if rows else "visible_object_count"
    if count is not None:
        region["itemBoxes"] = [list(box) for box in count.boxes]
        region["itemBoxCoordinates"] = "normalized-in-crop"
    identifier = f"visual-quantity:{image.document_id}:{image.page}:{region['id']}"
    source = SourceChunk(identifier, content, 0.0, image.document_id, image.document_name, image.page,
                         element_type="figure", evidence_kind=method, retrieval_path="visual_spatial",
                         spatial_regions=[region])
    units = []
    offset = 0
    for line in lines:
        end = offset + len(line)
        units.append({"source": 1, "chunkId": identifier, "kind": "source_span" if rows else "visual_observation",
                      "text": line, "start": offset if rows else None,
                      "end": end if rows else None, "depth": 0})
        offset = end + 2
    selection = {"policy": "visual-quantity-v1", "answerStatus": "visual_quantity_answer",
                 "visualQuantityMethod": method, "units": units}
    note = ("The quantities are transcribed from the selected image. Check the source crop if any number looks unclear."
            if rows else "Counted clearly separated repeated items in the selected image. The boxes mark the counted items.")
    return SourceAnswer("\n\n".join(f"{line} [1]" for line in lines), [source], selection=selection, warnings=[note])


def unavailable_visual_quantity(reason: str) -> SourceAnswer:
    return SourceAnswer(selection={"policy": "visual-quantity-v1", "answerStatus": "insufficient_visual_quantity",
                                   "visualQuantityReason": reason})


async def resolve_visual_quantity(db, user_id: str, document_ids: Sequence[str] | None, settings,
                                  request: QuantityRequest, *, pdf_fallback: bool = False) -> SourceAnswer | None:
    """Search recorded figures with owner scope before opening any pixels."""
    selected = list(dict.fromkeys(UUID(str(document_id)) for document_id in document_ids)) if document_ids is not None else None
    if selected is not None and not selected:
        return unavailable_visual_quantity("no_selection") if request.explicit else None
    owner = UUID(str(user_id))
    images = await _image_regions(db, owner, selected, request, pdf_fallback=pdf_fallback)
    if not images:
        return unavailable_visual_quantity("no_image") if request.explicit else None
    # If the question identifies a figure by its caption, prefer it over
    # unrelated nearby figures. Item labels within other candidates still
    # decide support when no caption identifies the subject.
    caption_matches = [image for image in images if request.targets
                       and any(target <= _terms(image.caption) for target in request.targets)]
    if len(images) > _CROP_LIMIT and caption_matches:
        images = caption_matches
    if len(images) > _CROP_LIMIT:
        return unavailable_visual_quantity("multiple_images") if request.explicit else None
    if request.count_objects and not request.targets and len(images) > 1:
        return unavailable_visual_quantity("multiple_images") if request.explicit else None
    matches = []
    ocr_deadline = monotonic() + _LAZY_OCR_BUDGET
    from documents.ocr import OcrBudgetExhausted, OcrPageFailed, OcrUnavailable
    for image in images:
        try:
            rows, count = await run_in_threadpool(
                _read_image, image, owner, settings, request, selected is not None and not pdf_fallback, ocr_deadline,
            )
        except (OSError, RuntimeError, ValueError, OcrBudgetExhausted, OcrPageFailed, OcrUnavailable):
            continue
        if rows or count is not None:
            matches.append((image, rows, count))
    if len(matches) == 1:
        return _answer(*matches[0])
    if request.explicit:
        return unavailable_visual_quantity("multiple_images" if matches else "unreadable_or_ambiguous")
    return None
