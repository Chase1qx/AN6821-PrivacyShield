from __future__ import annotations

from datetime import date
from pathlib import Path

from docx import Document
from openpyxl import Workbook, load_workbook

from privacy_shield.detection import detect_text
from privacy_shield.models import DetectionConfig, masking_value
from privacy_shield.service import PrivacyShieldService


def test_detection_covers_confirmed_categories() -> None:
    config = DetectionConfig(
        enabled_categories={
            "name",
            "email",
            "phone",
            "salary",
            "personal_id",
            "dob",
            "address",
        },
        reference_names=("Demo Person A",),
    )
    text = "\n".join(
        [
            "Employee Name: Demo Person B",
            "Email: demo@example.com",
            "Phone: +65 9000 0001",
            "Monthly Salary: SGD 5,200",
            "Employee ID: TEST-ID-001",
            "Date of Birth: 1990-01-15",
            "Home Address: 1 Example Road, Singapore 000001",
            "Demo Person A attended the review.",
        ]
    )
    categories = {hit.category for hit in detect_text(text, config)}
    assert categories == {
        "name",
        "email",
        "phone",
        "salary",
        "personal_id",
        "dob",
        "address",
    }


def test_masking_modes_cover_full_label_and_optional_partial() -> None:
    assert masking_value("demo@example.com", "email", "full") == "****"
    assert masking_value("demo@example.com", "email", "label") == "[EMAIL]"
    assert masking_value("+65 9000 4567", "phone", "partial") == "****4567"
    assert masking_value("1234", "phone", "partial") == "****"


def test_excel_scan_and_export_preserve_source(tmp_path: Path) -> None:
    source = tmp_path / "employees.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Employees"
    sheet.append(["Name", "Email", "Department", "Monthly Salary", "Employee ID"])
    sheet.append(
        [
            "Demo Person A",
            "demo@example.com",
            "Finance",
            5200,
            "TEST-ID-001",
        ]
    )
    workbook.save(source)
    workbook.close()

    service = PrivacyShieldService()
    config = DetectionConfig(
        enabled_categories={"name", "email", "salary", "personal_id"}
    )
    batch = service.scan_files([source], config)
    assert len(batch.files) == 1
    assert {item.category for item in batch.candidates} == {
        "name",
        "email",
        "salary",
        "personal_id",
    }
    result = service.export_batch(batch, tmp_path / "out")
    output = result.files[0].output_path
    assert output is not None and output.exists()
    assert result.verified_count == 4

    original = load_workbook(source, data_only=False)
    masked = load_workbook(output, data_only=False)
    try:
        assert original["Employees"]["A2"].value == "Demo Person A"
        assert masked["Employees"]["A2"].value == "[NAME]"
        assert masked["Employees"]["B2"].value == "[EMAIL]"
        assert masked["Employees"]["C2"].value == "Finance"
        assert masked["Employees"]["D2"].value == "[SALARY]"
        assert masked["Employees"]["E2"].value == "[PERSONAL_ID]"
    finally:
        original.close()
        masked.close()


def test_word_scan_and_export_table_and_labels(tmp_path: Path) -> None:
    source = tmp_path / "contract.docx"
    document = Document()
    document.add_paragraph("Employee Name: Demo Person A")
    document.add_paragraph("Email: demo@example.com")
    table = document.add_table(rows=2, cols=3)
    table.cell(0, 0).text = "Phone"
    table.cell(0, 1).text = "Date of Birth"
    table.cell(0, 2).text = "Address"
    table.cell(1, 0).text = "+65 9000 0001"
    table.cell(1, 1).text = str(date(1990, 1, 15))
    table.cell(1, 2).text = "1 Example Road, Singapore 000001"
    document.save(source)

    service = PrivacyShieldService()
    config = DetectionConfig(
        enabled_categories={"name", "email", "phone", "dob", "address"}
    )
    batch = service.scan_files([source], config)
    assert {item.category for item in batch.candidates} == {
        "name",
        "email",
        "phone",
        "dob",
        "address",
    }
    result = service.export_batch(batch, tmp_path / "out")
    output = result.files[0].output_path
    assert output is not None and output.exists()
    assert result.verified_count == 5

    masked = Document(output)
    assert masked.paragraphs[0].text == "Employee Name: [NAME]"
    assert masked.paragraphs[1].text == "Email: [EMAIL]"
    assert masked.tables[0].cell(1, 0).text == "[PHONE]"
    assert masked.tables[0].cell(1, 1).text == "[DOB]"
    assert masked.tables[0].cell(1, 2).text == "[ADDRESS]"


