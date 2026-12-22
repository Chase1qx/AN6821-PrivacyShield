"""Office adapters. Verification covers approved text, not complete anonymity."""

from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Callable
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile

from docx import Document
from docx.oxml.ns import qn
from docx.text.run import Run
from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.packaging.core import DocumentProperties
from openpyxl.styles import PatternFill

from .detection import category_for_header, detect_text, normalize_header
from .models import (
    Candidate,
    DetectionConfig,
    MaskingSettings,
    ProcessorScan,
    masking_value,
)
from .nlp_detection import MAX_TEXT_LENGTH


class ExportValidationError(ValueError):
    """A selected replacement could not be applied or independently verified."""


REVIEW_TIER_COLORS = {
    "high": "FFF1D6",
    "medium": "FFD49A",
    "low": "F4A261",
}
_TIER_STRENGTH = {"high": 0, "medium": 1, "low": 2}

# NLP is intentionally limited to free-text style content. Structured columns
# already receive a high-confidence category from their header and should not
# pay the cost of a transformer inference.
NLP_MIN_LONG_TEXT_LENGTH = 24
NLP_MIN_UNLABELLED_TEXT_LENGTH = 60
LONG_TEXT_HEADER_ALIASES = frozenset(
    {
        "details",
        "detail",
        "notes",
        "note",
        "remarks",
        "remark",
        "description",
        "descriptions",
        "comments",
        "comment",
        "summary",
        "message",
        "messages",
        "content",
        "additional information",
        "additional info",
        "other information",
        "other info",
        "free text",
        "bio",
        "biography",
        "background",
        "task",
        "tasks",
        "job description",
        "详细信息",
        "详情",
        "备注",
        "说明",
        "描述",
        "补充信息",
        "其他信息",
        "内容",
        "摘要",
        "留言",
        "任务",
        "任务详情",
        "工作内容",
        "个人简介",
        "简介",
    }
)
ProgressCallback = Callable[[float], None]


def _weakest_tier(candidates: list[Candidate]) -> str:
    return max((candidate.tier for candidate in candidates), key=_TIER_STRENGTH.get)


def _candidates(
    path,
    kind,
    location,
    text,
    config,
    context=None,
    safe_location="",
    *,
    allow_nlp=True,
):
    return [
        Candidate(
            file_path=path,
            file_kind=kind,
            location=location,
            category=hit.category,
            original_value=hit.value,
            start=hit.start,
            end=hit.end,
            source_text=text,
            rule_id=hit.rule_id,
            whole_value=context in config.enabled_categories,
            safe_location=safe_location or location,
            approved=not hit.is_nlp,
            status="needs_review" if hit.is_nlp else "pending",
            confidence=hit.confidence,
            tier=hit.tier,
            evidence=hit.evidence or (hit.rule_id,),
            nlp_only=hit.is_nlp,
        )
        for hit in detect_text(
            text,
            config,
            context_category=context,
            allow_nlp=allow_nlp,
        )
    ]


def _package_warnings(path: Path) -> list[str]:
    with ZipFile(path) as archive:
        names = archive.namelist()
    checks = [
        ("docProps/custom.xml", "Custom document properties"),
        ("word/comments", "Word comments"),
        ("word/footnotes", "Footnotes"),
        ("word/endnotes", "Endnotes"),
        ("customXml/", "Custom XML content"),
        ("word/embeddings/", "Embedded objects"),
        ("xl/embeddings/", "Embedded objects"),
    ]
    return [
        f"{label} are not scanned or removed."
        for prefix, label in checks
        if any(n.startswith(prefix) for n in names)
    ]


def _is_long_text_header(value: object) -> bool:
    normalized = normalize_header(value)
    return bool(normalized) and any(
        normalize_header(alias) == normalized for alias in LONG_TEXT_HEADER_ALIASES
    )


