"""Bilingual audit workbook generation without raw sensitive values."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .models import (
    BatchExportResult,
    BatchScan,
    CATEGORY_NAMES_BY_LANGUAGE,
    MaskingSettings,
    masking_value,
)


_COPY = {
    "en": {
        "sheets": {
            "summary": "Summary",
            "files": "File Results",
            "candidates": "Candidates",
            "warnings": "Warnings",
        },
        "metric_value": ("Metric", "Value"),
        "summary_labels": (
            "Batch ID",
            "Generated at",
            "Files scanned",
            "Candidates detected",
            "Candidates approved",
            "Candidates pending review",
            "Candidates rejected",
            "Confidence tier high",
            "Confidence tier medium",
            "Confidence tier low",
            "NLP status",
            "NLP model",
            "Candidates exported and verified",
            "Files exported",
            "Files failed",
            "Scan and export warnings",
        ),
        "not_used": "Not used",
        "files_headers": (
            "File ID",
            "Format",
            "Safe File Name",
            "Detected",
            "Approved",
            "Verified",
            "Status",
            "Output File",
            "Error / skip code",
        ),
        "candidate_headers": (
            "Candidate ID",
            "File ID",
            "Format",
            "Location",
            "Category",
            "Tier",
            "Confidence",
            "Rule / Evidence",
            "Masking mode",
            "Safe replacement",
            "Decision",
            "Status",
        ),
        "warning_headers": ("File ID", "Stage", "Warning"),
        "kinds": {"Excel": "Excel", "Word": "Word", "Unsupported": "Unsupported"},
        "statuses": {
            "exported": "exported",
            "failed": "failed",
            "skipped": "skipped",
            "not_exported": "not_exported",
            "pending": "pending",
            "verified": "verified",
            "needs_review": "needs_review",
            "rejected": "rejected",
            "source_changed": "source_changed",
            "approved": "approved",
        },
        "tiers": {
            "high": "High - confident sensitive",
            "medium": "Medium - needs human review",
            "low": "Low - review carefully",
        },
        "decisions": {
            "approved": "approved",
            "pending_review": "pending_review",
            "rejected": "rejected",
        },
        "modes": {"full": "full", "label": "label", "partial": "partial"},
        "stages": {"scan": "scan", "export": "export"},
        "nlp_statuses": {
            "active": "active",
            "disabled": "disabled",
            "unavailable": "unavailable - rules only",
            "partial_fallback": "partial fallback - rules only after failure",
            "not_applicable": "not applicable - NLP categories disabled",
            "not_needed": "not needed - no eligible long text",
        },
        "location_withheld": "Location withheld",
        "warnings": {
            "NLP unavailable": "NLP unavailable; detection used rules only.",
            "NLP failed": "NLP runtime fallback; inspect batch NLP status.",
            "NLP skipped": "NLP skipped text blocks longer than its supported limit.",
            "NLP is active": "Local English NLP was active; suggestions require approval.",
            "English NLP was not used": "NLP categories were disabled for this batch.",
            "NLP was enabled, but no eligible": "No eligible long text was found; structured fields used rules only.",
            "NLP was": "NLP coverage requires review.",
            "Source changed": "Source changed; scan and review again.",
            "Read failed": "Input could not be read; check the local application.",
            "Export failed": "Export failed; check the file error code.",
            "header": "Header detection or header/footer coverage requires review.",
            "hidden": "Hidden sheet content was scanned.",
            "hyperlink": "Hyperlink handling requires review.",
            "properties": "Metadata or unsupported content requires review.",
            "Sheet names": "Metadata or unsupported content requires review.",
            "not scanned or removed": "Unsupported content or processing limitation; inspect local warnings before sharing.",
            "not processed": "Unsupported content or processing limitation; inspect local warnings before sharing.",
            "review manually": "Unsupported content or processing limitation; inspect local warnings before sharing.",
        },
        "warning_fallback": "Unsupported content or processing limitation; inspect local warnings before sharing.",
    },
    "zh": {
        "sheets": {
            "summary": "汇总",
            "files": "文件结果",
            "candidates": "候选项",
            "warnings": "警告",
        },
        "metric_value": ("指标", "值"),
        "summary_labels": (
            "批次编号",
            "生成时间",
            "扫描文件数",
            "检出候选项数",
            "已批准候选项数",
            "待人工复核候选项数",
            "已拒绝候选项数",
            "高置信等级数量",
            "中置信等级数量",
            "低置信等级数量",
            "NLP 状态",
            "NLP 模型",
            "已导出并核验候选项数",
            "已导出文件数",
            "失败文件数",
            "扫描与导出警告数",
        ),
        "not_used": "未使用",
        "files_headers": (
            "文件编号",
            "格式",
            "安全文件名",
            "检出数",
            "已批准数",
            "已核验数",
            "状态",
            "输出文件",
            "错误/跳过代码",
        ),
        "candidate_headers": (
            "候选项编号",
            "文件编号",
            "格式",
            "位置",
            "类别",
            "置信等级",
            "置信度",
            "规则/证据",
            "脱敏方式",
            "安全替换结果",
            "审核决定",
            "状态",
        ),
        "warning_headers": ("文件编号", "阶段", "警告"),
        "kinds": {"Excel": "Excel", "Word": "Word", "Unsupported": "不支持"},
        "statuses": {
            "exported": "已导出",
            "failed": "失败",
            "skipped": "已跳过",
            "not_exported": "未导出",
            "pending": "待处理",
            "verified": "已核验",
            "needs_review": "待人工复核",
            "rejected": "已拒绝",
            "source_changed": "源文件已变化",
            "approved": "已批准",
        },
        "tiers": {
            "high": "高 - 确信为敏感信息",
            "medium": "中 - 需人工复核",
            "low": "低 - 建议重点复核",
        },
        "decisions": {
            "approved": "已批准",
            "pending_review": "待人工复核",
            "rejected": "已拒绝",
        },
        "modes": {"full": "完全遮盖", "label": "标签替换", "partial": "部分遮盖"},
        "stages": {"scan": "扫描", "export": "导出"},
        "nlp_statuses": {
            "active": "已启用",
            "disabled": "未启用",
            "unavailable": "不可用，已回退为规则识别",
            "partial_fallback": "部分回退，故障后仅使用规则识别",
            "not_applicable": "不适用，NLP 类别未启用",
            "not_needed": "无需运行，未发现符合条件的长文本",
        },
        "location_withheld": "位置已隐藏",
        "warnings": {
            "NLP unavailable": "NLP 不可用，本批次已回退为规则识别。",
            "NLP failed": "NLP 运行失败，后续内容已回退为规则识别，请检查 NLP 状态。",
            "NLP skipped": "部分超长文本超过 NLP 支持上限，已跳过 NLP。",
            "NLP is active": "本地英文 NLP 已启用，模型建议须经人工批准。",
            "English NLP was not used": "NLP 相关类别未启用，本批次未运行 NLP。",
            "NLP was enabled, but no eligible": "已启用 NLP，但未发现符合条件的长文本；结构化字段仅使用规则识别。",
            "NLP was": "NLP 覆盖情况需要人工检查。",
            "Source changed": "源文件已变化，请重新扫描并审核。",
            "Read failed": "无法读取输入文件，请在本地应用中检查文件。",
            "Export failed": "导出失败，请检查错误代码。",
            "header": "表头识别或页眉页脚覆盖需要人工检查。",
            "hidden": "已扫描隐藏工作表内容。",
            "hyperlink": "超链接处理需要人工检查。",
            "properties": "元数据或暂不支持的内容需要人工检查。",
            "Sheet names": "元数据或暂不支持的内容需要人工检查。",
            "not scanned or removed": "存在未处理的不支持内容，对外分享前请检查本地警告。",
            "not processed": "存在未处理的不支持内容，对外分享前请检查本地警告。",
            "review manually": "存在未处理的不支持内容，对外分享前请检查本地警告。",
        },
        "warning_fallback": "存在暂不支持的内容或处理限制，对外分享前请检查本地警告。",
    },
}


def _language(value: str) -> str:
    return "zh" if value == "zh" else "en"


def _safe_location(candidate, withheld: str) -> str:
    value = candidate.safe_location
    pattern = (
        r"Sheet\d+![A-Z]+\d+"
        if candidate.file_kind == "Excel"
        else r"(?:Body / P\d+|Table \d+(?: / R\d+C\d+ / Nested \d+)* / R\d+C\d+ / P\d+)"
    )
    return value if re.fullmatch(pattern, value) else withheld


def _warning_summary(warning: str, copy: dict[str, str | dict[str, str]]) -> str:
    """Only controlled, localized summaries enter shareable audit files."""

    mappings = copy["warnings"]
    assert isinstance(mappings, dict)
    for keyword, summary in mappings.items():
        if keyword.casefold() in warning.casefold():
            return summary
    return str(copy["warning_fallback"])


def _style_sheet(worksheet: object, widths: list[int]) -> None:
    header_fill = PatternFill("solid", fgColor="111111")
    header_font = Font(color="FFFFFF", bold=True)
    for cell in worksheet[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(vertical="center")
    worksheet.freeze_panes = "A2"
    worksheet.auto_filter.ref = worksheet.dimensions
    for index, width in enumerate(widths, 1):
        worksheet.column_dimensions[get_column_letter(index)].width = width
    for row in worksheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)


def _safe_replacement(candidate, masking: MaskingSettings | None, language: str) -> str:
    if candidate.mask_mode == "partial":
        # Never include a retained suffix or prefix in an audit workbook.
        return "[PARTIAL]"
    if candidate.mask_mode == "label":
        return masking_value(candidate.original_value, candidate.category, "label", masking)
    if candidate.mask_mode == "full":
        # Do not echo arbitrarily long settings here; the rule is in the same row.
        preview = masking_value(candidate.original_value, candidate.category, "full", masking)
        return preview[:32] + ("…" if len(preview) > 32 else "")
    return "[UNKNOWN]"


def write_audit_report(
    batch: BatchScan,
    export_result: BatchExportResult,
    output_path: Path,
    masking: MaskingSettings | None = None,
    language: str = "en",
) -> Path:
    language = _language(language)
    copy = _COPY[language]
    sheets = copy["sheets"]
    categories = CATEGORY_NAMES_BY_LANGUAGE[language]
    tiers = copy["tiers"]
    statuses = copy["statuses"]
    decisions = copy["decisions"]
    modes = copy["modes"]
    kinds = copy["kinds"]
    stages = copy["stages"]
    assert all(
        isinstance(item, dict)
        for item in (sheets, tiers, statuses, decisions, modes, kinds, stages)
    )

    workbook = Workbook()
    summary = workbook.active
    summary.title = sheets["summary"]
    summary.append(list(copy["metric_value"]))

    candidates = batch.candidates
    approved = [candidate for candidate in candidates if candidate.approved]
    pending = [
        candidate
        for candidate in candidates
        if not candidate.approved and candidate.status == "needs_review"
    ]
    export_by_file = {result.file_id: result for result in export_result.files}
    tier_counts = {
        tier: sum(candidate.tier == tier for candidate in candidates)
        for tier in ("high", "medium", "low")
    }
    nlp_statuses = copy["nlp_statuses"]
    assert isinstance(nlp_statuses, dict)
    values = (
        batch.batch_id,
        datetime.now().astimezone().isoformat(timespec="seconds"),
        len(batch.files),
        len(candidates),
        len(approved),
        len(pending),
        len(candidates) - len(approved) - len(pending),
        tier_counts["high"],
        tier_counts["medium"],
        tier_counts["low"],
        nlp_statuses.get(batch.nlp_status, batch.nlp_status),
        batch.nlp_model or copy["not_used"],
        export_result.verified_count,
        export_result.exported_count,
        export_result.failed_count,
        batch.warning_count + export_result.warning_count,
    )
    for label, value in zip(copy["summary_labels"], values):
        summary.append([label, value])
    _style_sheet(summary, [34, 58])

    files_sheet = workbook.create_sheet(sheets["files"])
    files_sheet.append(list(copy["files_headers"]))
    for file_result in batch.files:
        file_candidates = file_result.candidates
        file_approved = [
            candidate for candidate in file_candidates if candidate.approved
        ]
        exported = export_by_file.get(file_result.file_id)
        safe_name = f"{file_result.file_id}{file_result.path.suffix.lower()}"
        status_key = exported.status if exported else "not_exported"
        files_sheet.append(
            [
                file_result.file_id,
                kinds.get(file_result.file_kind, file_result.file_kind),
                safe_name,
                len(file_candidates),
                len(file_approved),
                exported.verified_count if exported else 0,
                statuses.get(status_key, status_key),
                exported.output_path.name if exported and exported.output_path else "",
                exported.error_code if exported else "",
            ]
        )
    _style_sheet(files_sheet, [12, 12, 18, 12, 12, 12, 18, 52, 26])

    candidates_sheet = workbook.create_sheet(sheets["candidates"])
    candidates_sheet.append(list(copy["candidate_headers"]))
    for candidate in candidates:
        decision = (
            "approved"
            if candidate.approved
            else "pending_review" if candidate.status == "needs_review" else "rejected"
        )
        evidence = " | ".join(dict.fromkeys(candidate.evidence or (candidate.rule_id,)))
        candidates_sheet.append(
            [
                candidate.candidate_id,
                candidate.file_id,
                kinds.get(candidate.file_kind, candidate.file_kind),
                _safe_location(candidate, str(copy["location_withheld"])),
                categories.get(candidate.category, candidate.category),
                tiers.get(candidate.tier, candidate.tier),
                round(candidate.confidence, 3)
                if candidate.confidence is not None
                else "",
                evidence,
                modes.get(candidate.mask_mode, candidate.mask_mode),
                _safe_replacement(candidate, masking, language),
                decisions.get(decision, decision),
                statuses.get(candidate.status, candidate.status),
            ]
        )
    _style_sheet(candidates_sheet, [15, 10, 11, 35, 16, 31, 11, 38, 14, 20, 16, 15])

    warnings_sheet = workbook.create_sheet(sheets["warnings"])
    warnings_sheet.append(list(copy["warning_headers"]))
    for file_result in batch.files:
        for warning in file_result.warnings:
            warnings_sheet.append(
                [
                    file_result.file_id,
                    stages["scan"],
                    _warning_summary(warning, copy),
                ]
            )
    for result in export_result.files:
        for warning in result.warnings:
            warnings_sheet.append(
                [
                    result.file_id,
                    stages["export"],
                    _warning_summary(warning, copy),
                ]
            )
    _style_sheet(warnings_sheet, [12, 12, 100])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output_path)
    workbook.close()
    return output_path
