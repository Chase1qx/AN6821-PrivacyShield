"""Regression cases from the review, independent of generated demo templates."""

from pathlib import Path
from zipfile import ZipFile

import pytest
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from openpyxl import Workbook, load_workbook

from generate_samples import generate
from privacy_shield.detection import DetectionHit, _resolve_overlaps, detect_text
from privacy_shield.models import ALL_CATEGORIES, DetectionConfig
from privacy_shield.service import PrivacyShieldService
from privacy_shield import service as service_module

CONFIG = DetectionConfig(enabled_categories=set(ALL_CATEGORIES))


def excel(path, rows, title="Sheet"):
    book = Workbook()
    book.active.title = title
    for row in rows:
        book.active.append(row)
    book.save(path)
    book.close()
    return path


def hyperlink(paragraph, text, target):
    node = OxmlElement("w:hyperlink")
    node.set(
        qn("r:id"), paragraph.part.relate_to(target, RT.HYPERLINK, is_external=True)
    )
    run = OxmlElement("w:r")
    value = OxmlElement("w:t")
    value.text = text
    run.append(value)
    node.append(run)
    paragraph._p.append(node)


def export(path, output, config=CONFIG):
    service = PrivacyShieldService()
    batch = service.scan_files([path], config)
    return batch, service.export_batch(batch, output)


@pytest.mark.parametrize("kind", ["excel", "word"])
def test_source_changed_since_scan_is_not_delivered(tmp_path, kind):
    path = tmp_path / ("input.xlsx" if kind == "excel" else "input.docx")
    if kind == "excel":
        excel(path, [["Name"], ["Alice Tan"]])
    else:
        doc = Document()
        doc.add_paragraph("Email: alice@example.com")
        doc.save(path)
    service = PrivacyShieldService()
    batch = service.scan_files([path], CONFIG)
    if kind == "excel":
        book = load_workbook(path)
        book.active["A2"] = "New business value"
        book.save(path)
        book.close()
    else:
        doc = Document(path)
        doc.paragraphs[0].text = "New business value"
        doc.save(path)
    changed_bytes = path.read_bytes()
    result = service.export_batch(batch, tmp_path / "out")
    assert result.files[0].error_code == "source_changed"
    assert result.failed_count == 1 and result.files[0].output_path is None
    assert all(c.status == "source_changed" for c in batch.candidates)
    assert path.read_bytes() == changed_bytes
    assert list((tmp_path / "out").iterdir()) == [result.audit_path]


@pytest.mark.parametrize("table", [True, False])
@pytest.mark.parametrize("mode", ["full", "label", "partial"])
def test_word_hyperlink_visible_text_and_relationship_are_removed(
    tmp_path, table, mode
):
    path = tmp_path / "input.docx"
    doc = Document()
    if table:
        tb = doc.add_table(rows=2, cols=1)
        tb.cell(0, 0).text = "Email"
        paragraph = tb.cell(1, 0).paragraphs[0]
    else:
        paragraph = doc.add_paragraph("Contact ")
    hyperlink(paragraph, "alice@example.com", "mailto:alice@example.com")
    doc.core_properties.author = "Alice Tan"
    doc.save(path)
    service = PrivacyShieldService()
    batch = service.scan_files([path], CONFIG)
    assert len(batch.candidates) == 1
    candidate = batch.candidates[0]
    candidate.mask_mode = mode
    result = service.export_batch(batch, tmp_path / "out")
    output = result.files[0].output_path
    assert output and result.verified_count == 1 and candidate.status == "verified"
    reopened = Document(output)
    actual = (
        reopened.tables[0].cell(1, 0).text if table else reopened.paragraphs[0].text
    )
    assert actual == ("" if table else "Contact ") + candidate.masked_value()
    assert reopened.core_properties.author == ""
    with ZipFile(output) as archive:
        text = "\n".join(
            archive.read(n).decode("utf-8")
            for n in archive.namelist()
            if n.endswith((".xml", ".rels"))
        )
    assert "alice@example.com" not in text
    assert "Alice Tan" not in text


def test_hyperlink_shared_with_rejected_candidate_keeps_valid_relationship(tmp_path):
    path = tmp_path / "shared.docx"
    doc = Document()
    paragraph = doc.add_paragraph()
    hyperlink(paragraph, "alice@example.com", "mailto:alice@example.com")
    paragraph.add_run(" and ")
    hyperlink(paragraph, "alice@example.com", "mailto:alice@example.com")
    doc.save(path)
    service = PrivacyShieldService()
    batch = service.scan_files([path], CONFIG)
    batch.candidates[1].approved = False
    result = service.export_batch(batch, tmp_path / "out")
    reopened = Document(result.files[0].output_path)
    assert reopened.paragraphs[0].text == "[EMAIL] and alice@example.com"
    link = reopened.paragraphs[0].hyperlinks[0]
    assert link.address == "mailto:alice@example.com"