def _excel_header_layout(sheet, config):
    best_row, best_sensitive, best_long_text, best_score = 0, {}, set(), 0
    for row in sheet.iter_rows(max_row=min(sheet.max_row, config.header_scan_rows)):
        sensitive = {}
        long_text = set()
        for cell in row:
            if isinstance(cell, MergedCell):
                continue
            category = category_for_header(cell.value)
            if category in config.enabled_categories:
                sensitive[cell.column] = category
            if _is_long_text_header(cell.value):
                long_text.add(cell.column)
        score = len(sensitive) * 2 + len(long_text)
        if score > best_score:
            best_row = row[0].row
            best_sensitive = sensitive
            best_long_text = long_text
            best_score = score
    return best_row, best_sensitive, best_long_text


def _excel_allow_nlp(
    text: str,
    *,
    column: int,
    row: int,
    header_row: int,
    context: str | None,
    long_text_columns: set[int],
    config: DetectionConfig,
) -> bool:
    if not config.use_nlp or context is not None or row <= header_row > 0:
        return False
    if category_for_header(text):
        return False
    if not any(character.isalpha() for character in text):
        return False
    stripped_length = len(text.strip())
    if stripped_length < NLP_MIN_LONG_TEXT_LENGTH:
        return False
    if column in long_text_columns:
        return True
    return stripped_length >= NLP_MIN_UNLABELLED_TEXT_LENGTH


def _report_progress(progress: ProgressCallback | None, value: float) -> None:
    if progress is not None:
        progress(max(0.0, min(1.0, value)))


def scan_excel(
    path: Path,
    config: DetectionConfig,
    progress: ProgressCallback | None = None,
) -> ProcessorScan:
    _report_progress(progress, 0.0)
    result = ProcessorScan(warnings=_package_warnings(path))
    workbook = load_workbook(path, data_only=False)
    try:
        sheets = workbook.worksheets
        total_units = sum(
            max(0, sheet.max_row) * max(0, sheet.max_column) for sheet in sheets
        )
        processed = 0
        last_report = 0.0
        for si, sheet in enumerate(sheets, 1):
            safe = f"Sheet{si:03d}"
            header_row, header_map, long_text_columns = _excel_header_layout(
                sheet, config
            )
            if not header_map and not long_text_columns:
                result.warnings.append(
                    f"{safe}: no recognized header in the first {config.header_scan_rows} rows; "
                    "field-context detection was not used, while free-text rules and eligible NLP still ran."
                )
            if sheet.sheet_state != "visible":
                result.warnings.append(f"{safe}: hidden sheet content was scanned.")
            counts = defaultdict(int)
            for row in sheet.iter_rows():
                for cell in row:
                    processed += 1
                    now = time.monotonic()
                    if total_units and (
                        total_units <= 5_000
                        or processed % 100 == 0
                        or now - last_report >= 0.05
                    ):
                        _report_progress(
                            progress, min(0.999, processed / total_units)
                        )
                        last_report = now
                    if isinstance(cell, MergedCell):
                        continue
                    counts["comments"] += bool(cell.comment)
                    counts["hyperlinks"] += bool(cell.hyperlink)
                    if cell.data_type == "f":
                        counts["formulas"] += 1
                        continue
                    if cell.value is None:
                        continue
                    context = (
                        header_map.get(cell.column)
                        if cell.row > header_row > 0
                        else None
                    )
                    if category_for_header(cell.value):
                        context = None  # Repeated heading, not a personal value.
                    text = str(cell.value)
                    allow_nlp = _excel_allow_nlp(
                        text,
                        column=cell.column,
                        row=cell.row,
                        header_row=header_row,
                        context=context,
                        long_text_columns=long_text_columns,
                        config=config,
                    )
                    nlp_too_long = allow_nlp and len(text) > MAX_TEXT_LENGTH
                    if nlp_too_long:
                        message = "NLP skipped text blocks over 250,000 characters; other detection rules still ran."
                        if message not in result.warnings:
                            result.warnings.append(message)
                    run_nlp = allow_nlp and not nlp_too_long
                    candidates = _candidates(
                        path,
                        "Excel",
                        f"{sheet.title}!{cell.coordinate}",
                        text,
                        config,
                        context,
                        f"{safe}!{cell.coordinate}",
                        allow_nlp=run_nlp,
                    )
                    if run_nlp:
                        result.nlp_blocks += 1
                    result.candidates.extend(candidates)
            for key in ("formulas", "comments"):
                if counts[key]:
                    result.warnings.append(
                        f"{safe}: {counts[key]} {key} were not processed; review manually."
                    )
            if counts["hyperlinks"]:
                result.warnings.append(
                    f"{safe}: hyperlink targets are not detected separately; links on approved cells will be removed."
                )
            for present, label in [
                (sheet._images, "images"),
                (sheet._charts, "charts"),
                (sheet.merged_cells.ranges, "merged cells"),
            ]:
                if present:
                    result.warnings.append(
                        f"{safe}: contains {label}; review manually."
                    )
            if any(
                (
                    sheet.oddHeader,
                    sheet.oddFooter,
                    sheet.evenHeader,
                    sheet.evenFooter,
                    sheet.firstHeader,
                    sheet.firstFooter,
                )
            ):
                result.warnings.append(
                    f"{safe}: print headers/footers are not processed."
                )
        result.warnings.append(
            "Sheet names, unselected links, formulas and unsupported content may retain sensitive information. Standard core properties are cleared on export."
        )
        _report_progress(progress, 1.0)
    finally:
        workbook.close()
    return result


