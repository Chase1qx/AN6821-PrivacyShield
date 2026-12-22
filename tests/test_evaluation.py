"""Small Office evaluation checks; no model training or score optimization."""

import csv
from pathlib import Path
from types import SimpleNamespace

import pytest
from docx import Document
from openpyxl import load_workbook

from generate_samples import generate
from evaluate import compare, read_texts, load_truth, candidate_key, check_masks
from privacy_shield.models import DetectionConfig
from privacy_shield.service import PrivacyShieldService
from privacy_shield.detection import detect_text


@pytest.mark.parametrize("punctuation", [".", ",", ";", ")"])
def test_email_at_sentence_end_is_still_detected(punctuation):
    hits = detect_text(
        "Contact person@example.com" + punctuation,
        DetectionConfig(enabled_categories={"email"}),
    )
    assert [h.value for h in hits] == ["person@example.com"]


@pytest.mark.parametrize(
    "label", ["Email Address", "Email", "Work Email", "Personal Email"]
)
def test_email_labels_are_not_mistaken_for_postal_addresses(label):
    from privacy_shield.models import ALL_CATEGORIES

    hits = detect_text(
        label + ": person@example.com.",
        DetectionConfig(enabled_categories=set(ALL_CATEGORIES)),
    )
    assert [(h.category, h.value) for h in hits] == [("email", "person@example.com")]


def test_postal_address_label_still_uses_address_rule():
    from privacy_shield.models import ALL_CATEGORIES

    hits = detect_text(
        "Home Address: 12 Sample Lane, Singapore 123456",
        DetectionConfig(enabled_categories=set(ALL_CATEGORIES)),
    )
    assert [(h.category, h.value) for h in hits] == [
        ("address", "12 Sample Lane, Singapore 123456")
    ]


def test_faker_records_layouts_and_ground_truth_match_real_files(tmp_path):
    paths, answer = generate(tmp_path / "inputs", 3, 6821, rows=4, word_records=3)
    originals = {p.name: read_texts(p) for p in paths}
    truth = load_truth(answer.parent, originals)
    assert len(paths) == 6 and len(truth) > 100
    structured_names = [key[-1] for key in truth if key[2] == "name" and key[3] == 0]
    assert all("Demo Person" not in name for name in structured_names)
    assert len(set(structured_names)) > 10
    notes = [
        key for key in truth if key[2] == "name" and key[3] > 0 and " / R" not in key[1]
    ]
    assert notes  # Names in ordinary sentences are included, not only fields.
    word_names = [key for key in truth if key[0].endswith(".docx") and key[2] == "name"]
    assert len(word_names) >= 9
    headers = []
    for p in paths:
        if p.suffix == ".xlsx":
            book = load_workbook(p)
            headers.append(
                next(
                    row[0].row
                    for row in book.active
                    if any(
                        c.value in {"Name", "Employee Name", "Full Name"} for c in row
                    )
                )
            )
            book.close()
    assert len(set(headers)) == 3


def test_masking_rate_reads_actual_output_and_ground_truth(tmp_path):
    source = tmp_path / "input.docx"
    doc = Document()
    doc.add_paragraph("Email: person@example.com")
    doc.save(source)
    batch = PrivacyShieldService().scan_files(
        [source], DetectionConfig(enabled_categories={"email"})
    )
    candidate = batch.candidates[0]
    originals = {source.name: read_texts(source)}
    answers = {candidate_key(candidate): "[EMAIL]"}
    output = tmp_path / "output.docx"
    output.write_bytes(source.read_bytes())
    export = SimpleNamespace(
        files=[
            SimpleNamespace(
                file_id=candidate.file_id, output_path=output, verified_count=999
            )
        ]
    )
    assert check_masks(batch, export, originals, answers) == 0
    doc = Document()
    doc.add_paragraph("Email: [EMAIL]")
    doc.save(output)
    assert check_masks(batch, export, originals, answers) == 1
    answers[candidate_key(candidate)] = "[DIFFERENT_EXPECTED_LABEL]"
    assert check_masks(batch, export, originals, answers) == 0


def test_two_approved_values_can_have_one_successful_mask(tmp_path):
    source = tmp_path / "input.docx"
    doc = Document()
    doc.add_paragraph("Contact a@example.com and b@example.com.")
    doc.save(source)
    batch = PrivacyShieldService().scan_files(
        [source], DetectionConfig(enabled_categories={"email"})
    )
    assert len(batch.candidates) == 2
    output = tmp_path / "output.docx"
    doc = Document()
    doc.add_paragraph("Contact [EMAIL] and b@example.com.")
    doc.save(output)
    export = SimpleNamespace(
        files=[SimpleNamespace(file_id=batch.files[0].file_id, output_path=output)]
    )
    originals = {source.name: read_texts(source)}
    answers = {candidate_key(c): "[EMAIL]" for c in batch.candidates}
    assert check_masks(batch, export, originals, answers) == 1


def test_simple_comparison_has_the_requested_metrics_and_preserves_sources(tmp_path):
    inputs = tmp_path / "inputs"
    generate(inputs, 1, 6821, rows=2, word_records=2)
    report = compare(inputs, tmp_path / "results")
    for mode in ("without_nlp", "with_nlp"):
        result = report[mode]
        assert (
            result["correctly_identified"] + result["missed"]
            == report["actual_sensitive_items"]
        )
        assert result["precision"] is not None and result["recall"] is not None
        assert result["masking_success_rate"] == 1
        assert result["processing_seconds"] >= 0
        assert not result["scan_failed"] and not result["export_failed"]
    assert report["sources_unchanged"] and report["with_nlp"]["nlp_status"] == "active"
    assert all(
        (tmp_path / "results" / name).is_file()
        for name in ["comparison.csv", "comparison.md", "metrics.json"]
    )
    assert "f1" not in str(report).lower()


def test_incorrect_answer_offsets_are_rejected_before_comparison(tmp_path):
    inputs = tmp_path / "inputs"
    paths, answer = generate(inputs, 1, 6821, rows=1, word_records=1)
    with answer.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames
        rows = list(reader)
    rows[0]["start"] = "999999"
    with answer.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    with pytest.raises(ValueError, match="Ground truth does not match"):
        load_truth(inputs, {p.name: read_texts(p) for p in paths})
