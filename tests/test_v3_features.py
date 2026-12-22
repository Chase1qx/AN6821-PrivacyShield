"""Version 3 contracts: configurable masking, bilingual settings and review copies."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from docx import Document
from docx.oxml.ns import qn
from openpyxl import Workbook, load_workbook

from privacy_shield import nlp_detection as nlp
from privacy_shield import service as service_module
from privacy_shield.models import (
    DetectionConfig,
    FullMaskSettings,
    LabelMaskSettings,
    MaskingSettings,
    PartialMaskSettings,
    default_masking_settings,
    masking_value,
    tier_for_confidence,
)
from privacy_shield.service import PrivacyShieldService
from privacy_shield.settings_store import (
    AppSettings,
    default_app_settings,
    load_settings,
    save_settings,
)


def test_full_label_and_partial_rules_are_fully_configurable():
    settings = default_masking_settings()
    settings.full = FullMaskSettings(
        symbol="#", fixed_length=6, match_original_length=False
    )
    assert settings.render("demo@example.com", "email", "full") == "######"
    settings.full.match_original_length = True
    assert settings.render("demo@example.com", "email", "full") == "#" * 16

    settings.label = LabelMaskSettings(
        open_bracket="<",
        close_bracket=">",
        contents={"email": "MAIL"},
    )
    assert settings.render("demo@example.com", "email", "label") == "<MAIL>"

    email = PartialMaskSettings(
        symbol="*",
        mask_length=3,
        match_hidden_length=True,
        keep_mode="end",
        keep_right=4,
    )
    # Thirteen hidden characters, then a four-character suffix.
    assert email.render("alice@example.com") == "*************.com"
    start = PartialMaskSettings(mask_length=3, keep_mode="start", keep_left=2)
    assert start.render("alice@example.com") == "al***"
    both = PartialMaskSettings(
        symbol="#",
        match_hidden_length=True,
        keep_mode="both",
        keep_left=2,
        keep_right=3,
    )
    assert both.render("alice@example.com") == "al" + "#" * 12 + "com"
    middle = PartialMaskSettings(
        symbol="~",
        mask_length=2,
        match_hidden_length=True,
        keep_mode="middle",
        middle_skip=2,
        middle_length=4,
    )
    assert middle.render("ABCDEFGHIJ") == "~~CDEF~~~~"
    assert masking_value("1234", "phone", "partial") == "****"


def test_confidence_tier_thresholds_have_stable_boundaries():
    assert tier_for_confidence(0.85) == "high"
    assert tier_for_confidence(0.8499) == "medium"
    assert tier_for_confidence(0.60) == "medium"
    assert tier_for_confidence(0.5999) == "low"
    assert tier_for_confidence(0.30) == "low"


def test_settings_round_trip_custom_rules_language_and_output(tmp_path):
    path = tmp_path / "config" / "settings.json"
    settings = default_app_settings()
    settings.language = "zh"
    settings.output_dir = tmp_path / "exports"
    settings.github_url = "https://example.invalid/placeholder"
    settings.masking.full.symbol = "#"
    settings.masking.full.fixed_length = 7
    settings.masking.label.open_bracket = "〈"
    settings.masking.label.close_bracket = "〉"
    settings.masking.label.contents["email"] = "电子邮箱"
    email = settings.masking.partial["email"]
    email.symbol = "~"
    email.mask_length = 3
    email.match_hidden_length = False
    email.keep_mode = "middle"
    email.middle_skip = 3
    email.middle_length = 5

    save_settings(settings, path)
    loaded = load_settings(path)
    assert loaded.language == "zh"
    assert loaded.output_dir == tmp_path / "exports"
    assert loaded.github_url == settings.github_url
    assert loaded.masking.full.symbol == "#"
    assert loaded.masking.full.fixed_length == 7
    assert loaded.masking.label.render("email") == "〈电子邮箱〉"
    assert loaded.masking.partial["email"].keep_mode == "middle"
    assert loaded.masking.partial["email"].middle_skip == 3
    assert loaded.masking.partial["email"].middle_length == 5
    assert not list(path.parent.glob(".settings-*.tmp"))

    path.write_text("{not valid json", encoding="utf-8")
    fallback = load_settings(path)
    assert fallback.language == "en"
    assert fallback.masking.full.symbol == "*"


def test_settings_path_can_be_overridden_by_environment(tmp_path, monkeypatch):
    path = tmp_path / "isolated.json"
    monkeypatch.setenv("PRIVACYSHIELD_SETTINGS_PATH", str(path))
    settings = default_app_settings()
    settings.language = "zh"
    assert save_settings(settings) == path
    assert load_settings().language == "zh"


def _excel(path: Path, headers: list[str], values: list[str]) -> Path:
    book = Workbook()
    book.active.append(headers)
    book.active.append(values)
    book.save(path)
    book.close()
    return path


def test_final_export_uses_configured_label_and_bilingual_audit(tmp_path):
    source = _excel(tmp_path / "input.xlsx", ["Email"], ["alice@example.com"])
    service = PrivacyShieldService()
    batch = service.scan_files([source], DetectionConfig(enabled_categories={"email"}))
    custom = default_masking_settings()
    custom.label.open_bracket = "<"
    custom.label.close_bracket = ">"
    custom.label.contents["email"] = "MAIL"

    english_dir = tmp_path / "english"
    english = service.export_batch(batch, english_dir, masking=custom, language="en")
    output = load_workbook(english.files[0].output_path)
    assert output.active["A2"].value == "<MAIL>"
    output.close()
    audit = load_workbook(english.audit_path, data_only=True)
    assert {"Summary", "File Results", "Candidates", "Warnings"}.issubset(
        audit.sheetnames
    )
    assert dict(audit["Summary"].values)["Files scanned"] == 1
    audit.close()

    chinese_dir = tmp_path / "chinese"
    chinese = service.export_batch(
        batch,
        chinese_dir,
        masking=custom,
        language="zh",
    )
    audit = load_workbook(chinese.audit_path, data_only=True)
    assert {"汇总", "文件结果", "候选项", "警告"}.issubset(audit.sheetnames)
    assert audit["汇总"]["A1"].value == "指标"
    assert audit["候选项"]["E2"].value == "邮箱"
    assert audit["候选项"]["J2"].value == "<MAIL>"
    values = [
        str(cell.value)
        for sheet in audit
        for row in sheet
        for cell in row
        if cell.value is not None
    ]
    audit.close()
    assert not any("alice@example.com" in value for value in values)


def test_review_copies_highlight_approved_word_spans_without_changing_text(
    tmp_path, monkeypatch
):
    source = tmp_path / "input.docx"
    text = "Alice Tan met Bob Stone at 12 Main Street."
    document = Document()
    document.add_paragraph(text)
    document.save(source)
    spans = lambda value: [
        nlp.EntitySpan(
            value.index("Alice Tan"),
            value.index("Alice Tan") + len("Alice Tan"),
            "Alice Tan",
            "FIRSTNAME+LASTNAME",
            "name",
            0.95,
        ),
        nlp.EntitySpan(
            value.index("Bob Stone"),
            value.index("Bob Stone") + len("Bob Stone"),
            "Bob Stone",
            "FIRSTNAME+LASTNAME",
            "name",
            0.72,
        ),
        nlp.EntitySpan(
            value.index("12 Main Street"),
            value.index("12 Main Street") + len("12 Main Street"),
            "12 Main Street",
            "BUILDINGNUMBER+STREET",
            "address",
            0.45,
        ),
    ]
    monkeypatch.setattr(service_module, "ensure_available", lambda: "test model")
    monkeypatch.setattr(nlp, "find_entities", spans)
    service = PrivacyShieldService()
    batch = service.scan_files(
        [source],
        DetectionConfig(
            enabled_categories={"name", "address"}, use_nlp=True
        ),
    )
    assert [candidate.tier for candidate in batch.candidates] == [
        "high",
        "medium",
        "low",
    ]
    assert not any(candidate.approved for candidate in batch.candidates)
    for candidate in batch.candidates:
        candidate.approved = True

    result = service.export_review_batch(batch, tmp_path / "out")
    assert result.kind == "review"
    assert result.output_dir.name == "review_copies"
    output = result.files[0].output_path
    assert output and "REVIEW_UNSAFE" in output.name
    reviewed = Document(output)
    paragraph = reviewed.paragraphs[0]
    assert paragraph.text == text

    colors: list[str] = []
    for run in paragraph.runs:
        shading = run._r.rPr.find(qn("w:shd")) if run._r.rPr is not None else None
        fill = (shading.get(qn("w:fill")) if shading is not None else "") or ""
        colors.extend([fill.upper()] * len(run.text))
    assert colors[0:9] == ["FFF1D6"] * 9
    assert colors[14:23] == ["FFD49A"] * 9
    assert colors[27:41] == ["F4A261"] * 14
    assert colors[9:14] == ["", "", "", "", ""]


def test_excel_review_copy_uses_three_warm_colors_and_keeps_values(
    tmp_path, monkeypatch
):
    source = tmp_path / "input.xlsx"
    values = [
        "Please contact Alice Tan about tomorrow's arrangement.",
        "Please contact Bob Stone about tomorrow's arrangement.",
        "Deliver the parcel to 12 Main Street before noon tomorrow.",
    ]
    book = Workbook()
    book.active.cell(row=1, column=1, value="Notes")
    for row, value in enumerate(values, 1):
        book.active.cell(row=row + 1, column=1, value=value)
    book.save(source)
    book.close()

    def entities(value):
        matches = {
            "Alice Tan": ("name", "FIRSTNAME", 0.95),
            "Bob Stone": ("name", "FIRSTNAME", 0.72),
            "12 Main Street": ("address", "STREET", 0.45),
        }
        for needle, (category, label, confidence) in matches.items():
            start = value.find(needle)
            if start >= 0:
                return [
                    nlp.EntitySpan(
                        start,
                        start + len(needle),
                        needle,
                        label,
                        category,
                        confidence,
                    )
                ]
        return []

    monkeypatch.setattr(service_module, "ensure_available", lambda: "test model")
    monkeypatch.setattr(nlp, "find_entities", entities)
    service = PrivacyShieldService()
    batch = service.scan_files(
        [source],
        DetectionConfig(enabled_categories={"name", "address"}, use_nlp=True),
    )
    assert [candidate.tier for candidate in batch.candidates] == [
        "high",
        "medium",
        "low",
    ]
    for candidate in batch.candidates:
        candidate.approved = True
    result = service.export_review_batch(batch, tmp_path / "out")
    output = load_workbook(result.files[0].output_path)
    expected = ["FFF1D6", "FFD49A", "F4A261"]
    for row, (original, color) in enumerate(zip(values, expected), 1):
        cell = output.active.cell(row=row + 1, column=1)
        assert cell.value == original
        assert cell.fill.fill_type == "solid"
        assert (cell.fill.fgColor.rgb or "")[-6:].upper() == color
    output.close()
    assert result.audit_path is None


class StubPage:
    def __init__(self):
        self.window = SimpleNamespace()
        self.services, self.overlay, self.controls = [], [], []

    def add(self, control):
        self.controls.append(control)

    def update(self):
        pass

    def run_task(self, function, *args):
        import asyncio

        return asyncio.run(function(*args))


def walk(root):
    yield root
    for name in ("controls", "content", "actions"):
        value = getattr(root, name, None)
        if isinstance(value, list):
            for child in value:
                yield from walk(child)
        elif value is not None and not isinstance(value, (str, int, float, bool)):
            yield from walk(value)


def ui_button(page, text):
    return next(
        control
        for control in walk(page.controls[0])
        if getattr(control, "content", None) == text
    )


def test_settings_page_save_cancel_reset_and_language_sync(tmp_path, monkeypatch):
    import flet as ft
    from app import main

    settings_path = tmp_path / "settings.json"
    monkeypatch.setenv("PRIVACYSHIELD_SETTINGS_PATH", str(settings_path))
    page = StubPage()
    main(page)
    assert page.controls[0].content is not None

    ui_button(page, "Settings").on_click(None)
    items = list(walk(page.controls[0]))
    fields = {c.label: c for c in items if isinstance(c, ft.TextField)}
    mask_symbol = next(
        c for c in items if isinstance(c, ft.TextField) and c.label == "Mask symbol"
    )
    mask_symbol.value = "#"
    fields["Fixed length"].value = "6"
    fields["Opening bracket"].value = "<"
    fields["Closing bracket"].value = ">"
    fields["Email label content"].value = "MAIL"
    fields["Default output directory"].value = str(tmp_path / "exports")
    language = next(
        c
        for c in items
        if isinstance(c, ft.Dropdown)
        and c.label == "Interface and audit language"
    )
    language.value = "zh"
    language.on_select(SimpleNamespace(control=language))

    partial_category = next(
        c
        for c in items
        if isinstance(c, ft.Dropdown) and c.label == "Category to edit"
    )
    partial_category.value = "email"
    partial_category.on_select(SimpleNamespace(control=partial_category))
    items = list(walk(page.controls[0]))
    keep_mode = next(
        c
        for c in items
        if isinstance(c, ft.Dropdown) and c.label == "Reveal position"
    )
    keep_mode.value = "middle"
    keep_mode.on_select(SimpleNamespace(control=keep_mode))
    items = list(walk(page.controls[0]))
    by_label = {c.label: c for c in items if isinstance(c, ft.TextField)}
    by_label["Characters hidden before shown slice"].value = "3"
    by_label["Characters shown in middle"].value = "5"
    by_label["Characters hidden before shown slice"].on_change(None)

    ui_button(page, "Save settings").on_click(None)
    saved = load_settings(settings_path)
    assert saved.language == "zh"
    assert saved.output_dir == tmp_path / "exports"
    assert saved.masking.full.symbol == "#"
    assert saved.masking.full.fixed_length == 6
    assert saved.masking.label.render("email") == "<MAIL>"
    assert saved.masking.partial["email"].keep_mode == "middle"
    assert saved.masking.partial["email"].middle_skip == 3
    assert saved.masking.partial["email"].middle_length == 5
    assert any(
        isinstance(control, ft.FilledButton)
        and control.content == "导出最终脱敏版本"
        for control in walk(page.controls[0])
    )

    # The top quick switch writes the same setting used by the Settings page.
    ui_button(page, "EN").on_click(None)
    assert load_settings(settings_path).language == "en"
    ui_button(page, "Settings").on_click(None)
    items = list(walk(page.controls[0]))
    language = next(
        c
        for c in items
        if isinstance(c, ft.Dropdown)
        and c.label == "Interface and audit language"
    )
    assert language.value == "en"

    # Cancel discards edits; Reset loads defaults into the draft, still unsaved.
    fields = {c.label: c for c in items if isinstance(c, ft.TextField)}
    fields["Mask symbol"].value = "@"
    ui_button(page, "Cancel").on_click(None)
    assert load_settings(settings_path).masking.full.symbol == "#"
    ui_button(page, "Settings").on_click(None)
    ui_button(page, "Reset defaults").on_click(None)
    items = list(walk(page.controls[0]))
    fields = {c.label: c for c in items if isinstance(c, ft.TextField)}
    mask_symbol = next(
        c for c in items if isinstance(c, ft.TextField) and c.label == "Mask symbol"
    )
    assert mask_symbol.value == "*"
    assert fields["Fixed length"].value == "4"
    assert load_settings(settings_path).masking.full.symbol == "#"
    ui_button(page, "Save settings").on_click(None)
    final = load_settings(settings_path)
    assert final.masking.full.symbol == "*"
    assert final.masking.full.fixed_length == 4
    assert final.language == "en"