def _expected_text(
    current: str,
    candidates: list[Candidate],
    masking: MaskingSettings | None = None,
) -> str:
    if any(c.source_text != current for c in candidates):
        raise ExportValidationError("Source text changed; scan the file again.")
    ordered = sorted(candidates, key=lambda c: c.start)
    previous_end = -1
    for c in ordered:
        if not 0 <= c.start < c.end <= len(current) or c.start < previous_end:
            raise ExportValidationError("Invalid or overlapping replacement ranges.")
        if current[c.start : c.end] != c.original_value:
            raise ExportValidationError("Source value changed; scan the file again.")
        previous_end = c.end
    if any(c.whole_value for c in candidates):
        if len(candidates) != 1:
            raise ExportValidationError("Conflicting whole-field replacements.")
        return candidates[0].masked_value(masking)
    expected = current
    for c in reversed(ordered):
        expected = (
            expected[: c.start]
            + masking_value(c.original_value, c.category, c.mask_mode, masking)
            + expected[c.end :]
        )
    return expected


def _group(approved):
    grouped = defaultdict(list)
    for c in approved:
        grouped[c.location].append(c)
    return grouped


def export_excel(
    source_path: Path,
    output_path: Path,
    approved: list[Candidate],
    masking: MaskingSettings | None = None,
):
    workbook = load_workbook(source_path, data_only=False)
    expected = {}
    try:
        for location, candidates in _group(approved).items():
            sheet_name, coordinate = location.rsplit("!", 1)
            cell = workbook[sheet_name][coordinate]
            if cell.data_type == "f":
                raise ExportValidationError("A target became a formula; scan again.")
            value = _expected_text(str(cell.value), candidates, masking)
            cell.value, cell.hyperlink = value, None
            expected[location] = value
        workbook.properties = DocumentProperties(creator="", lastModifiedBy="")
        workbook.save(output_path)
    finally:
        workbook.close()
    check = load_workbook(output_path, data_only=False)
    try:
        for location, value in expected.items():
            sheet_name, coordinate = location.rsplit("!", 1)
            cell = check[sheet_name][coordinate]
            if cell.value != value or cell.hyperlink is not None:
                raise ExportValidationError("Excel output verification failed.")
    finally:
        check.close()
    return len(approved), []


def _iter_table_paragraphs(table, prefix, seen):
    if not table.rows:
        return
    first = table.rows[0].cells
    other_headings = {
        "department",
        "dept",
        "\u90e8\u95e8",
        "revenue",
        "status",
        "notes",
        "\u5907\u6ce8",
    }
    vertical = (
        len(first) == 2
        and category_for_header(first[0].text)
        and first[1].text.strip()
        and not category_for_header(first[1].text)
        and normalize_header(first[1].text) not in other_headings
    )
    headers = (
        {}
        if vertical
        else {
            i: category_for_header(c.text)
            for i, c in enumerate(first)
            if category_for_header(c.text)
        }
    )
    for ri, row in enumerate(table.rows, 1):
        for ci, cell in enumerate(row.cells, 1):
            if cell._tc in seen:
                continue
            seen.add(cell._tc)
            context = (
                category_for_header(row.cells[0].text)
                if vertical and ci == 2
                else headers.get(ci - 1) if not vertical and ri > 1 else None
            )
            if category_for_header(cell.text):
                context = None
            for pi, paragraph in enumerate(cell.paragraphs, 1):
                yield f"{prefix} / R{ri}C{ci} / P{pi}", paragraph, context
            for ni, nested in enumerate(cell.tables, 1):
                yield from _iter_table_paragraphs(
                    nested, f"{prefix} / R{ri}C{ci} / Nested {ni}", seen
                )