def test_excel_bang_sheet_hyperlink_metadata_and_audit(tmp_path):
    path = excel(
        tmp_path / "Alice_Tan_payroll.xlsx",
        [["Email"], ["alice@example.com"]],
        "alice@example.com!2026",
    )
    book = load_workbook(path)
    book.active["A2"].hyperlink = "mailto:alice@example.com"
    book.properties.creator = "Alice Tan"
    book.save(path)
    book.close()
    batch, result = export(path, tmp_path / "out")
    output = result.files[0].output_path
    assert output and "Alice" not in output.name
    book = load_workbook(output)
    assert book.active["A2"].value == "[EMAIL]"
    assert book.active["A2"].hyperlink is None
    assert not book.properties.creator
    book.close()
    audit = load_workbook(result.audit_path)
    values = [
        str(c.value) for sh in audit for row in sh for c in row if c.value is not None
    ]
    audit.close()
    assert not any("alice@example.com" in v or "Alice" in v for v in values)
    assert "Sheet001!A2" in values


def test_partial_raw_suffix_is_not_repeated_in_audit(tmp_path):
    path = excel(tmp_path / "input.xlsx", [["Phone"], ["+65 9000 4567"]])
    service = PrivacyShieldService()
    batch = service.scan_files([path], CONFIG)
    batch.candidates[0].mask_mode = "partial"
    result = service.export_batch(batch, tmp_path / "out")
    with ZipFile(result.audit_path) as archive:
        text = "".join(
            archive.read(n).decode() for n in archive.namelist() if n.endswith(".xml")
        )
    assert "4567" not in text and "[PARTIAL]" in text


@pytest.mark.parametrize("failure", ["raise", "wrong_count"])
def test_failed_export_leaves_no_output_copy_or_temporary_file(
    tmp_path, monkeypatch, failure
):
    path = excel(tmp_path / "input.xlsx", [["Email"], ["alice@example.com"]])

    def broken(source, output, approved):
        output.write_bytes(b"not a verified output")
        if failure == "raise":
            raise RuntimeError("private value must not leak into audit")
        return 0, []

    monkeypatch.setattr(service_module, "export_excel", broken)
    batch, result = export(path, tmp_path / "out")
    assert result.files[0].status == "failed"
    assert result.files[0].output_path is None and result.verified_count == 0
    assert all(c.status == "failed" for c in batch.candidates)
    assert list((tmp_path / "out").iterdir()) == [result.audit_path]
    with ZipFile(result.audit_path) as archive:
        assert b"private value" not in archive.read("xl/worksheets/sheet4.xml")


def test_source_change_during_scan_invalidates_result(tmp_path, monkeypatch):
    path = excel(tmp_path / "input.xlsx", [["Email"], ["alice@example.com"]])
    original_scan = service_module.scan_excel

    def changing(source, config):
        scanned = original_scan(source, config)
        source.write_bytes(source.read_bytes() + b"changed")
        return scanned

    monkeypatch.setattr(service_module, "scan_excel", changing)
    batch = PrivacyShieldService().scan_files([path], CONFIG)
    assert batch.files[0].status == "failed" and not batch.candidates


def test_two_candidates_in_one_paragraph_are_counted_as_two(tmp_path):
    path = tmp_path / "input.docx"
    doc = Document()
    paragraph = doc.add_paragraph()
    paragraph.add_run("Contact ").bold = True
    paragraph.add_run("alice@example.com").italic = True
    paragraph.add_run(" or bob@example.com today.")
    doc.save(path)
    batch, result = export(path, tmp_path / "out")
    assert len(batch.candidates) == result.verified_count == 2
    paragraph = Document(result.files[0].output_path).paragraphs[0]
    assert paragraph.text == "Contact [EMAIL] or [EMAIL] today."
    assert paragraph.runs[0].bold and paragraph.runs[1].italic


def test_vertical_and_nested_word_tables(tmp_path):
    path = tmp_path / "input.docx"
    doc = Document()
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "Name", "Alice Tan"
    table.cell(1, 0).text, table.cell(1, 1).text = "Department", "Finance"
    outer = doc.add_table(rows=1, cols=1)
    outer.cell(0, 0).add_table(rows=1, cols=1).cell(0, 0).text = "nested@example.com"
    doc.save(path)
    batch, result = export(path, tmp_path / "out")
    assert {c.original_value for c in batch.candidates} == {
        "Alice Tan",
        "nested@example.com",
    }
    reopened = Document(result.files[0].output_path)
    assert reopened.tables[0].cell(1, 0).text == "Department"
    assert reopened.tables[0].cell(0, 1).text == "[NAME]"
    assert reopened.tables[1].cell(0, 0).tables[0].cell(0, 0).text == "[EMAIL]"


def test_two_column_horizontal_header_with_department_is_not_a_form(tmp_path):
    path = tmp_path / "horizontal.docx"
    doc = Document()
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "Name", "Department"
    table.cell(1, 0).text, table.cell(1, 1).text = "Alice Tan", "Finance"
    doc.save(path)
    batch, result = export(path, tmp_path / "out")
    assert [c.original_value for c in batch.candidates] == ["Alice Tan"]
    table = Document(result.files[0].output_path).tables[0]
    assert table.cell(0, 1).text == "Department"
    assert table.cell(1, 0).text == "[NAME]"
    assert table.cell(1, 1).text == "Finance"


