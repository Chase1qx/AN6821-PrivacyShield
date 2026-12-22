"""NLP contracts and integration with the bundled offline Hugging Face model."""

import pytest
from docx import Document
from openpyxl import Workbook, load_workbook

from privacy_shield import nlp_detection as nlp
from privacy_shield import service as service_module
from privacy_shield.detection import detect_text
from privacy_shield.models import DetectionConfig
from privacy_shield.service import PrivacyShieldService


def word(path, text):
    doc = Document()
    doc.add_paragraph(text)
    doc.save(path)
    return path


def span(start, end, value, category, confidence, label="FIRSTNAME+LASTNAME"):
    return nlp.EntitySpan(start, end, value, label, category, confidence)


def test_disabled_nlp_never_loads_model(monkeypatch):
    def forbidden():
        raise AssertionError("The rule-only path must not load NLP.")

    monkeypatch.setattr(nlp, "_load_pipeline", forbidden)
    assert not detect_text(
        "Sarah Johnson approved the request.",
        DetectionConfig(enabled_categories={"name"}),
    )


def test_entity_offsets_filtering_and_confidence_metadata(monkeypatch):
    text = "  Sarah Johnson met Acme Robotics."
    entities = [
        span(2, 15, "Sarah Johnson", "name", 0.93),
        span(20, 33, "Acme Robotics", "org", 0.72, "COMPANYNAME"),
    ]
    monkeypatch.setattr(nlp, "find_entities", lambda _: entities)
    hits = detect_text(
        text,
        DetectionConfig(enabled_categories={"name"}, use_nlp=True),
    )
    assert len(hits) == 1
    hit = hits[0]
    assert (hit.start, hit.end, hit.value, hit.rule_id) == (
        2,
        15,
        "Sarah Johnson",
        "nlp-name",
    )
    assert hit.is_nlp and hit.confidence == pytest.approx(0.93)
    assert hit.tier == "high" and text[hit.start : hit.end] == hit.value
    assert hit.evidence and "FIRSTNAME+LASTNAME" in hit.evidence[0]


def test_low_model_score_is_still_a_reviewable_suggestion(monkeypatch):
    text = "Springfield office"
    monkeypatch.setattr(
        nlp,
        "find_entities",
        lambda _: [span(0, 11, "Springfield", "address", 0.42, "CITY")],
    )
    hit = detect_text(
        text,
        DetectionConfig(enabled_categories={"address"}, use_nlp=True),
    )[0]
    assert hit.is_nlp
    assert hit.confidence == pytest.approx(0.42)
    assert hit.tier == "low"


def test_dictionary_and_field_rules_take_priority_over_nlp(monkeypatch):
    text = "Ask Sarah Johnson tomorrow."
    monkeypatch.setattr(
        nlp,
        "find_entities",
        lambda value: [
            span(
                value.index("Sarah Johnson"),
                value.index("Sarah Johnson") + 13,
                "Sarah Johnson",
                "name",
                0.81,
            )
        ],
    )
    config = DetectionConfig(
        enabled_categories={"name"},
        reference_names=("Sarah Johnson",),
        use_nlp=True,
    )
    reference = detect_text(text, config)
    assert len(reference) == 1 and reference[0].rule_id == "reference-name"
    assert not reference[0].is_nlp and reference[0].confidence == pytest.approx(0.81)
    assert {"reference-name", "nlp-name:FIRSTNAME+LASTNAME:0.810"}.issubset(
        set(reference[0].evidence)
    )
    field = detect_text("Sarah Johnson", config, context_category="name")
    assert len(field) == 1 and field[0].rule_id == "field-context"


def test_missing_dependency_falls_back_explicitly(tmp_path, monkeypatch):
    def missing_text(_):
        raise nlp.NlpUnavailable(
            "Required NLP dependencies are not installed. Install requirements.txt."
        )

    def missing():
        raise nlp.NlpUnavailable(
            "Required NLP dependencies are not installed. Install requirements.txt."
        )

    monkeypatch.setattr(service_module, "ensure_available", missing)
    monkeypatch.setattr(nlp, "find_entities", missing_text)
    source = word(tmp_path / "input.docx", "Email: sample@example.com")
    batch = PrivacyShieldService().scan_files(
        [source], DetectionConfig(enabled_categories={"name", "email"}, use_nlp=True)
    )
    assert batch.nlp_status == "unavailable"
    assert [(c.category, c.approved) for c in batch.candidates] == [("email", True)]
    assert any("rules only" in warning for warning in batch.files[0].warnings)


def test_runtime_failure_rescans_file_with_rules(tmp_path, monkeypatch):
    monkeypatch.setattr(service_module, "ensure_available", lambda: "test model")

    def broken(text):
        raise nlp.NlpUnavailable("A controlled runtime failure.")

    monkeypatch.setattr(nlp, "find_entities", broken)
    source = word(tmp_path / "input.docx", "Contact sample@example.com today.")
    batch = PrivacyShieldService().scan_files(
        [source], DetectionConfig(enabled_categories={"name", "email"}, use_nlp=True)
    )
    assert batch.nlp_status == "partial_fallback"
    assert batch.files[0].status == "scanned"
    assert [c.original_value for c in batch.candidates] == ["sample@example.com"]
    assert any("NLP failed" in warning for warning in batch.files[0].warnings)


