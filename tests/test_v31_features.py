"""Regression coverage for the PrivacyShield v3.1 usability and speed changes."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import flet as ft
from docx import Document
from openpyxl import Workbook

from app import UI_FONT, main
from privacy_shield import nlp_detection as nlp
from privacy_shield import service as service_module
from privacy_shield.models import DetectionConfig
from privacy_shield.service import PrivacyShieldService


def walk(root):
    yield root
    for name in ("controls", "content", "actions", "leading", "trailing"):
        value = getattr(root, name, None)
        if isinstance(value, list):
            for child in value:
                yield from walk(child)
        elif value is not None and not isinstance(value, (str, int, float, bool)):
            yield from walk(value)


def button(page, text):
    return next(
        control
        for control in walk(page.controls[0])
        if getattr(control, "content", None) == text
    )


def test_excel_nlp_runs_only_for_long_text_columns_and_flags_progress(
    tmp_path, monkeypatch
):
    source = tmp_path / "input.xlsx"
    notes = "Please contact Alice Tan about next week's planning meeting."
    unlabelled_long_text = (
        "This loosely described task mentions Alice Tan and gives enough narrative "
        "context to justify local natural-language review."
    )
    book = Workbook()
    book.active.append(["Name", "备注", "Code", "Unlabelled narrative"])
    book.active.append(["Alice Tan", notes, "short structured value", unlabelled_long_text])
    book.save(source)
    book.close()

    calls: list[str] = []

    def entities(value):
        calls.append(value)
        start = value.find("Alice Tan")
        if start < 0:
            return []
        return [
            nlp.EntitySpan(
                start,
                start + len("Alice Tan"),
                "Alice Tan",
                "FIRSTNAME+LASTNAME",
                "name",
                0.91,
            )
        ]

    monkeypatch.setattr(service_module, "ensure_available", lambda: "test model")
    monkeypatch.setattr(nlp, "find_entities", entities)
    progress: list[float] = []
    PrivacyShieldService().scan_files(
        [source],
        DetectionConfig(enabled_categories={"name"}, use_nlp=True),
        progress=None,
    )
    assert calls == [notes, unlabelled_long_text]

    from privacy_shield.processors import scan_excel

    scan_excel(
        source,
        DetectionConfig(enabled_categories={"name"}, use_nlp=True),
        progress=progress.append,
    )
    assert progress[0] == 0.0 and progress[-1] == 1.0
    assert any(0.0 < value < 1.0 for value in progress)


def test_structured_only_workbook_does_not_load_or_call_nlp(tmp_path, monkeypatch):
    source = tmp_path / "structured.xlsx"
    book = Workbook()
    book.active.append(["Name", "Email"])
    book.active.append(["Alice Tan", "alice@example.com"])
    book.save(source)
    book.close()

    def forbidden(_text=None):
        raise AssertionError("Structured columns must not invoke NLP.")

    monkeypatch.setattr(nlp, "find_entities", forbidden)
    batch = PrivacyShieldService().scan_files(
        [source],
        DetectionConfig(enabled_categories={"name", "email"}, use_nlp=True),
    )
    assert batch.nlp_status == "not_needed"
    assert [(item.category, item.original_value) for item in batch.candidates] == [
        ("name", "Alice Tan"),
        ("email", "alice@example.com"),
    ]
    assert all(candidate.nlp_only is False for candidate in batch.candidates)
    assert any("no eligible long-text" in warning for warning in batch.files[0].warnings)


def test_word_nlp_skips_short_fields_and_structured_table_cells(
    tmp_path, monkeypatch
):
    source = tmp_path / "input.docx"
    narrative = "Alice Tan will lead the planning meeting for the operations team."
    document = Document()
    document.add_paragraph("Short label")
    document.add_paragraph(narrative)
    table = document.add_table(rows=2, cols=3)
    for cell, value in zip(table.rows[0].cells, ["Name", "Notes", "Code"]):
        cell.text = value
    for cell, value in zip(
        table.rows[1].cells,
        ["Alice Tan", "Please contact Alice Tan before the review meeting.", "A-101"],
    ):
        cell.text = value
    document.save(source)

    calls: list[str] = []

    def entities(value):
        calls.append(value)
        return []

    monkeypatch.setattr(service_module, "ensure_available", lambda: "test model")
    monkeypatch.setattr(nlp, "find_entities", entities)
    PrivacyShieldService().scan_files(
        [source],
        DetectionConfig(enabled_categories={"name"}, use_nlp=True),
    )
    assert calls == [
        narrative,
        "Please contact Alice Tan before the review meeting.",
    ]


def test_batch_progress_reports_file_and_overall_positions(tmp_path):
    excel = tmp_path / "a.xlsx"
    book = Workbook()
    book.active.append(["Email"])
    book.active.append(["alice@example.com"])
    book.save(excel)
    book.close()
    word = tmp_path / "b.docx"
    document = Document()
    document.add_paragraph("Email: bob@example.com")
    document.save(word)

    events: list[dict] = []
    PrivacyShieldService().scan_files(
        [word, excel],
        DetectionConfig(enabled_categories={"email"}),
        progress=events.append,
    )
    assert {event["file_count"] for event in events} == {2}
    assert {event["file_index"] for event in events} == {1, 2}
    assert all(0.0 <= event["file_progress"] <= 1.0 for event in events)
    assert all(0.0 <= event["overall_progress"] <= 1.0 for event in events)
    assert events[0]["file_progress"] == 0.0
    assert events[-1]["stage"] == "complete"
    assert events[-1]["overall_progress"] == 1.0
    for index in (1, 2):
        values = [
            event["overall_progress"]
            for event in events
            if event["file_index"] == index
        ]
        assert values == sorted(values)


class StubPage:
    def __init__(self):
        self.window = SimpleNamespace()
        self.services, self.overlay, self.controls = [], [], []

    def add(self, control):
        self.controls.append(control)

    def update(self):
        pass

    def run_task(self, function, *args):
        return asyncio.run(function(*args))


class RecordingPage(StubPage):
    def __init__(self):
        super().__init__()
        self.scan_progress_snapshots: list[tuple[float, float, list[str]]] = []

    def update(self):
        items = list(walk(self.controls[0])) if self.controls else []
        bars = [
            float(control.value)
            for control in items
            if isinstance(control, ft.ProgressBar)
            and isinstance(control.value, (int, float))
        ]
        texts = [
            str(control.value)
            for control in items
            if isinstance(control, ft.Text)
            and any(token in str(control.value) for token in ("Overall progress", "Current file"))
        ]
        if 0.0 < max(bars, default=0.0) < 1.0 and texts:
            self.scan_progress_snapshots.append((bars[0], bars[1], texts))


def test_ui_progress_polling_updates_both_file_and_overall_bars(
    tmp_path, monkeypatch
):
    source = tmp_path / "input.xlsx"
    book = Workbook()
    book.active.append(["Email"])
    book.active.append(["alice@example.com"])
    book.save(source)
    book.close()

    original_scan = PrivacyShieldService.scan_files

    def slow_scan(self, paths, config, progress=None):
        if progress is not None:
            progress(
                {
                    "file_index": 1,
                    "file_count": 4,
                    "file_name": source.name,
                    "file_progress": 0.50,
                    "overall_progress": 0.125,
                    "stage": "scanning",
                }
            )
        time.sleep(0.12)
        return original_scan(self, paths, config, progress=progress)

    async def pick_files(self, **kwargs):
        return [SimpleNamespace(path=str(source))]

    monkeypatch.setenv(
        "PRIVACYSHIELD_SETTINGS_PATH", str(tmp_path / "settings.json")
    )
    monkeypatch.setattr(PrivacyShieldService, "scan_files", slow_scan)
    monkeypatch.setattr(ft.FilePicker, "pick_files", pick_files)
    page = RecordingPage()
    main(page)
    next(
        control
        for control in walk(page.controls[0])
        if isinstance(control, ft.TextField) and control.label == "Output folder"
    ).value = str(tmp_path / "out")
    button(page, "Choose files").on_click(None)
    button(page, "Scan files").on_click(None)
    assert page.scan_progress_snapshots
    assert any(
        0.125 <= overall < 0.5 and 0.5 <= file_progress < 1.0
        for overall, file_progress, _ in page.scan_progress_snapshots
    )
    assert any(
        any("13%" in text for text in texts) and any("50%" in text for text in texts)
        for _, _, texts in page.scan_progress_snapshots
    )


def test_ui_renders_candidates_back_button_and_dengxian_regular_font(
    tmp_path, monkeypatch
):
    source = tmp_path / "input.xlsx"
    book = Workbook()
    book.active.append(["Name", "Email"])
    book.active.append(["Alice Tan", "alice@example.com"])
    book.save(source)
    book.close()

    async def pick_files(self, **kwargs):
        return [SimpleNamespace(path=str(source))]

    monkeypatch.setenv(
        "PRIVACYSHIELD_SETTINGS_PATH", str(tmp_path / "settings.json")
    )
    monkeypatch.setattr(ft.FilePicker, "pick_files", pick_files)
    page = StubPage()
    main(page)
    next(
        control
        for control in walk(page.controls[0])
        if isinstance(control, ft.TextField) and control.label == "Output folder"
    ).value = str(tmp_path / "out")
    button(page, "Choose files").on_click(None)
    button(page, "Scan files").on_click(None)

    items = list(walk(page.controls[0]))
    visible_values = [
        str(control.value)
        for control in items
        if isinstance(control, ft.Text)
    ]
    assert "Alice Tan" in visible_values
    assert "alice@example.com" in visible_values
    candidate_lists = [
        control
        for control in items
        if isinstance(control, ft.ListView)
        and any(
            getattr(child, "value", None) == "Alice Tan" for child in walk(control)
        )
    ]
    assert len(candidate_lists) == 1
    assert candidate_lists[0].height is not None and candidate_lists[0].height >= 140
    assert candidate_lists[0].build_controls_on_demand is False
    # Flutter's Wrap (Row(wrap=True)) lays out children with unbounded width and
    # cannot contain a flexible/expanded child. That mismatch renders as a grey
    # ErrorWidget covering the review area even though the Python tree is valid.
    for control in items:
        if isinstance(control, ft.Row) and control.wrap:
            assert all(
                not getattr(child, "expand", False) for child in control.controls
            )
    assert any(
        isinstance(control, ft.Row)
        and control.vertical_alignment == ft.CrossAxisAlignment.STRETCH
        and any(child is candidate_lists[0] for child in walk(control))
        for control in items
    )
    export_final = next(
        control
        for control in items
        if isinstance(control, ft.FilledButton)
        and control.content == "Export final masked files"
    )
    for column in (control for control in items if isinstance(control, ft.Column)):
        direct = list(column.controls)
        action_index = next(
            (
                index
                for index, child in enumerate(direct)
                if any(node is export_final for node in walk(child))
            ),
            None,
        )
        list_index = next(
            (
                index
                for index, child in enumerate(direct)
                if any(node is candidate_lists[0] for node in walk(child))
            ),
            None,
        )
        if (
            action_index is not None
            and list_index is not None
            and action_index != list_index
        ):
            # Export actions sit above the scrollable review region, so a short
            # window can never clip them below the candidate list.
            assert action_index < list_index
            break
    else:
        raise AssertionError("Review actions and candidate list share no layout column.")
    for control in items:
        if isinstance(control, ft.Text):
            assert (control.font_family or UI_FONT) == "DengXian"
            assert control.weight in (None, ft.FontWeight.W_400)

    button(page, "Settings").on_click(None)
    settings_items = list(walk(page.controls[0]))
    mask_symbol = next(
        control
        for control in settings_items
        if isinstance(control, ft.TextField) and control.label == "Mask symbol"
    )
    mask_symbol.value = "#"
    back = button(page, "Back")
    assert back.icon == ft.Icons.ARROW_BACK
    back.on_click(None)
    assert button(page, "Scan files")
    button(page, "Settings").on_click(None)
    reopened_symbol = next(
        control
        for control in walk(page.controls[0])
        if isinstance(control, ft.TextField) and control.label == "Mask symbol"
    )
    assert reopened_symbol.value == "*"