@pytest.mark.parametrize("variant", ["header", "first_page_header", "even_page_footer"])
def test_header_footer_tables_produce_coverage_warning(tmp_path, variant):
    path = tmp_path / "input.docx"
    doc = Document()
    part = getattr(doc.sections[0], variant)
    part.add_table(rows=1, cols=1, width=1000000).cell(0, 0).text = (
        "private@example.com"
    )
    doc.save(path)
    batch = PrivacyShieldService().scan_files([path], CONFIG)
    assert any("Headers/footers" in warning for warning in batch.files[0].warnings)


def test_late_excel_header_and_configurable_search_limit(tmp_path):
    path = excel(
        tmp_path / "late.xlsx",
        [["Report"]] + [[] for _ in range(19)] + [["Name"], ["Alice Tan"]],
    )
    batch = PrivacyShieldService().scan_files([path], CONFIG)
    assert [c.original_value for c in batch.candidates] == ["Alice Tan"]
    limited = DetectionConfig(enabled_categories={"name"}, header_scan_rows=20)
    batch = PrivacyShieldService().scan_files([path], limited)
    assert not batch.candidates
    assert any("no recognized header" in w for w in batch.files[0].warnings)


def test_name_boundaries_inline_labels_and_priority():
    hits = detect_text(
        "Annual report for Ann",
        DetectionConfig(enabled_categories={"name"}, reference_names=("Ann",)),
    )
    assert [(h.start, h.end) for h in hits] == [(18, 21)]
    hits = detect_text("Please check Name: Alice Tan; Salary: SGD 5,200", CONFIG)
    assert {(h.category, h.value) for h in hits} == {
        ("name", "Alice Tan"),
        ("salary", "SGD 5,200"),
    }
    weak = DetectionHit("name", 0, 20, "long dictionary text", "reference-name", 55)
    strong = DetectionHit("email", 5, 10, "email", "regex-email", 70)
    assert _resolve_overlaps([weak, strong]) == [strong]


def test_formulas_and_hidden_sheets_are_not_silently_rewritten(tmp_path):
    path = excel(
        tmp_path / "input.xlsx",
        [["Email"], ["alice@example.com"], ['="secret@example.com"']],
    )
    book = load_workbook(path)
    hidden = book.create_sheet("Hidden")
    hidden.sheet_state = "hidden"
    hidden.append(["Email"])
    hidden.append(["hidden@example.com"])
    book.save(path)
    book.close()
    batch, result = export(path, tmp_path / "out")
    assert len(batch.candidates) == 2
    book = load_workbook(result.files[0].output_path)
    assert book.active["A3"].value == '="secret@example.com"'
    assert book["Hidden"]["A2"].value == "[EMAIL]"
    book.close()
    assert any("formulas" in w for w in batch.files[0].warnings)


def test_generator_seed_record_count_and_overwrite_guard(tmp_path):
    a, b, c = (tmp_path / name for name in ("a", "b", "c"))
    paths, truth_a = generate(a, 2, 6821, rows=7)
    _, truth_b = generate(b, 2, 6821, rows=7)
    _, truth_c = generate(c, 2, 1234, rows=7)
    assert len(paths) == 4
    assert truth_a.read_text(encoding="utf-8-sig") == truth_b.read_text(
        encoding="utf-8-sig"
    )
    assert truth_a.read_text(encoding="utf-8-sig") != truth_c.read_text(
        encoding="utf-8-sig"
    )
    book = load_workbook(paths[0])
    assert book.active.max_row == 8
    book.close()
    before = truth_a.read_bytes()
    with pytest.raises(FileExistsError):
        generate(a, 1, 1234)
    assert truth_a.read_bytes() == before
    unrelated = a / "my_notes.txt"
    unrelated.write_text("keep")
    generate(a, 1, 1234, overwrite=True)
    assert unrelated.read_text() == "keep"
    assert not (a / "employee_register_02.xlsx").exists()


def test_corrupt_file_is_failed_not_successfully_skipped(tmp_path):
    path = tmp_path / "broken.docx"
    path.write_bytes(b"not an Office document")
    batch, result = export(path, tmp_path / "out")
    assert batch.files[0].status == "failed"
    assert result.failed_count == 1 and result.files[0].error_code == "scan_failed"


def test_audit_counts_scan_warnings_once(tmp_path):
    path = excel(tmp_path / "input.xlsx", [["Email"], ["alice@example.com"]])
    batch, result = export(path, tmp_path / "out")
    book = load_workbook(result.audit_path)
    metrics = dict(book["Summary"].values)
    assert (
        metrics["Scan and export warnings"]
        == batch.warning_count + result.warning_count
    )
    assert book["Warnings"].max_row - 1 == metrics["Scan and export warnings"]
    book.close()