def test_audit_report_does_not_contain_raw_values(tmp_path: Path) -> None:
    source = tmp_path / "employee.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Email"])
    sheet.append(["private.person@example.com"])
    workbook.save(source)
    workbook.close()

    service = PrivacyShieldService()
    batch = service.scan_files(
        [source],
        DetectionConfig(enabled_categories={"email"}),
    )
    result = service.export_batch(batch, tmp_path / "out")
    audit = load_workbook(result.audit_path, data_only=True)
    try:
        values = [
            str(cell.value)
            for worksheet in audit.worksheets
            for row in worksheet.iter_rows()
            for cell in row
            if cell.value is not None
        ]
    finally:
        audit.close()
    assert not any("private.person@example.com" in value for value in values)


def test_rejected_candidate_is_not_exported(tmp_path: Path) -> None:
    source = tmp_path / "reject.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Name", "Email"])
    sheet.append(["Demo Person A", "keep.me@example.com"])
    workbook.save(source)
    workbook.close()

    service = PrivacyShieldService()
    batch = service.scan_files(
        [source],
        DetectionConfig(enabled_categories={"name", "email"}),
    )
    for candidate in batch.candidates:
        if candidate.category == "email":
            candidate.approved = False
    result = service.export_batch(batch, tmp_path / "out")
    output = result.files[0].output_path
    assert output is not None

    masked = load_workbook(output, data_only=False)
    try:
        assert masked.active["A2"].value == "[NAME]"
        assert masked.active["B2"].value == "keep.me@example.com"
    finally:
        masked.close()


def test_candidate_masking_modes_are_applied_on_export(tmp_path: Path) -> None:
    source = tmp_path / "masking-modes.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Email", "Phone", "Name"])
    sheet.append(["demo@example.com", "+65 9000 4567", "Demo Person A"])
    workbook.save(source)
    workbook.close()

    service = PrivacyShieldService()
    batch = service.scan_files(
        [source],
        DetectionConfig(
            enabled_categories={"email", "phone", "name"},
            reference_names=("Demo Person A",),
        ),
    )
    for candidate in batch.candidates:
        candidate.mask_mode = {
            "email": "full",
            "phone": "partial",
            "name": "label",
        }[candidate.category]

    result = service.export_batch(batch, tmp_path / "out")
    output = result.files[0].output_path
    assert output is not None

    masked = load_workbook(output, data_only=False)
    try:
        assert masked.active["A2"].value == "****"
        assert masked.active["B2"].value == "****4567"
        assert masked.active["C2"].value == "[NAME]"
    finally:
        masked.close()


def test_word_replaces_name_split_across_runs(tmp_path: Path) -> None:
    source = tmp_path / "split-runs.docx"
    document = Document()
    paragraph = document.add_paragraph("Please contact ")
    paragraph.add_run("Demo ")
    paragraph.add_run("Person A today.")
    document.save(source)

    service = PrivacyShieldService()
    batch = service.scan_files(
        [source],
        DetectionConfig(
            enabled_categories={"name"},
            reference_names=("Demo Person A",),
        ),
    )
    assert len(batch.candidates) == 1
    result = service.export_batch(batch, tmp_path / "out")
    output = result.files[0].output_path
    assert output is not None
    assert Document(output).paragraphs[0].text == "Please contact [NAME] today."


def test_corrupt_file_does_not_block_batch(tmp_path: Path) -> None:
    good = tmp_path / "good.xlsx"
    workbook = Workbook()
    workbook.active.append(["Email"])
    workbook.active.append(["good@example.com"])
    workbook.save(good)
    workbook.close()

    bad = tmp_path / "bad.docx"
    bad.write_bytes(b"not a docx file")

    service = PrivacyShieldService()
    batch = service.scan_files(
        [good, bad],
        DetectionConfig(enabled_categories={"email"}),
    )
    assert len(batch.candidates) == 1
    assert any(not file.candidates for file in batch.files)

    result = service.export_batch(batch, tmp_path / "out")
    outputs = {item.source_path.name: item.output_path for item in result.files}
    assert outputs["good.xlsx"] is not None
    assert outputs["bad.docx"] is None
