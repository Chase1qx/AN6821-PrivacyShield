"""PrivacyShield v3 Flet desktop application."""

from __future__ import annotations

import asyncio
import copy
import os
import subprocess
import sys
import threading
from pathlib import Path

import flet as ft

from privacy_shield.localization import localize_warning, normalize_language, tr
from privacy_shield.models import (
    ALL_CATEGORIES,
    CATEGORY_NAMES_BY_LANGUAGE,
    DEFAULT_PERSONAL_ID_PATTERN,
    MASK_MODES,
    PARTIAL_KEEP_MODES,
    BatchExportResult,
    BatchScan,
    DetectionConfig,
    MaskingSettings,
    validate_masking_settings,
)
from privacy_shield.nlp_detection import availability_message
from privacy_shield.service import PrivacyShieldService
from privacy_shield.settings_store import (
    AppSettings,
    default_app_settings,
    load_settings,
    save_settings,
)


APP_BG = "#F7F5EF"
PANEL_BG = "#FCFBF7"
INK = "#111111"
MUTED = "#5E5E5A"
ACCENT = "#E7462D"
BORDER = "#CBC7BE"
SOFT_BORDER = "#E4E0D6"
# Windows registers the 等线 family under its canonical name, DengXian.
UI_FONT = "DengXian"
REVIEW_TIER_COLORS = {
    "high": "#FFF1D6",
    "medium": "#FFD49A",
    "low": "#F4A261",
}
PARTIAL_SAMPLES = {
    "name": "Alice Tan",
    "email": "alice.tan@example.com",
    "phone": "+65 9123 4567",
    "salary": "SGD 5,800",
    "personal_id": "TEST-ID-1024",
    "dob": "1990-05-18",
    "address": "21 Orchard Road, Singapore 238888",
    "org": "Acme Robotics Pte Ltd",
}


def _plain_style(**extra):
    values = {
        "font_family": UI_FONT,
        "weight": ft.FontWeight.W_400,
    }
    values.update(extra)
    return ft.TextStyle(**values)


def _button_style(*, bgcolor=None, color=INK, side=None):
    return ft.ButtonStyle(
        bgcolor=bgcolor,
        color=color,
        side=side,
        text_style=_plain_style(),
    )


def _text(value, **kwargs):
    kwargs.setdefault("font_family", UI_FONT)
    kwargs.setdefault("weight", ft.FontWeight.W_400)
    kwargs.setdefault("color", INK)
    return ft.Text(value=value, **kwargs)


def _field(*, value="", label="", **kwargs):
    defaults = {
        "value": value,
        "label": label,
        "text_size": 13,
        "dense": True,
        "filled": True,
        "fill_color": ft.Colors.WHITE,
        "label_style": _plain_style(size=12, color=MUTED),
        "text_style": _plain_style(size=13, color=INK),
        "border": {
            ft.ControlState.DEFAULT: ft.OutlineInputBorder(
                side=ft.BorderSide(1, BORDER)
            ),
            ft.ControlState.FOCUSED: ft.OutlineInputBorder(
                side=ft.BorderSide(1, ACCENT)
            ),
        },
    }
    defaults.update(kwargs)
    return ft.TextField(**defaults)


def _safe_int(value, fallback=0):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return fallback