def test_disabling_nlp_categories_does_not_load_model(tmp_path, monkeypatch):
    def forbidden():
        raise AssertionError("Name, address and organization are disabled.")

    monkeypatch.setattr(service_module, "ensure_available", forbidden)
    source = word(tmp_path / "input.docx", "Email: sample@example.com")
    batch = PrivacyShieldService().scan_files(
        [source], DetectionConfig(enabled_categories={"email"}, use_nlp=True)
    )
    assert batch.nlp_status == "not_applicable"
    assert len(batch.candidates) == 1


def test_long_blocks_and_numeric_cells_do_not_call_pipeline(monkeypatch):
    def forbidden():
        raise AssertionError("Pipeline should not run for these inputs.")

    monkeypatch.setattr(nlp, "_load_pipeline", forbidden)
    assert nlp.find_entities("12345") == []
    assert nlp.find_entities("x" * (nlp.MAX_TEXT_LENGTH + 1)) == []


def test_broken_runtime_import_has_a_controlled_diagnostic(monkeypatch):
    import builtins

    original_import = builtins.__import__

    def broken_import(name, *args, **kwargs):
        if name in {"torch", "transformers"}:
            raise OSError("private diagnostic fragment")
        return original_import(name, *args, **kwargs)

    nlp._load_pipeline.cache_clear()
    monkeypatch.setattr(builtins, "__import__", broken_import)
    with pytest.raises(nlp.NlpUnavailable, match="runtime could not start") as error:
        nlp.ensure_available()
    assert "private diagnostic fragment" not in str(error.value)


def test_missing_bundled_model_has_a_controlled_diagnostic(tmp_path, monkeypatch):
    nlp._load_pipeline.cache_clear()
    monkeypatch.setattr(nlp, "MODEL_PATH", tmp_path / "missing_model")
    with pytest.raises(nlp.NlpUnavailable, match="Bundled Hugging Face model is missing"):
        nlp.ensure_available()


def test_pending_nlp_candidates_are_not_reported_as_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(service_module, "ensure_available", lambda: "test model")
    monkeypatch.setattr(
        nlp,
        "find_entities",
        lambda _: [span(0, 13, "Sarah Johnson", "name", 0.72)],
    )
    source = word(tmp_path / "input.docx", "Sarah Johnson approved the request.")
    service = PrivacyShieldService()
    batch = service.scan_files(
        [source], DetectionConfig(enabled_categories={"name"}, use_nlp=True)
    )
    assert len(batch.candidates) == 1
    candidate = batch.candidates[0]
    assert (
        not candidate.approved
        and candidate.status == "needs_review"
        and candidate.tier == "medium"
        and candidate.nlp_only
    )
    result = service.export_batch(batch, tmp_path / "out")
    assert result.files[0].output_path is None
    book = load_workbook(result.audit_path)
    metrics = dict(book["Summary"].values)
    assert (
        metrics["Candidates pending review"] == 1
        and metrics["Candidates rejected"] == 0
        and metrics["Confidence tier medium"] == 1
    )
    assert list(book["Candidates"].values)[1][-2:] == ("pending_review", "needs_review")
    book.close()


def test_real_bundled_model_recognizes_three_categories_and_long_text():
    assert (
        nlp.ensure_available()
        == "deberta-v3-base_finetuned_ai4privacy_v2 (ai4privacy-v2, local)"
    )
    assert nlp._load_pipeline() is nlp._load_pipeline()
    text = (
        "Alice Tan from Acme Robotics lives at "
        "123 Main Street, Springfield, IL 62704."
    )
    entities = nlp.find_entities(text)
    by_category = {entity.category: entity for entity in entities}
    assert {"name", "org", "address"}.issubset(by_category)
    assert by_category["name"].value == "Alice Tan"
    assert by_category["org"].value == "Acme Robotics"
    assert "123 Main Street" in by_category["address"].value
    assert all(0 < entity.confidence <= 1 for entity in entities)
    assert all(
        text[entity.start : entity.end] == entity.value for entity in entities
    )

    long_text = (
        "This is neutral project progress text about schedules and budgets. " * 75
        + " Contact Alice Tan at Acme Robotics in Springfield."
    )
    long_entities = nlp.find_entities(long_text)
    assert any(
        entity.category == "name" and entity.value == "Alice Tan"
        for entity in long_entities
    )
    assert all(
        long_text[entity.start : entity.end] == entity.value
        for entity in long_entities
    )


@pytest.mark.parametrize("kind", ["word", "excel"])
def test_real_nlp_names_require_approval_then_export(tmp_path, kind):
    text = "Please ask Sarah Johnson to sign the contract."
    if kind == "word":
        source = tmp_path / "input.docx"
        doc = Document()
        paragraph = doc.add_paragraph("Please ask ")
        paragraph.add_run("Sarah ").bold = True
        paragraph.add_run("Johnson to sign the contract.")
        doc.save(source)
    else:
        source = tmp_path / "input.xlsx"
        book = Workbook()
        book.active["A1"] = "Notes"
        book.active["A2"] = text
        book.save(source)
        book.close()
    service = PrivacyShieldService()
    batch = service.scan_files(
        [source], DetectionConfig(enabled_categories={"name"}, use_nlp=True)
    )
    assert batch.nlp_status == "active"
    assert [c.original_value for c in batch.candidates] == ["Sarah Johnson"]
    assert not batch.candidates[0].approved
    batch.candidates[0].approved = True
    result = service.export_batch(batch, tmp_path / "out")
    assert result.verified_count == 1
    output = result.files[0].output_path
    if kind == "word":
        actual = Document(output).paragraphs[0].text
    else:
        book = load_workbook(output)
        actual = book.active["A2"].value
        book.close()
    assert actual == "Please ask [NAME] to sign the contract."