def _iter_word_paragraphs(document):
    for i, paragraph in enumerate(document.paragraphs, 1):
        yield f"Body / P{i:04d}", paragraph, None
    seen = set()
    for i, table in enumerate(document.tables, 1):
        yield from _iter_table_paragraphs(table, f"Table {i}", seen)


def _word_warnings(document, path):
    warnings = _package_warnings(path)
    checks = {
        "txbxContent": "text boxes",
        "ins": "tracked insertions",
        "del": "tracked deletions",
        "sdt": "content controls",
        "drawing": "drawings/images",
        "pict": "pictures",
        "instrText": "field codes",
    }
    for tag, label in checks.items():
        if document.element.xpath(f".//w:{tag}"):
            warnings.append(
                f"Document contains {label}; these structures are not processed."
            )
    for rel in document.part.rels.values():
        if rel.reltype.endswith(("/header", "/footer")):
            if rel.target_part.element.xpath(
                ".//w:t | .//w:tbl | .//w:drawing | .//w:pict"
            ):
                warnings.append(
                    "Headers/footers contain text, tables or objects; review manually. They are not processed."
                )
                break
    warnings.append(
        "Unselected links and unsupported content may retain sensitive information. Standard core properties are cleared on export."
    )
    return warnings


def scan_word(
    path: Path,
    config: DetectionConfig,
    progress: ProgressCallback | None = None,
) -> ProcessorScan:
    _report_progress(progress, 0.0)
    document = Document(path)
    result = ProcessorScan(warnings=_word_warnings(document, path))
    paragraphs = list(_iter_word_paragraphs(document))
    total = max(1, len(paragraphs))
    for index, (location, paragraph, context) in enumerate(paragraphs, 1):
        _report_progress(progress, min(0.999, (index - 1) / total))
        text = paragraph.text
        allow_nlp = (
            config.use_nlp
            and context is None
            and not category_for_header(text)
            and len(text.strip()) >= NLP_MIN_LONG_TEXT_LENGTH
            and any(character.isalpha() for character in text)
        )
        nlp_too_long = allow_nlp and len(text) > MAX_TEXT_LENGTH
        if nlp_too_long:
            message = "NLP skipped text blocks over 250,000 characters; other detection rules still ran."
            if message not in result.warnings:
                result.warnings.append(message)
        run_nlp = allow_nlp and not nlp_too_long
        if text.strip():
            candidates = _candidates(
                path,
                "Word",
                location,
                text,
                config,
                context,
                allow_nlp=run_nlp,
            )
            if run_nlp:
                result.nlp_blocks += 1
            result.candidates.extend(candidates)
    _report_progress(progress, 1.0)
    return result


def _runs(paragraph):
    # Paragraph.text includes hyperlink text; Paragraph.runs excludes it.
    result = []
    for item in paragraph.iter_inner_content():
        result.extend([item] if isinstance(item, Run) else item.runs)
    return result


def _unlink_selected(paragraph, ranges):
    cursor = 0
    for item in list(paragraph.iter_inner_content()):
        length = len(item.text)
        if not isinstance(item, Run) and any(
            a < cursor + length and b > cursor for a, b in ranges
        ):
            node = item._hyperlink
            rid = node.get(qn("r:id"))
            parent = node.getparent()
            index = parent.index(node)
            for child in list(node):
                parent.insert(index, child)
                index += 1
            parent.remove(node)
            if rid and not any(
                el.get(qn("r:id")) == rid for el in paragraph.part.element.iter()
            ):
                paragraph.part.drop_rel(rid)
        cursor += length