def main(page: ft.Page) -> None:
    page.title = "PrivacyShield"
    page.theme = ft.Theme(font_family=UI_FONT)
    page.bgcolor = APP_BG
    page.padding = 0
    page.window.width = 1320
    page.window.height = 900
    page.window.min_width = 1040
    page.window.min_height = 720

    service = PrivacyShieldService()
    progress_lock = threading.Lock()
    initial_settings = load_settings()
    state: dict[str, object] = {
        "settings": initial_settings,
        "output_value": str(initial_settings.output_dir),
        "paths": [],
        "scanned_paths": [],
        "batch": None,
        "export_result": None,
        "busy": False,
        "status": ("status_initial", {}),
        "view": "main",
        "settings_draft": None,
        "partial_category": "name",
        "enabled_categories": set(ALL_CATEGORIES),
        "reference_names": "",
        "id_pattern": DEFAULT_PERSONAL_ID_PATTERN,
        "use_nlp": False,
        "scan_progress": {},
        "ui": {},
    }

    def settings() -> AppSettings:
        value = state["settings"]
        assert isinstance(value, AppSettings)
        return value

    def language() -> str:
        return normalize_language(settings().language)

    def t(key: str, **values: object) -> str:
        return tr(language(), key, **values)

    def set_status(key: str, **values: object) -> None:
        state["status"] = (key, values)
        ui = state["ui"]
        if isinstance(ui, dict) and "status_text" in ui:
            ui["status_text"].value = t(key, **values)

    def status_value() -> str:
        key, values = state["status"]
        return t(str(key), **values)

    def capture_scan_progress(snapshot: dict) -> None:
        payload = dict(snapshot)
        with progress_lock:
            state["scan_progress"] = payload

    def scan_progress_snapshot() -> dict:
        with progress_lock:
            value = state.get("scan_progress")
            return dict(value) if isinstance(value, dict) else {}

    def scan_progress_view(snapshot: dict) -> dict[str, object]:
        file_count = max(0, _safe_int(snapshot.get("file_count"), 0))
        file_index = max(0, _safe_int(snapshot.get("file_index"), 0))
        if file_count:
            file_index = min(file_count, max(1, file_index))
        file_progress = max(
            0.0, min(1.0, float(snapshot.get("file_progress") or 0.0))
        )
        overall_progress = max(
            0.0, min(1.0, float(snapshot.get("overall_progress") or 0.0))
        )
        file_name = str(snapshot.get("file_name") or "—")
        if file_count:
            overall_text = t(
                "scan_overall_progress",
                current=file_index,
                total=file_count,
                percent=int(overall_progress * 100 + 0.5),
            )
            current_text = t(
                "scan_current_progress",
                file=file_name,
                percent=int(file_progress * 100 + 0.5),
            )
        else:
            overall_text = t("scan_preparing")
            current_text = t("scan_preparing")
        return {
            "overall_value": overall_progress,
            "overall_text": overall_text,
            "file_value": file_progress,
            "file_text": current_text,
        }

    def update_scan_progress_ui(snapshot: dict) -> None:
        view = scan_progress_view(snapshot)
        ui = state["ui"]
        if not isinstance(ui, dict):
            return
        controls = (
            ("scan_overall_progress", "overall_value"),
            ("scan_overall_text", "overall_text"),
            ("scan_file_progress", "file_value"),
            ("scan_file_text", "file_text"),
        )
        for control_key, value_key in controls:
            control = ui.get(control_key)
            if control is not None:
                control.value = view[value_key]

    file_picker = ft.FilePicker()
    page.services.append(file_picker)
    snackbar = ft.SnackBar(content=_text("", color=ft.Colors.WHITE), bgcolor=INK)
    page.overlay.append(snackbar)

    def notify(message: str, *, error: bool = False) -> None:
        snackbar.content.value = message
        snackbar.bgcolor = ft.Colors.RED_700 if error else INK
        snackbar.open = True
        page.update()

    root = ft.Container(expand=True)
    page.add(root)

    def close_file_handles(result: BatchExportResult) -> None:
        _ = result

    def open_folder(path: Path) -> None:
        if sys.platform == "win32":
            os.startfile(path)
        else:
            subprocess.Popen(
                [
                    "open" if sys.platform == "darwin" else "xdg-open",
                    str(path),
                ]
            )

    def clear_review_state(status_key: str = "status_initial") -> None:
        state["batch"] = None
        state["export_result"] = None
        state["status"] = (status_key, {})

    def invalidate_scan(event=None, *, rebuild: bool = True) -> None:
        if state["busy"]:
            return
        clear_review_state("status_invalidated")
        if rebuild:
            render()
        else:
            ui = state["ui"]
            if isinstance(ui, dict) and "status_text" in ui:
                ui["status_text"].value = t("status_invalidated")

    def update_text_detection(key: str, value: str) -> None:
        state[key] = value
        if isinstance(state.get("batch"), BatchScan):
            invalidate_scan(rebuild=True)

    def update_category(category: str, value: bool) -> None:
        categories = state["enabled_categories"]
        assert isinstance(categories, set)
        if value:
            categories.add(category)
        else:
            categories.discard(category)
        invalidate_scan(rebuild=True)

    def update_nlp(value: bool) -> None:
        state["use_nlp"] = bool(value)
        invalidate_scan(rebuild=True)

    def build_config() -> DetectionConfig:
        uses_ui = state["ui"] if isinstance(state["ui"], dict) else {}
        references_text = state["reference_names"]
        if "reference_names_field" in uses_ui:
            references_text = uses_ui["reference_names_field"].value or ""
            state["reference_names"] = references_text
        id_pattern = state["id_pattern"]
        if "id_pattern_field" in uses_ui:
            id_pattern = uses_ui["id_pattern_field"].value or DEFAULT_PERSONAL_ID_PATTERN
            state["id_pattern"] = id_pattern
        references = tuple(
            line.strip()
            for line in str(references_text).splitlines()
            if line.strip()
        )
        categories = set(state["enabled_categories"])
        return DetectionConfig(
            enabled_categories=categories,
            reference_names=references,
            personal_id_pattern=str(id_pattern).strip(),
            use_nlp=bool(state["use_nlp"]),
        )

    def warning_entries(
        batch: BatchScan | None, result: BatchExportResult | None = None
    ) -> list[tuple[str, str]]:
        entries: list[tuple[str, str]] = []
        if isinstance(batch, BatchScan):
            entries.extend(
                (file.file_id, localize_warning(language(), warning))
                for file in batch.files
                for warning in file.warnings
            )
        if isinstance(result, BatchExportResult):
            entries.extend(
                (file.file_id, localize_warning(language(), warning))
                for file in result.files
                for warning in file.warnings
            )
        return entries

    def update_file_list() -> None:
        ui = state["ui"]
        if not isinstance(ui, dict) or "file_list" not in ui:
            return
        paths = state["paths"]
        assert isinstance(paths, list)
        ui["file_count"].value = t("files_count", count=len(paths))
        if not paths:
            ui["file_list"].controls = [_text(t("no_files"), color=MUTED, size=13)]
        else:
            ui["file_list"].controls = [
                ft.Container(
                    content=ft.Row(
                        [
                            ft.Icon(
                                ft.Icons.DESCRIPTION_OUTLINED, size=16, color=ACCENT
                            ),
                            _text(path.name, size=12, expand=True),
                            _text(path.suffix.lower(), size=11, color=MUTED),
                        ],
                        spacing=8,
                    ),
                    padding=ft.Padding(left=8, top=6, right=8, bottom=6),
                    border=ft.Border.all(1, SOFT_BORDER),
                    bgcolor=ft.Colors.WHITE,
                )
                for path in paths
            ]
        page.update()

    def add_paths(paths: list[Path]) -> None:
        if state["busy"]:
            return
        current = list(state["paths"])
        seen = {str(path).casefold() for path in current}
        skip_tokens = (
            "privacy_shield_audit_",
            ".privacyshield-",
            "_masked_",
            "_review_unsafe_",
        )
        for path in paths:
            try:
                resolved = path.resolve()
            except OSError:
                continue
            if (
                resolved.suffix.casefold() not in {".xlsx", ".docx"}
                or resolved.name.startswith(skip_tokens)
                or not resolved.is_file()
            ):
                continue
            key = str(resolved).casefold()
            if key not in seen:
                seen.add(key)
                current.append(resolved)
        state["paths"] = sorted(current, key=lambda item: str(item).casefold())
        if state["paths"] != list(state.get("scanned_paths", [])):
            clear_review_state("status_initial")
        render()

    async def pick_files_clicked(event) -> None:
        files = await file_picker.pick_files(
            dialog_title=t("pick_files_title"),
            allow_multiple=True,
            file_type=ft.FilePickerFileType.CUSTOM,
            allowed_extensions=["xlsx", "docx"],
        )
        if files:
            add_paths([Path(file.path) for file in files if file.path])

    async def pick_folder_clicked(event) -> None:
        folder = await file_picker.get_directory_path(
            dialog_title=t("pick_input_folder_title")
        )
        if not folder:
            return
        destination = str(state["output_value"])
        add_paths(
            [
                path
                for path in Path(folder).rglob("*")
                if path.is_file()
                and path.suffix.casefold() in {".xlsx", ".docx"}
                and not path.name.startswith(
                    (
                        "~$",
                        "privacy_shield_audit_",
                        ".privacyshield-",
                    )
                )
                and "_masked_" not in path.stem
                and "_review_unsafe_" not in path.stem
                and (
                    not destination
                    or Path(destination).expanduser().resolve()
                    not in path.resolve().parents
                )
            ]
        )

    async def pick_main_output_clicked(event) -> None:
        folder = await file_picker.get_directory_path(
            dialog_title=t("pick_output_folder_title")
        )
        if folder:
            state["output_value"] = folder
            ui = state["ui"]
            if isinstance(ui, dict) and "output_field" in ui:
                ui["output_field"].value = folder
            page.update()

    def clear_files_clicked(event) -> None:
        if state["busy"]:
            return
        state["paths"] = []
        state["scanned_paths"] = []
        clear_review_state("status_initial")
        render()

    def approved_candidates(batch: BatchScan) -> list:
        return [candidate for candidate in batch.candidates if candidate.approved]

    def refresh_compact_state(batch: BatchScan) -> None:
        ui = state["ui"]
        if not isinstance(ui, dict):
            return
        approved = len(approved_candidates(batch))
        if "stat_approved" in ui:
            ui["stat_approved"].value = str(approved)
        disabled = bool(state["busy"]) or approved == 0
        for key in ("export_button", "export_review_button"):
            if key in ui:
                ui[key].disabled = disabled

    def toggle_candidate(event, candidate) -> None:
        if state["busy"]:
            return
        candidate.approved = bool(event.control.value)
        candidate.status = "approved" if candidate.approved else "rejected"
        batch = state.get("batch")
        if isinstance(batch, BatchScan):
            refresh_compact_state(batch)
        page.update()

    def change_mask(event, candidate, preview) -> None:
        if state["busy"]:
            return
        mode = event.control.value
        if mode not in MASK_MODES:
            return
        candidate.mask_mode = mode
        preview.value = candidate.masked_value(settings().masking)
        page.update()

    def category_name(category: str) -> str:
        return CATEGORY_NAMES_BY_LANGUAGE[language()][category]

    def candidate_table(batch: BatchScan, list_height: int) -> ft.Control:
        candidates = batch.candidates
        if not candidates:
            return ft.Container(
                content=ft.Column(
                    [
                        ft.Icon(ft.Icons.CHECK_CIRCLE_OUTLINE, size=42, color=BORDER),
                        _text(t("no_candidates"), size=17),
                        _text(
                            t("no_candidates_body"),
                            size=13,
                            color=MUTED,
                            text_align=ft.TextAlign.CENTER,
                        ),
                    ],
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    alignment=ft.MainAxisAlignment.CENTER,
                    spacing=8,
                ),
                alignment=ft.Alignment.CENTER,
                height=list_height,
            )

        masking = settings().masking
        review_items = []
        for candidate in candidates:
            preview = _text(
                candidate.masked_value(masking),
                size=12,
                color=ACCENT,
                width=150,
            )
            option_style = ft.ButtonStyle(text_style=_plain_style(size=12))

            def mask_option(mode: str) -> str:
                preview_value = masking.render(
                    candidate.original_value, candidate.category, mode
                )
                if len(preview_value) > 26:
                    preview_value = preview_value[:25] + "…"
                return t(f"mask_{mode}", preview=preview_value)

            mode_dropdown = ft.Dropdown(
                value=candidate.mask_mode,
                options=[
                    ft.DropdownOption(
                        key=mode,
                        text=mask_option(mode),
                        style=option_style,
                    )
                    for mode in MASK_MODES
                ],
                width=285,
                text_size=12,
                label=t("masking_method"),
                label_style=_plain_style(size=11, color=MUTED),
                text_style=_plain_style(size=12),
                dense=True,
                enable_filter=False,
                enable_search=False,
                on_select=lambda event, item=candidate, control=preview: change_mask(
                    event, item, control
                ),
            )
            confidence_text = (
                f" · {round(candidate.confidence * 100)}%"
                if candidate.confidence is not None
                else ""
            )
            tier_chip = ft.Container(
                content=_text(
                    f"{t(f'tier_{candidate.tier}')}{confidence_text}",
                    size=11,
                    color=INK,
                ),
                bgcolor=REVIEW_TIER_COLORS[candidate.tier],
                padding=ft.Padding(left=8, top=4, right=8, bottom=4),
            )
            if candidate.nlp_only:
                source_text = t("source_nlp")
            elif candidate.confidence is not None:
                pct = round(candidate.confidence * 100)
                source_text = t("source_both", confidence=pct)
            else:
                source_text = t("source_rule_detail", rule=candidate.rule_id)

            review_items.append(
                ft.Container(
                    content=ft.Column(
                        [
                            ft.Row(
                                [
                                    ft.Checkbox(
                                        label=t("approve"),
                                        value=candidate.approved,
                                        active_color=ACCENT,
                                        label_style=_plain_style(size=11, color=INK),
                                        on_change=lambda event, item=candidate: toggle_candidate(
                                            event, item
                                        ),
                                    ),
                                    ft.Column(
                                        [
                                            _text(
                                                f"{candidate.file_id}  {candidate.file_path.name}",
                                                size=12,
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                            _text(
                                                candidate.location,
                                                size=11,
                                                color=MUTED,
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                        ],
                                        spacing=2,
                                        expand=True,
                                    ),
                                    ft.Column(
                                        [
                                            _text(
                                                t("category"), size=10, color=MUTED
                                            ),
                                            _text(
                                                category_name(candidate.category),
                                                size=12,
                                            ),
                                        ],
                                        spacing=2,
                                        width=120,
                                    ),
                                ],
                                spacing=10,
                                vertical_alignment=ft.CrossAxisAlignment.START,
                            ),
                            ft.Row(
                                [
                                    _text(
                                        t("source_value"),
                                        size=10,
                                        color=MUTED,
                                    ),
                                    _text(
                                        candidate.original_value,
                                        size=13,
                                        expand=True,
                                        selectable=True,
                                        max_lines=3,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                    ),
                                ],
                                spacing=8,
                                vertical_alignment=ft.CrossAxisAlignment.START,
                            ),
                            ft.Row(
                                [
                                    tier_chip,
                                    _text(source_text, size=10, color=MUTED),
                                ],
                                spacing=8,
                                wrap=True,
                            ),
                            ft.Row(
                                [
                                    mode_dropdown,
                                    _text(t("preview"), size=11, color=MUTED),
                                    preview,
                                ],
                                spacing=8,
                                wrap=True,
                                run_spacing=6,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            ),
                        ],
                        spacing=7,
                    ),
                    padding=12,
                    border=ft.Border.all(1, SOFT_BORDER),
                    bgcolor=ft.Colors.WHITE,
                )
            )
        # An explicit viewport height avoids Flet 1.1.4 unbounded-height
        # failures when a scrollable control sits inside nested flex layouts.
        return ft.ListView(
            controls=review_items,
            spacing=8,
            height=list_height,
            padding=ft.Padding(left=0, top=2, right=8, bottom=8),
            build_controls_on_demand=False,
        )

    def set_approval(value: bool, tier: str | None = None) -> None:
        if state["busy"]:
            return
        batch = state.get("batch")
        if not isinstance(batch, BatchScan):
            return
        for candidate in batch.candidates:
            if tier is not None and candidate.tier != tier:
                continue
            candidate.approved = value
            candidate.status = "approved" if value else "rejected"
        state["export_result"] = None
        if isinstance(state["status"], tuple) and state["status"][0].startswith(
            "status_export"
        ):
            set_status("status_initial")
        render()

    async def scan_clicked(event) -> None:
        if state["busy"]:
            return
        paths = state["paths"]
        if not paths:
            notify(t("notify_select_files"), error=True)
            return
        config = build_config()
        if not config.enabled_categories:
            notify(t("notify_categories"), error=True)
            return
        state["busy"] = True
        with progress_lock:
            state["scan_progress"] = {}
        set_status("status_scanning")
        render()
        message = ""
        error = False
        try:
            scan_task = asyncio.create_task(
                asyncio.to_thread(
                    service.scan_files,
                    paths,
                    config,
                    progress=capture_scan_progress,
                )
            )
            while not scan_task.done():
                update_scan_progress_ui(scan_progress_snapshot())
                page.update()
                await asyncio.sleep(0.08)
            batch = await scan_task
            state["batch"] = batch
            state["scanned_paths"] = list(paths)
            state["export_result"] = None
            pending = sum(
                not candidate.approved and candidate.status == "needs_review"
                for candidate in batch.candidates
            )
            status_key = f"nlp_status_{batch.nlp_status}"
            localized_nlp = t(status_key)
            if localized_nlp == status_key:
                localized_nlp = batch.nlp_status
            set_status(
                "status_scan_complete",
                files=len(batch.files),
                total=len(batch.candidates),
                warnings=batch.warning_count,
                pending=pending,
                nlp_status=localized_nlp,
            )
            message = t("notify_scan_complete", count=len(batch.candidates))
        except Exception as exc:
            set_status("status_scan_failed", detail=str(exc))
            message, error = status_value(), True
        finally:
            state["busy"] = False
            render()
        notify(message, error=error)

    async def export_clicked(event, *, review: bool) -> None:
        if state["busy"]:
            return
        batch = state.get("batch")
        if not isinstance(batch, BatchScan):
            notify(t("notify_no_batch"), error=True)
            return
        if not approved_candidates(batch):
            notify(t("notify_no_approved"), error=True)
            return
        ui = state["ui"] if isinstance(state["ui"], dict) else {}
        destination = str(
            ui.get("output_field").value
            if ui.get("output_field") is not None
            else state["output_value"]
        ).strip()
        if not destination:
            notify(t("notify_output_required"), error=True)
            return
        state["busy"] = True
        set_status("status_exporting_review" if review else "status_exporting_final")
        if "main_column" in ui:
            ui["main_column"].disabled = True
        if "progress" in ui:
            ui["progress"].visible = True
            ui["progress"].value = None
        page.update()
        message = ""
        error = False
        try:
            if review:
                result = await asyncio.to_thread(
                    service.export_review_batch, batch, destination
                )
            else:
                result = await asyncio.to_thread(
                    service.export_batch,
                    batch,
                    destination,
                    masking=settings().masking,
                    language=settings().language,
                )
            state["export_result"] = result
            total_warnings = batch.warning_count + result.warning_count
            if review:
                set_status(
                    "status_export_review",
                    exported=result.exported_count,
                    failed=result.failed_count,
                    verified=result.verified_count,
                    warnings=total_warnings,
                )
            else:
                set_status(
                    "status_export_final",
                    exported=result.exported_count,
                    failed=result.failed_count,
                    verified=result.verified_count,
                    warnings=total_warnings,
                )
            error = result.failed_count > 0
            message = status_value()
        except Exception as exc:
            set_status("status_export_failed", detail=str(exc))
            message, error = status_value(), True
        finally:
            state["busy"] = False
            render()
        notify(message, error=error)

    async def export_final_clicked(event) -> None:
        await export_clicked(event, review=False)

    async def export_review_clicked(event) -> None:
        await export_clicked(event, review=True)

    def open_output_clicked(event) -> None:
        result = state.get("export_result")
        if not isinstance(result, BatchExportResult):
            return
        try:
            open_folder(result.output_dir)
        except Exception as exc:
            notify(t("notify_open_failed", detail=str(exc)), error=True)

    def switch_language(new_language: str) -> None:
        new_language = normalize_language(new_language)
        if new_language == language():
            return
        updated = copy.deepcopy(settings())
        updated.language = new_language
        try:
            save_settings(updated)
            state["settings"] = updated
        except (OSError, ValueError):
            state["settings"] = updated
        if isinstance(state["status"], tuple) and state["status"][0].startswith(
            "status_export"
        ):
            set_status("status_initial")
        render()

    def open_settings(event) -> None:
        if state["busy"]:
            return
        state["settings_draft"] = copy.deepcopy(settings())
        state["partial_category"] = "name"
        state["view"] = "settings"
        render()

    def section_title(index: str, key: str) -> ft.Control:
        return ft.Row(
            [
                _text(index, size=11, color=ACCENT),
                ft.Container(width=18, height=1, bgcolor=BORDER),
                _text(t(key), size=12),
            ],
            spacing=8,
        )

    def header_control(show_settings: bool = True) -> ft.Control:
        en_selected = language() == "en"
        lang_buttons = [
            ft.TextButton(
                content="EN",
                style=_button_style(
                    bgcolor=ACCENT if en_selected else None,
                    color=ft.Colors.WHITE if en_selected else INK,
                    side=ft.BorderSide(1, BORDER),
                ),
                on_click=lambda event: switch_language("en"),
            ),
            ft.TextButton(
                content="中文",
                style=_button_style(
                    bgcolor=ACCENT if not en_selected else None,
                    color=ft.Colors.WHITE if not en_selected else INK,
                    side=ft.BorderSide(1, BORDER),
                ),
                on_click=lambda event: switch_language("zh"),
            ),
        ]
        actions = list(lang_buttons)
        if show_settings:
            actions.append(
                ft.OutlinedButton(
                    content=t("settings"),
                    icon=ft.Icons.SETTINGS_OUTLINED,
                    style=_button_style(color=INK, side=ft.BorderSide(1, BORDER)),
                    on_click=open_settings,
                )
            )
        else:
            actions.insert(
                0,
                ft.OutlinedButton(
                    content=t("back"),
                    icon=ft.Icons.ARROW_BACK,
                    style=_button_style(color=INK, side=ft.BorderSide(1, BORDER)),
                    on_click=cancel_settings,
                ),
            )
        return ft.Container(
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Column(
                                [
                                    _text(
                                        t("app_eyebrow"), size=10, color=ACCENT
                                    ),
                                    _text("PrivacyShield", size=30),
                                ],
                                spacing=2,
                            ),
                            ft.Container(expand=True),
                            ft.Column(
                                [
                                    _text(t("edition"), size=10, color=MUTED),
                                    _text(
                                        t("local_processing"),
                                        size=10,
                                        color=MUTED,
                                    ),
                                    _text(t("formats"), size=13),
                                ],
                                horizontal_alignment=ft.CrossAxisAlignment.END,
                                spacing=3,
                            ),
                            ft.Row(actions, spacing=6),
                        ],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    _text(t("app_subtitle"), size=14, color=MUTED),
                ],
                spacing=8,
            ),
            padding=ft.Padding(left=28, top=22, right=28, bottom=18),
            border=ft.Border.only(bottom=ft.BorderSide(1, BORDER)),
        )

    def empty_review(height: int) -> ft.Control:
        return ft.Container(
            content=ft.Column(
                [
                    ft.Icon(ft.Icons.SHIELD_OUTLINED, size=44, color=BORDER),
                    _text(t("review_waiting"), size=18),
                    _text(
                        t("review_waiting_body"),
                        size=13,
                        color=MUTED,
                        text_align=ft.TextAlign.CENTER,
                    ),
                ],
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                alignment=ft.MainAxisAlignment.CENTER,
                spacing=8,
            ),
            alignment=ft.Alignment.CENTER,
            height=height,
        )

    def build_dashboard() -> ft.Control:
        batch = state.get("batch")
        batch_scan = batch if isinstance(batch, BatchScan) else None
        result = state.get("export_result")
        export_result = result if isinstance(result, BatchExportResult) else None
        paths = list(state["paths"])
        masking = settings().masking
        busy = bool(state["busy"])

        file_list = ft.ListView(
            spacing=6,
            padding=ft.Padding(left=0, top=4, right=0, bottom=4),
            height=126,
            controls=[_text(t("no_files"), color=MUTED, size=13)],
        )
        file_count = _text(
            t("files_count", count=len(paths)), color=MUTED, size=12
        )
        output_field = _field(
            value=str(state["output_value"]),
            label=t("output_folder"),
            on_change=lambda event: state.__setitem__(
                "output_value", event.control.value or ""
            ),
        )
        reference_names_field = _field(
            value=str(state["reference_names"]),
            label=t("name_list_label"),
            hint_text=t("name_list_hint"),
            multiline=True,
            min_lines=2,
            max_lines=4,
            on_change=lambda event: update_text_detection(
                "reference_names", event.control.value or ""
            ),
        )
        id_pattern_field = _field(
            value=str(state["id_pattern"]),
            label=t("id_label"),
            on_change=lambda event: update_text_detection(
                "id_pattern", event.control.value or ""
            ),
        )
        nlp_checkbox = ft.Checkbox(
            label=t("nlp_checkbox"),
            value=bool(state["use_nlp"]),
            active_color=ACCENT,
            label_style=_plain_style(size=12, color=INK),
            on_change=lambda event: update_nlp(bool(event.control.value)),
        )
        ready_text = availability_message()
        nlp_note = _text(
            t("nlp_ready") if ready_text.startswith("Available locally") else ready_text,
            size=11,
            color=MUTED,
        )
        category_checks = {}
        for category in ALL_CATEGORIES:
            checkbox = ft.Checkbox(
                label=t(
                    "category_option",
                    name=category_name(category),
                    label=masking.label.render(category),
                ),
                value=category in state["enabled_categories"],
                active_color=ACCENT,
                label_style=_plain_style(size=13, color=INK),
                on_change=lambda event, key=category: update_category(
                    key, bool(event.control.value)
                ),
            )
            category_checks[category] = checkbox

        status_text = _text(status_value(), size=13, color=MUTED)
        candidates = batch_scan.candidates if batch_scan else []
        stat_files = _text(str(len(batch_scan.files)) if batch_scan else "0", size=24)
        stat_candidates = _text(str(len(candidates)), size=24)
        approved_count = (
            len(approved_candidates(batch_scan)) if batch_scan else 0
        )
        stat_approved = _text(str(approved_count), size=24)
        scanning = busy and state["status"][0] == "status_scanning"
        progress_snapshot = scan_progress_snapshot()
        progress_view = scan_progress_view(progress_snapshot)
        scan_overall_text = _text(
            str(progress_view["overall_text"]), size=12, color=INK
        )
        scan_overall_progress = ft.ProgressBar(
            value=float(progress_view["overall_value"]),
            color=ACCENT,
            bgcolor=SOFT_BORDER,
            bar_height=5,
        )
        scan_file_text = _text(
            str(progress_view["file_text"]), size=11, color=MUTED
        )
        scan_file_progress = ft.ProgressBar(
            value=float(progress_view["file_value"]),
            color=INK,
            bgcolor=SOFT_BORDER,
            bar_height=3,
        )
        scan_progress_panel = ft.Container(
            content=ft.Column(
                [
                    scan_overall_text,
                    scan_overall_progress,
                    scan_file_text,
                    scan_file_progress,
                ],
                spacing=6,
            ),
            visible=scanning,
            padding=ft.Padding(left=0, top=4, right=0, bottom=8),
        )
        progress = ft.ProgressBar(
            value=None if busy else 0,
            color=ACCENT,
            bgcolor=SOFT_BORDER,
            bar_height=3,
            visible=busy and not scanning,
        )
        warning_details = warning_entries(batch_scan, export_result)
        try:
            window_height = float(getattr(page.window, "height", 900) or 900)
        except (TypeError, ValueError):
            window_height = 900.0
        # Reserve space for the fixed header, controls, warning panel and export
        # actions. The candidate viewport receives an explicit bounded height;
        # it never depends on flex measurement inside nested Flet containers.
        reserved_height = 620 if warning_details else 510
        review_host_height = max(140, int(window_height - reserved_height))
        review_viewport_height = max(120, review_host_height - 20)
        review_host = ft.Container(
            content=(
                candidate_table(batch_scan, review_viewport_height)
                if batch_scan is not None
                else empty_review(review_viewport_height)
            ),
            height=review_host_height,
            border=ft.Border.only(top=ft.BorderSide(1, BORDER)),
            padding=ft.Padding(left=0, top=12, right=0, bottom=8),
        )
        warning_list = ft.ListView(
            controls=[
                _text(f"{file_id}  {warning}", size=11, color=MUTED)
                for file_id, warning in warning_details
            ],
            spacing=4,
            height=82,
        )
        warnings_panel = ft.Container(
            content=ft.Column(
                [_text(t("review_warnings"), size=13), warning_list], spacing=6
            ),
            visible=bool(warning_details),
            padding=12,
            border=ft.Border.all(1, SOFT_BORDER),
            bgcolor=PANEL_BG,
        )
        scan_button = ft.FilledButton(
            content=t("scan_files"),
            icon=ft.Icons.SEARCH,
            bgcolor=INK,
            color=ft.Colors.WHITE,
            disabled=busy,
            style=_button_style(bgcolor=INK, color=ft.Colors.WHITE),
            on_click=lambda event: page.run_task(scan_clicked, event),
        )
        has_approved = approved_count > 0
        export_button = ft.FilledButton(
            content=t("export_final"),
            icon=ft.Icons.DOWNLOAD,
            bgcolor=ACCENT,
            color=ft.Colors.WHITE,
            disabled=busy or not has_approved,
            style=_button_style(bgcolor=ACCENT, color=ft.Colors.WHITE),
            on_click=lambda event: page.run_task(export_final_clicked, event),
        )
        export_review_button = ft.OutlinedButton(
            content=t("export_review"),
            icon=ft.Icons.HIGHLIGHT_ALT,
            disabled=busy or not has_approved,
            style=_button_style(color=INK, side=ft.BorderSide(1, BORDER)),
            on_click=lambda event: page.run_task(export_review_clicked, event),
        )
        open_output_button = ft.TextButton(
            content=t("open_output_folder"),
            icon=ft.Icons.FOLDER_OPEN,
            visible=export_result is not None,
            style=_button_style(color=INK),
            on_click=open_output_clicked,
        )

        sidebar = ft.Container(
            content=ft.Column(
                [
                    section_title("01", "input_files"),
                    ft.Row(
                        [
                            ft.OutlinedButton(
                                content=t("choose_files"),
                                icon=ft.Icons.UPLOAD_FILE,
                                style=_button_style(
                                    color=INK, side=ft.BorderSide(1, BORDER)
                                ),
                                on_click=lambda event: page.run_task(
                                    pick_files_clicked, event
                                ),
                            ),
                            ft.TextButton(
                                content=t("choose_folder"),
                                icon=ft.Icons.FOLDER_OPEN,
                                style=_button_style(color=INK),
                                on_click=lambda event: page.run_task(
                                    pick_folder_clicked, event
                                ),
                            ),
                            ft.Container(expand=True),
                            ft.TextButton(
                                content=t("clear"),
                                style=_button_style(color=INK),
                                on_click=clear_files_clicked,
                            ),
                        ],
                        spacing=4,
                    ),
                    ft.Row(
                        [
                            file_count,
                            ft.Container(expand=True),
                            _text(t("formats_only"), size=11, color=MUTED),
                        ]
                    ),
                    ft.Container(
                        content=file_list,
                        padding=8,
                        border=ft.Border.all(1, SOFT_BORDER),
                        bgcolor=PANEL_BG,
                    ),
                    ft.Container(height=8),
                    section_title("02", "categories"),
                    ft.Row(
                        list(category_checks.values()),
                        wrap=True,
                        spacing=16,
                        run_spacing=6,
                    ),
                    nlp_checkbox,
                    nlp_note,
                    ft.ExpansionTile(
                        title=_text(t("advanced_title"), size=13),
                        subtitle=_text(t("advanced_subtitle"), size=11, color=MUTED),
                        controls=[
                            ft.Column(
                                [
                                    reference_names_field,
                                    ft.Container(height=14),
                                    id_pattern_field,
                                    ft.Container(height=8),
                                    _text(
                                        t("advanced_helper"),
                                        size=11,
                                        color=MUTED,
                                    ),
                                ],
                                spacing=12,
                            )
                        ],
                        expanded=False,
                        tile_padding=0,
                        controls_padding=ft.Padding(
                            left=0, top=10, right=0, bottom=10
                        ),
                    ),
                    ft.Container(height=8),
                    section_title("03", "output"),
                    ft.Row(
                        [
                            ft.Container(content=output_field, expand=True),
                            ft.IconButton(
                                icon=ft.Icons.FOLDER_OPEN,
                                tooltip=t("choose_output_tooltip"),
                                icon_color=INK,
                                on_click=lambda event: page.run_task(
                                    pick_main_output_clicked, event
                                ),
                            ),
                        ],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    _text(t("output_note"), size=11, color=MUTED),
                    ft.Container(height=6),
                    scan_button,
                ],
                spacing=10,
                scroll=ft.ScrollMode.AUTO,
                expand=True,
            ),
            width=390,
            padding=18,
            border=ft.Border.all(1, BORDER),
            bgcolor=APP_BG,
        )

        def stat_block(value_control, key):
            return ft.Column(
                [value_control, _text(t(key), size=11, color=MUTED)], spacing=0
            )

        def bulk_button(label_key, icon, value, tier=None):
            return ft.TextButton(
                content=t(label_key),
                icon=icon,
                disabled=busy or batch_scan is None,
                style=_button_style(color=INK),
                on_click=lambda event: set_approval(value, tier),
            )

        stats_row = ft.Row(
            [
                stat_block(stat_files, "stats_files"),
                ft.Container(width=1, height=38, bgcolor=SOFT_BORDER),
                stat_block(stat_candidates, "stats_candidates"),
                ft.Container(width=1, height=38, bgcolor=SOFT_BORDER),
                stat_block(stat_approved, "stats_approved"),
            ],
            spacing=22,
        )
        toolbar = ft.Row(
            [
                bulk_button("approve_high", ft.Icons.DONE, True, "high"),
                bulk_button("approve_medium", ft.Icons.DONE_ALL, True, "medium"),
                bulk_button("approve_low", ft.Icons.LOW_PRIORITY, True, "low"),
                bulk_button("approve_all", ft.Icons.DONE_ALL, True, None),
                bulk_button("reject_all", ft.Icons.CLEAR_ALL, False, None),
            ],
            spacing=2,
            wrap=True,
            run_spacing=2,
        )
        action_bar = ft.Container(
            content=ft.Row(
                [
                    open_output_button,
                    ft.Container(expand=True),
                    export_review_button,
                    export_button,
                ],
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            padding=ft.Padding(left=0, top=8, right=0, bottom=8),
            border=ft.Border.only(
                top=ft.BorderSide(1, SOFT_BORDER),
                bottom=ft.BorderSide(1, SOFT_BORDER),
            ),
        )
        review_area = ft.Container(
            content=ft.Column(
                [
                    ft.Row(
                        [stats_row, ft.Container(expand=True)],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    toolbar,
                    progress,
                    scan_progress_panel,
                    status_text,
                    action_bar,
                    review_host,
                    warnings_panel,
                    _text(t("footer_note"), size=10, color=MUTED),
                ],
                spacing=9,
                expand=True,
            ),
            expand=True,
            padding=18,
            border=ft.Border.all(1, BORDER),
            bgcolor=PANEL_BG,
            disabled=busy,
        )
        body = ft.Container(
            content=ft.Row(
                [sidebar, review_area],
                spacing=18,
                expand=True,
                vertical_alignment=ft.CrossAxisAlignment.STRETCH,
            ),
            expand=True,
            padding=ft.Padding(left=28, top=20, right=28, bottom=24),
        )
        main_column = ft.Column(
            [header_control(), body],
            spacing=0,
            expand=True,
            disabled=busy,
        )
        state["ui"] = {
            "main_column": main_column,
            "file_list": file_list,
            "file_count": file_count,
            "output_field": output_field,
            "reference_names_field": reference_names_field,
            "id_pattern_field": id_pattern_field,
            "category_checks": category_checks,
            "status_text": status_text,
            "stat_approved": stat_approved,
            "progress": progress,
            "scan_overall_progress": scan_overall_progress,
            "scan_overall_text": scan_overall_text,
            "scan_file_progress": scan_file_progress,
            "scan_file_text": scan_file_text,
            "export_button": export_button,
            "export_review_button": export_review_button,
        }
        update_file_list()
        return main_column

    def sync_partial_controls(draft: AppSettings) -> None:
        ui = state["ui"]
        if not isinstance(ui, dict):
            return
        controls = ui.get("partial_controls")
        if not isinstance(controls, dict):
            return
        category = str(state["partial_category"])
        rule = draft.masking.partial[category]
        rule.symbol = controls["symbol"].value or ""
        rule.mask_length = _safe_int(controls["mask_length"].value, 0)
        rule.match_hidden_length = bool(controls["match_hidden"].value)
        rule.keep_mode = controls["keep_mode"].value or "end"
        rule.keep_right = _safe_int(controls["keep_right"].value, 0)
        rule.keep_left = _safe_int(controls["keep_left"].value, 0)
        rule.middle_skip = _safe_int(controls["middle_skip"].value, 0)
        rule.middle_length = _safe_int(controls["middle_length"].value, 0)
        rule.keep_count = rule.keep_right
        try:
            preview = rule.render(PARTIAL_SAMPLES[category])
        except Exception:
            preview = "—"
        if "partial_preview" in ui:
            ui["partial_preview"].value = t("partial_preview", preview=preview)

    def load_partial_category(draft: AppSettings) -> None:
        ui = state["ui"]
        if not isinstance(ui, dict):
            return
        controls = ui.get("partial_controls")
        if not isinstance(controls, dict):
            return
        category = str(state["partial_category"])
        rule = draft.masking.partial[category]
        controls["symbol"].value = rule.symbol
        controls["mask_length"].value = str(rule.mask_length)
        controls["match_hidden"].value = rule.match_hidden_length
        controls["keep_mode"].value = rule.keep_mode
        controls["keep_right"].value = str(rule.keep_right)
        controls["keep_left"].value = str(rule.keep_left)
        controls["middle_skip"].value = str(rule.middle_skip)
        controls["middle_length"].value = str(rule.middle_length)
        update_partial_visibility(rule.keep_mode)

    def update_partial_visibility(mode: str) -> None:
        ui = state["ui"]
        if not isinstance(ui, dict):
            return
        controls = ui.get("partial_controls")
        if not isinstance(controls, dict):
            return
        controls["keep_right"].visible = mode in {"end", "both"}
        controls["keep_left"].visible = mode in {"start", "both"}
        controls["middle_skip"].visible = mode == "middle"
        controls["middle_length"].visible = mode == "middle"

    def partial_edited(event) -> None:
        draft = state.get("settings_draft")
        if isinstance(draft, AppSettings):
            sync_partial_controls(draft)
            page.update()

    def partial_mode_changed(event) -> None:
        update_partial_visibility(str(event.control.value or "end"))
        partial_edited(event)

    def partial_category_changed(event) -> None:
        draft = state.get("settings_draft")
        if not isinstance(draft, AppSettings):
            return
        sync_partial_controls(draft)
        state["partial_category"] = event.control.value or "name"
        load_partial_category(draft)
        sync_partial_controls(draft)
        page.update()

    async def browse_settings_output(event) -> None:
        folder = await file_picker.get_directory_path(
            dialog_title=t("pick_output_folder_title")
        )
        draft = state.get("settings_draft")
        if not folder or not isinstance(draft, AppSettings):
            return
        draft.output_dir = Path(folder)
        ui = state["ui"]
        if isinstance(ui, dict) and "settings_output_field" in ui:
            ui["settings_output_field"].value = folder
        page.update()

    def settings_language_changed(event) -> None:
        draft = state.get("settings_draft")
        if isinstance(draft, AppSettings):
            draft.language = normalize_language(event.control.value)

    def cancel_settings(event) -> None:
        state["settings_draft"] = None
        state["view"] = "main"
        state["ui"] = {}
        render()

    def reset_settings(event) -> None:
        state["settings_draft"] = default_app_settings()
        state["partial_category"] = "name"
        render()

    def save_settings_clicked(event) -> None:
        draft = state.get("settings_draft")
        if not isinstance(draft, AppSettings):
            return
        ui = state["ui"] if isinstance(state["ui"], dict) else {}
        try:
            sync_partial_controls(draft)
            draft.output_dir = Path(
                (ui.get("settings_output_field").value or "").strip()
            ).expanduser()
            if not str(draft.output_dir).strip() or str(draft.output_dir) == ".":
                raise ValueError("Output directory cannot be empty.")
            draft.masking.full.symbol = ui["full_symbol"].value or ""
            draft.masking.full.fixed_length = _safe_int(
                ui["full_length"].value, 0
            )
            draft.masking.full.match_original_length = bool(
                ui["full_match_original"].value
            )
            draft.masking.label.open_bracket = ui["label_open"].value or ""
            draft.masking.label.close_bracket = ui["label_close"].value or ""
            for category in ALL_CATEGORIES:
                draft.masking.label.contents[category] = (
                    ui["label_contents"][category].value or ""
                )
            draft.language = normalize_language(ui["settings_language"].value)
            saved = copy.deepcopy(draft)
            validate_masking_settings(saved.masking)
            save_settings(saved)
            state["settings"] = saved
            state["output_value"] = str(saved.output_dir)
            state["settings_draft"] = None
            state["view"] = "main"
            state["ui"] = {}
            render()
            notify(t("notify_saved"))
        except (ValueError, OSError, KeyError, TypeError):
            notify(t("notify_settings_invalid"), error=True)

    def settings_title(title_key: str, note_key: str | None = None) -> ft.Control:
        controls = [_text(t(title_key), size=15)]
        if note_key:
            controls.append(_text(t(note_key), size=11, color=MUTED))
        return ft.Column(controls, spacing=3)

    def build_settings() -> ft.Control:
        draft = state.get("settings_draft")
        if not isinstance(draft, AppSettings):
            state["settings_draft"] = copy.deepcopy(settings())
            draft = state["settings_draft"]
            assert isinstance(draft, AppSettings)

        settings_language = ft.Dropdown(
            value=draft.language,
            label=t("settings_language"),
            options=[
                ft.DropdownOption(
                    key="en", text="English", style=_plain_style(size=13)
                ),
                ft.DropdownOption(
                    key="zh", text="中文", style=_plain_style(size=13)
                ),
            ],
            width=240,
            dense=True,
            text_style=_plain_style(size=13),
            label_style=_plain_style(size=12, color=MUTED),
            on_select=settings_language_changed,
        )
        settings_output_field = _field(
            value=str(draft.output_dir),
            label=t("settings_output"),
            expand=True,
        )
        full_symbol = _field(
            value=draft.masking.full.symbol,
            label=t("mask_symbol"),
            width=180,
        )
        full_length = _field(
            value=str(draft.masking.full.fixed_length),
            label=t("fixed_length"),
            width=180,
            keyboard_type=ft.KeyboardType.NUMBER,
        )
        full_match_original = ft.Checkbox(
            label=t("match_original"),
            value=draft.masking.full.match_original_length,
            active_color=ACCENT,
            label_style=_plain_style(size=12, color=INK),
        )
        label_open = _field(
            value=draft.masking.label.open_bracket,
            label=t("open_bracket"),
            width=180,
        )
        label_close = _field(
            value=draft.masking.label.close_bracket,
            label=t("close_bracket"),
            width=180,
        )
        label_contents = {}
        for category in ALL_CATEGORIES:
            label_contents[category] = _field(
                value=draft.masking.label.contents[category],
                label=t("label_content", category=category_name(category)),
                width=345,
            )
        partial_category = str(state["partial_category"])
        partial_category_dropdown = ft.Dropdown(
            value=partial_category,
            label=t("partial_category"),
            options=[
                ft.DropdownOption(
                    key=category,
                    text=category_name(category),
                    style=_plain_style(size=13),
                )
                for category in ALL_CATEGORIES
            ],
            width=300,
            dense=True,
            text_style=_plain_style(size=13),
            label_style=_plain_style(size=12, color=MUTED),
            on_select=partial_category_changed,
        )
        partial_symbol = _field(value="", label=t("mask_symbol"), width=170, on_change=partial_edited)
        partial_mask_length = _field(
            value="",
            label=t("mask_length"),
            width=215,
            keyboard_type=ft.KeyboardType.NUMBER,
            on_change=partial_edited,
        )
        partial_match_hidden = ft.Checkbox(
            label=t("match_hidden"),
            active_color=ACCENT,
            label_style=_plain_style(size=12, color=INK),
            on_change=partial_edited,
        )
        partial_keep_mode = ft.Dropdown(
            label=t("keep_mode"),
            options=[
                ft.DropdownOption(
                    key="end", text=t("keep_end"), style=_plain_style(size=13)
                ),
                ft.DropdownOption(
                    key="start", text=t("keep_start"), style=_plain_style(size=13)
                ),
                ft.DropdownOption(
                    key="both", text=t("keep_both"), style=_plain_style(size=13)
                ),
                ft.DropdownOption(
                    key="middle", text=t("keep_middle"), style=_plain_style(size=13)
                ),
            ],
            width=230,
            dense=True,
            text_style=_plain_style(size=13),
            label_style=_plain_style(size=12, color=MUTED),
            on_select=partial_mode_changed,
        )
        partial_keep_right = _field(
            value="",
            label=t("keep_right"),
            width=230,
            keyboard_type=ft.KeyboardType.NUMBER,
            on_change=partial_edited,
        )
        partial_keep_left = _field(
            value="",
            label=t("keep_left"),
            width=230,
            keyboard_type=ft.KeyboardType.NUMBER,
            on_change=partial_edited,
        )
        partial_middle_skip = _field(
            value="",
            label=t("middle_skip"),
            width=265,
            keyboard_type=ft.KeyboardType.NUMBER,
            on_change=partial_edited,
        )
        partial_middle_length = _field(
            value="",
            label=t("middle_length"),
            width=240,
            keyboard_type=ft.KeyboardType.NUMBER,
            on_change=partial_edited,
        )
        partial_preview = _text("", size=12, color=ACCENT)

        def section_block(index: str, key: str, note_key: str, controls: list) -> ft.Control:
            return ft.Container(
                content=ft.Column(
                    [
                        section_title(index, key),
                        _text(t(note_key), size=11, color=MUTED),
                        ft.Container(height=2),
                        *controls,
                    ],
                    spacing=10,
                ),
                padding=ft.Padding(left=0, top=16, right=0, bottom=18),
                border=ft.Border.only(bottom=ft.BorderSide(1, SOFT_BORDER)),
            )

        label_grid = ft.Row(
            list(label_contents.values()),
            wrap=True,
            spacing=18,
            run_spacing=10,
        )
        partial_rows = [
            ft.Row(
                [
                    partial_symbol,
                    partial_mask_length,
                    partial_match_hidden,
                ],
                wrap=True,
                spacing=14,
                run_spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            ft.Row(
                [
                    partial_keep_mode,
                ],
                spacing=14,
            ),
            ft.Row(
                [
                    partial_keep_right,
                    partial_keep_left,
                    partial_middle_skip,
                    partial_middle_length,
                ],
                wrap=True,
                spacing=14,
                run_spacing=10,
            ),
            partial_preview,
        ]
        settings_column = ft.Column(
            [
                header_control(show_settings=False),
                ft.Container(
                    content=ft.Column(
                        [
                            ft.Column(
                                [
                                    _text(t("settings_title"), size=27),
                                    _text(
                                        t("settings_subtitle"),
                                        size=13,
                                        color=MUTED,
                                    ),
                                ],
                                spacing=4,
                            ),
                            section_block(
                                "01",
                                "settings_language",
                                "settings_language_note",
                                [settings_language],
                            ),
                            section_block(
                                "02",
                                "settings_output",
                                "settings_output_note",
                                [
                                    ft.Row(
                                        [
                                            settings_output_field,
                                            ft.OutlinedButton(
                                                content=t("choose_folder"),
                                                icon=ft.Icons.FOLDER_OPEN,
                                                style=_button_style(
                                                    color=INK,
                                                    side=ft.BorderSide(1, BORDER),
                                                ),
                                                on_click=lambda event: page.run_task(
                                                    browse_settings_output, event
                                                ),
                                            ),
                                        ],
                                        spacing=8,
                                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    )
                                ],
                            ),
                            section_block(
                                "03",
                                "settings_full_title",
                                "settings_full_desc",
                                [
                                    ft.Row(
                                        [
                                            full_symbol,
                                            full_length,
                                            full_match_original,
                                        ],
                                        wrap=True,
                                        spacing=14,
                                        run_spacing=8,
                                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    )
                                ],
                            ),
                            section_block(
                                "04",
                                "settings_label_title",
                                "settings_label_desc",
                                [
                                    ft.Row(
                                        [label_open, label_close],
                                        spacing=14,
                                    ),
                                    label_grid,
                                ],
                            ),
                            section_block(
                                "05",
                                "settings_partial_title",
                                "settings_partial_desc",
                                [
                                    partial_category_dropdown,
                                    *partial_rows,
                                ],
                            ),
                            section_block(
                                "06",
                                "settings_github_title",
                                "settings_github_note",
                                [
                                    ft.OutlinedButton(
                                        content=t("github_soon"),
                                        icon=ft.Icons.CODE,
                                        disabled=True,
                                        style=_button_style(
                                            color=MUTED,
                                            side=ft.BorderSide(1, SOFT_BORDER),
                                        ),
                                    )
                                ],
                            ),
                        ],
                        spacing=2,
                        scroll=ft.ScrollMode.AUTO,
                        expand=True,
                    ),
                    padding=ft.Padding(left=28, top=22, right=28, bottom=28),
                    expand=True,
                ),
                ft.Container(
                    content=ft.Row(
                        [
                            ft.OutlinedButton(
                                content=t("cancel"),
                                style=_button_style(
                                    color=INK, side=ft.BorderSide(1, BORDER)
                                ),
                                on_click=cancel_settings,
                            ),
                            ft.TextButton(
                                content=t("reset_defaults"),
                                style=_button_style(color=INK),
                                on_click=reset_settings,
                            ),
                            ft.Container(expand=True),
                            ft.FilledButton(
                                content=t("save_settings"),
                                icon=ft.Icons.SAVE_OUTLINED,
                                style=_button_style(
                                    bgcolor=ACCENT, color=ft.Colors.WHITE
                                ),
                                on_click=save_settings_clicked,
                            ),
                        ],
                        spacing=8,
                    ),
                    padding=ft.Padding(left=28, top=12, right=28, bottom=14),
                    border=ft.Border.only(top=ft.BorderSide(1, BORDER)),
                    bgcolor=PANEL_BG,
                ),
            ],
            spacing=0,
            expand=True,
        )
        state["ui"] = {
            "settings_column": settings_column,
            "settings_output_field": settings_output_field,
            "settings_language": settings_language,
            "full_symbol": full_symbol,
            "full_length": full_length,
            "full_match_original": full_match_original,
            "label_open": label_open,
            "label_close": label_close,
            "label_contents": label_contents,
            "partial_controls": {
                "symbol": partial_symbol,
                "mask_length": partial_mask_length,
                "match_hidden": partial_match_hidden,
                "keep_mode": partial_keep_mode,
                "keep_right": partial_keep_right,
                "keep_left": partial_keep_left,
                "middle_skip": partial_middle_skip,
                "middle_length": partial_middle_length,
            },
            "partial_preview": partial_preview,
        }
        load_partial_category(draft)
        sync_partial_controls(draft)
        return settings_column

    def render() -> None:
        current_ui = state.get("ui")
        if (
            state["view"] == "main"
            and isinstance(current_ui, dict)
            and current_ui.get("output_field") is not None
        ):
            state["output_value"] = current_ui["output_field"].value or ""
        if state["view"] == "settings":
            root.content = build_settings()
        else:
            root.content = build_dashboard()
        page.update()

    render()


if __name__ == "__main__":
    ft.run(main)
