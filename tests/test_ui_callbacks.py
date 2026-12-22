"""Exercise GUI handlers with a stub Page; not native-window acceptance tests."""

import asyncio
from types import SimpleNamespace

import pytest
import flet as ft
from openpyxl import Workbook, load_workbook

from app import main


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "PRIVACYSHIELD_SETTINGS_PATH", str(tmp_path / "test-settings.json")
    )


def test_platform_queries_work_after_importing_application():
    import platform
    import sys

    assert platform.system()
    if sys.platform == "win32":
        assert platform.win32_ver()[0]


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


def controls(root):
    yield root
    for name in (
        "controls",
        "content",
        "actions",
        "leading",
        "trailing",
        "title",
        "subtitle",
    ):
        value = getattr(root, name, None)
        if isinstance(value, list):
            for child in value:
                yield from controls(child)
        elif value is not None and not isinstance(value, (str, int, float, bool)):
            yield from controls(value)


def button(page, text):
    return next(
        c for c in controls(page.controls[0]) if getattr(c, "content", None) == text
    )


@pytest.mark.parametrize(
    "mode, expected", [("full", "****"), ("label", "[EMAIL]"), ("partial", "****.com")]
)
def test_scan_review_export_and_settings_handlers(
    tmp_path, monkeypatch, mode, expected
):
    source = tmp_path / "input.xlsx"
    book = Workbook()
    book.active.append(["Name", "Email"])
    book.active.append(["Alice Tan", "alice@example.com"])
    book.save(source)
    book.close()
    selected = [source]

    async def pick_files(self, **kwargs):
        return [SimpleNamespace(path=str(p)) for p in selected]

    monkeypatch.setattr(ft.FilePicker, "pick_files", pick_files)
    page = StubPage()
    main(page)
    output = next(
        c
        for c in controls(page.controls[0])
        if isinstance(c, ft.TextField) and c.label == "Output folder"
    )
    output.value = str(tmp_path / "out")
    button(page, "Choose files").on_click(None)
    button(page, "Scan files").on_click(None)
    items = list(controls(page.controls[0]))
    approvals = [
        c for c in items if isinstance(c, ft.Checkbox) and c.label == "Approve"
    ]
    assert len(approvals) == 2
    approvals[0].value = (
        False  # Reject the name; preserve it in this controlled fixture.
    )
    approvals[0].on_change(SimpleNamespace(control=approvals[0]))
    dropdowns = [c for c in items if isinstance(c, ft.Dropdown)]
    dropdowns[1].value = mode
    dropdowns[1].on_select(SimpleNamespace(control=dropdowns[1]))
    button(page, "Export final masked files").on_click(None)
    delivered = list((tmp_path / "out").glob("F001_masked_*.xlsx"))
    assert len(delivered) == 1
    book = load_workbook(delivered[0])
    assert book.active["A2"].value == "Alice Tan"
    assert book.active["B2"].value == expected
    book.close()
    assert any(
        isinstance(c, ft.Text)
        and str(c.value).startswith("Final export results: 1 files delivered, 0 failed")
        for c in controls(page.controls[0])
    )
    second = tmp_path / "second.xlsx"
    second.write_bytes(source.read_bytes())
    selected[:] = [second]
    button(page, "Choose files").on_click(None)
    assert button(page, "Export final masked files").disabled


def test_export_failure_is_visible_in_gui(tmp_path, monkeypatch):
    source = tmp_path / "input.xlsx"
    book = Workbook()
    book.active.append(["Email"])
    book.active.append(["alice@example.com"])
    book.save(source)
    book.close()

    async def pick_files(self, **kwargs):
        return [SimpleNamespace(path=str(source))]

    monkeypatch.setattr(ft.FilePicker, "pick_files", pick_files)
    page = StubPage()
    main(page)
    next(
        c
        for c in controls(page.controls[0])
        if isinstance(c, ft.TextField) and c.label == "Output folder"
    ).value = str(tmp_path / "out")
    button(page, "Choose files").on_click(None)
    button(page, "Scan files").on_click(None)
    source.write_bytes(source.read_bytes() + b"changed")
    button(page, "Export final masked files").on_click(None)
    assert any(
        isinstance(c, ft.Text)
        and str(c.value).startswith("Final export results: 0 files delivered, 1 failed")
        for c in controls(page.controls[0])
    )
    assert not list((tmp_path / "out").glob("F001_masked_*"))


def test_real_nlp_ui_requires_approval_and_invalidates_changed_settings(
    tmp_path, monkeypatch
):
    from docx import Document

    source = tmp_path / "input.docx"
    doc = Document()
    doc.add_paragraph("The agreement was reviewed by Alice Tan and Michael Lee.")
    doc.save(source)

    async def pick_files(self, **kwargs):
        return [SimpleNamespace(path=str(source))]

    monkeypatch.setattr(ft.FilePicker, "pick_files", pick_files)
    page = StubPage()
    main(page)
    all_controls = list(controls(page.controls[0]))
    next(
        c
        for c in all_controls
        if isinstance(c, ft.TextField) and c.label == "Output folder"
    ).value = str(tmp_path / "out")
    checkbox = next(
        c
        for c in all_controls
        if isinstance(c, ft.Checkbox)
        and c.label
        == "Use local NLP for English names, addresses and organizations"
    )
    assert not checkbox.value
    checkbox.value = True
    checkbox.on_change(SimpleNamespace(control=checkbox))
    button(page, "Choose files").on_click(None)
    button(page, "Scan files").on_click(None)
    approvals = [
        c
        for c in controls(page.controls[0])
        if isinstance(c, ft.Checkbox) and c.label == "Approve"
    ]
    assert len(approvals) == 2 and not any(c.value for c in approvals)
    assert button(page, "Export final masked files").disabled
    button(page, "Approve all").on_click(None)
    button(page, "Export final masked files").on_click(None)
    output = next((tmp_path / "out").glob("F001_masked_*.docx"))
    assert (
        Document(output).paragraphs[0].text
        == "The agreement was reviewed by [NAME] and [NAME]."
    )
    checkbox.value = False
    checkbox.on_change(SimpleNamespace(control=checkbox))
    assert button(page, "Export final masked files").disabled