def _replace_run_span(paragraph, start, end, replacement):
    runs = _runs(paragraph)
    if "".join(r.text for r in runs) != paragraph.text:
        raise ExportValidationError("Unsupported Word text mapping.")
    cursor, inserted = 0, False
    for run in runs:
        original = run.text
        run_end = cursor + len(original)
        if run_end > start and cursor < end:
            if run._r.xpath(
                "./w:drawing | ./w:pict | ./w:object | ./w:fldChar | ./w:instrText"
            ):
                raise ExportValidationError(
                    "A selected Word run contains an unsupported object or field."
                )
            a, b = max(0, start - cursor), min(len(original), end - cursor)
            run.text = (
                original[:a] + (replacement if not inserted else "") + original[b:]
            )
            inserted = True
        cursor = run_end
    if not inserted:
        raise ExportValidationError("Word replacement did not map to text.")


def _clear_word_properties(document):
    props = document.core_properties
    for name in (
        "author",
        "last_modified_by",
        "title",
        "subject",
        "comments",
        "keywords",
        "category",
        "identifier",
        "language",
        "version",
        "content_status",
    ):
        setattr(props, name, "")
    props.created = props.modified = datetime(2000, 1, 1)
    props.revision = 1


def export_word(
    source_path: Path,
    output_path: Path,
    approved: list[Candidate],
    masking: MaskingSettings | None = None,
):
    document = Document(source_path)
    paragraphs = {loc: p for loc, p, _ in _iter_word_paragraphs(document)}
    expected = {}
    for location, candidates in _group(approved).items():
        paragraph = paragraphs.get(location)
        if paragraph is None:
            raise ExportValidationError("A reviewed Word location no longer exists.")
        current = paragraph.text
        target = _expected_text(current, candidates, masking)
        whole = candidates[0].whole_value
        ranges = (
            [(0, len(current))] if whole else [(c.start, c.end) for c in candidates]
        )
        _unlink_selected(paragraph, ranges)
        if whole:
            _replace_run_span(paragraph, 0, len(current), target)
        else:
            for c in sorted(candidates, key=lambda c: c.start, reverse=True):
                _replace_run_span(
                    paragraph,
                    c.start,
                    c.end,
                    masking_value(c.original_value, c.category, c.mask_mode, masking),
                )
        if paragraph.text != target:
            raise ExportValidationError(
                "Word replacement verification failed before saving."
            )
        expected[location] = target
    _clear_word_properties(document)
    document.save(output_path)
    check = Document(output_path)
    paragraphs = {loc: p for loc, p, _ in _iter_word_paragraphs(check)}
    for location, target in expected.items():
        paragraph = paragraphs.get(location)
        if paragraph is None or paragraph.text != target:
            raise ExportValidationError("Word output verification failed.")
    return len(approved), []


def export_review_excel(
    source_path: Path,
    output_path: Path,
    approved: list[Candidate],
):
    """Save an unsafe review copy with approved cells shaded by weakest tier."""

    workbook = load_workbook(source_path, data_only=False)
    expected: dict[str, str] = {}
    try:
        for location, candidates in _group(approved).items():
            sheet_name, coordinate = location.rsplit("!", 1)
            cell = workbook[sheet_name][coordinate]
            if cell.data_type == "f":
                raise ExportValidationError("A review target became a formula; scan again.")
            tier = _weakest_tier(candidates)
            color = REVIEW_TIER_COLORS[tier]
            cell.fill = PatternFill(fill_type="solid", fgColor=color, bgColor=color)
            expected[location] = tier
        workbook.save(output_path)
    finally:
        workbook.close()

    source_check = load_workbook(source_path, data_only=False)
    review_check = load_workbook(output_path, data_only=False)
    try:
        for location, tier in expected.items():
            sheet_name, coordinate = location.rsplit("!", 1)
            source_value = source_check[sheet_name][coordinate].value
            review_cell = review_check[sheet_name][coordinate]
            if review_cell.value != source_value:
                raise ExportValidationError("Review copy changed source content.")
            color = (review_cell.fill.fgColor.rgb or "")[-6:].upper()
            if review_cell.fill.fill_type != "solid" or color != REVIEW_TIER_COLORS[tier]:
                raise ExportValidationError("Review highlight verification failed.")
    finally:
        source_check.close()
        review_check.close()
    return len(approved), []


def _split_run_at(paragraph, position: int) -> None:
    cursor = 0
    for run in list(_runs(paragraph)):
        text = run.text
        end = cursor + len(text)
        if cursor < position < end:
            if run._r.xpath(
                "./w:drawing | ./w:pict | ./w:object | ./w:fldChar | ./w:instrText"
            ):
                raise ExportValidationError(
                    "A highlighted Word span intersects an unsupported object or field."
                )
            cut = position - cursor
            original_xml = deepcopy(run._r)
            suffix = text[cut:]
            run.text = text[:cut]
            suffix_run = Run(original_xml, run._parent)
            suffix_run.text = suffix
            run._r.addnext(suffix_run._r)
            return
        cursor = end


def _set_run_shading(run: Run, color: str) -> None:
    properties = run._r.get_or_add_rPr()
    existing = properties.find(qn("w:shd"))
    if existing is not None:
        properties.remove(existing)
    from docx.oxml import OxmlElement

    shading = OxmlElement("w:shd")
    shading.set(qn("w:val"), "clear")
    shading.set(qn("w:color"), "auto")
    shading.set(qn("w:fill"), color)
    properties.append(shading)


def _shade_run_span(paragraph, start: int, end: int, color: str) -> None:
    _split_run_at(paragraph, end)
    _split_run_at(paragraph, start)
    cursor = 0
    matched = False
    for run in _runs(paragraph):
        run_end = cursor + len(run.text)
        if cursor >= start and run_end <= end and run_end > cursor:
            _set_run_shading(run, color)
            matched = True
        cursor = run_end
    if not matched:
        raise ExportValidationError("A reviewed Word span could not be highlighted.")


def _run_color(run: Run) -> str:
    properties = run._r.rPr
    if properties is None:
        return ""
    shading = properties.find(qn("w:shd"))
    return (shading.get(qn("w:fill")) if shading is not None else "") or ""


def export_review_word(
    source_path: Path,
    output_path: Path,
    approved: list[Candidate],
):
    """Save an unsafe Word review copy, shading exact approved text spans."""

    document = Document(source_path)
    paragraphs = {loc: p for loc, p, _ in _iter_word_paragraphs(document)}
    expected: dict[str, tuple[str, list[Candidate]]] = {}
    for location, candidates in _group(approved).items():
        paragraph = paragraphs.get(location)
        if paragraph is None:
            raise ExportValidationError("A reviewed Word location no longer exists.")
        expected[location] = (paragraph.text, candidates)
        for candidate in sorted(candidates, key=lambda item: item.start, reverse=True):
            _shade_run_span(
                paragraph,
                candidate.start,
                candidate.end,
                REVIEW_TIER_COLORS[candidate.tier],
            )
        if paragraph.text != expected[location][0]:
            raise ExportValidationError("Review copy changed source text.")
    document.save(output_path)

    check = Document(output_path)
    paragraphs = {loc: p for loc, p, _ in _iter_word_paragraphs(check)}
    for location, (original_text, candidates) in expected.items():
        paragraph = paragraphs.get(location)
        if paragraph is None or paragraph.text != original_text:
            raise ExportValidationError("Review copy text verification failed.")
        runs = _runs(paragraph)
        for candidate in candidates:
            cursor = 0
            covered = 0
            wanted = REVIEW_TIER_COLORS[candidate.tier]
            for run in runs:
                run_end = cursor + len(run.text)
                overlap = max(0, min(run_end, candidate.end) - max(cursor, candidate.start))
                if overlap:
                    if _run_color(run).upper() != wanted:
                        raise ExportValidationError("Review highlight verification failed.")
                    covered += overlap
                cursor = run_end
            if covered != candidate.end - candidate.start:
                raise ExportValidationError("Review highlight coverage verification failed.")
    return len(approved), []
