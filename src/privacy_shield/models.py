"""Shared data structures, masking rules and settings for PrivacyShield."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


DEFAULT_LABEL_CONTENTS = {
    "name": "NAME",
    "email": "EMAIL",
    "phone": "PHONE",
    "salary": "SALARY",
    "personal_id": "PERSONAL_ID",
    "dob": "DOB",
    "address": "ADDRESS",
    "org": "ORG",
}


class MaskingLabels:
    """Default label text, retained for callers of older PrivacyShield APIs."""

    NAME = "[NAME]"
    EMAIL = "[EMAIL]"
    PHONE = "[PHONE]"
    SALARY = "[SALARY]"
    PERSONAL_ID = "[PERSONAL_ID]"
    DOB = "[DOB]"
    ADDRESS = "[ADDRESS]"
    ORG = "[ORG]"


MASK_MODES = ("full", "label", "partial")
CONFIDENCE_TIERS = ("high", "medium", "low")
PARTIAL_KEEP_MODES = ("end", "start", "both", "middle")

CORE_CATEGORIES = ("name", "email", "phone", "salary", "personal_id")
ALL_CATEGORIES = (*CORE_CATEGORIES, "dob", "address", "org")
NLP_CATEGORIES = ("name", "address", "org")

CATEGORY_LABELS = {key: f"[{value}]" for key, value in DEFAULT_LABEL_CONTENTS.items()}
CATEGORY_NAMES_EN = {
    "name": "Name",
    "email": "Email",
    "phone": "Phone",
    "salary": "Salary",
    "personal_id": "Personal ID",
    "dob": "Date of birth",
    "address": "Address",
    "org": "Organization",
}
CATEGORY_NAMES_ZH = {
    "name": "姓名",
    "email": "邮箱",
    "phone": "电话",
    "salary": "薪资",
    "personal_id": "个人编号",
    "dob": "出生日期",
    "address": "地址",
    "org": "机构名称",
}
CATEGORY_NAMES = CATEGORY_NAMES_EN
CATEGORY_NAMES_BY_LANGUAGE = {"en": CATEGORY_NAMES_EN, "zh": CATEGORY_NAMES_ZH}


@dataclass(slots=True)
class FullMaskSettings:
    """Replace a value with a repeated symbol of fixed or original length."""

    symbol: str = "*"
    fixed_length: int = 4
    match_original_length: bool = False

    def render(self, original_value: str) -> str:
        length = (
            max(1, len(original_value.strip()))
            if self.match_original_length
            else self.fixed_length
        )
        return self.symbol * length


@dataclass(slots=True)
class LabelMaskSettings:
    """Wrap per-category content in configurable opening and closing brackets."""

    open_bracket: str = "["
    close_bracket: str = "]"
    contents: dict[str, str] = field(
        default_factory=lambda: dict(DEFAULT_LABEL_CONTENTS)
    )

    def render(self, category: str) -> str:
        return f"{self.open_bracket}{self.contents[category]}{self.close_bracket}"


@dataclass(slots=True)
class PartialMaskSettings:
    """Reveal selected ends or a middle slice; mask every other character run.

    ``end`` keeps the last N characters, ``start`` keeps the first N, ``both``
    keeps a prefix and suffix, and ``middle`` keeps a configurable slice in the
    middle. Mask runs use either a fixed length or the number of hidden chars.
    """

    symbol: str = "*"
    mask_length: int = 4
    match_hidden_length: bool = False
    keep_mode: str = "end"
    keep_count: int = 4
    keep_left: int = 2
    keep_right: int = 4
    middle_skip: int = 2
    middle_length: int = 4

    def render(self, original_value: str) -> str:
        value = original_value.strip()
        length = len(value)
        if length <= 1:
            return self.symbol * (length if self.match_hidden_length else self.mask_length)

        intervals: list[tuple[int, int]] = []
        if self.keep_mode == "end":
            keep = max(0, self.keep_right)
            if 0 < keep < length:
                intervals.append((length - keep, length))
        elif self.keep_mode == "start":
            keep = max(0, self.keep_left)
            if 0 < keep < length:
                intervals.append((0, keep))
        elif self.keep_mode == "both":
            left, right = max(0, self.keep_left), max(0, self.keep_right)
            if 0 < left + right < length:
                if left:
                    intervals.append((0, left))
                if right:
                    intervals.append((length - right, length))
        elif self.keep_mode == "middle":
            skip = min(max(0, self.middle_skip), length - 1)
            shown = min(max(0, self.middle_length), length - skip)
            if skip + shown >= length and skip == 0:
                shown = length - 1
            if shown:
                intervals.append((skip, min(length, skip + shown)))

        if not intervals:
            return self.symbol * (length if self.match_hidden_length else self.mask_length)

        def mask_run(hidden_count: int) -> str:
            if hidden_count <= 0:
                return ""
            count = hidden_count if self.match_hidden_length else self.mask_length
            return self.symbol * count

        output: list[str] = []
        cursor = 0
        for start, end in intervals:
            output.append(mask_run(start - cursor))
            output.append(value[start:end])
            cursor = end
        output.append(mask_run(length - cursor))
        return "".join(output)


@dataclass(slots=True)
class MaskingSettings:
    full: FullMaskSettings = field(default_factory=FullMaskSettings)
    label: LabelMaskSettings = field(default_factory=LabelMaskSettings)
    partial: dict[str, PartialMaskSettings] = field(
        default_factory=lambda: {
            category: PartialMaskSettings() for category in ALL_CATEGORIES
        }
    )

    def render(self, original_value: str, category: str, mode: str) -> str:
        if mode == "full":
            return self.full.render(original_value)
        if mode == "label":
            return self.label.render(category)
        if mode == "partial":
            return self.partial[category].render(original_value)
        raise ValueError(f"Unknown masking mode: {mode}")


def default_masking_settings() -> MaskingSettings:
    return MaskingSettings()


def _clean_text(value: object, *, name: str, max_length: int, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be text.")
    cleaned = value.strip()
    if text_has_control_characters(cleaned):
        raise ValueError(f"{name} contains control characters.")
    if not allow_empty and not cleaned:
        raise ValueError(f"{name} cannot be empty.")
    if len(cleaned) > max_length:
        raise ValueError(f"{name} must contain at most {max_length} characters.")
    return cleaned


def text_has_control_characters(value: str) -> bool:
    return any(ord(character) < 32 or ord(character) == 127 for character in value)


def validate_masking_settings(settings: MaskingSettings) -> MaskingSettings:
    """Validate user-edited settings before preview or export."""

    full = settings.full
    full.symbol = _clean_text(full.symbol, name="Full mask symbol", max_length=8)
    if not 1 <= int(full.fixed_length) <= 128:
        raise ValueError("Full fixed length must be between 1 and 128.")
    full.fixed_length = int(full.fixed_length)
    full.match_original_length = bool(full.match_original_length)

    label = settings.label
    label.open_bracket = _clean_text(
        label.open_bracket, name="Label opening bracket", max_length=8, allow_empty=True
    )
    label.close_bracket = _clean_text(
        label.close_bracket, name="Label closing bracket", max_length=8, allow_empty=True
    )
    for category in ALL_CATEGORIES:
        content = _clean_text(
            label.contents.get(category, ""),
            name=f"Label content for {category}",
            max_length=64,
        )
        label.contents[category] = content

    for category in ALL_CATEGORIES:
        rule = settings.partial.setdefault(category, PartialMaskSettings())
        rule.symbol = _clean_text(rule.symbol, name="Partial mask symbol", max_length=8)
        if rule.keep_mode not in PARTIAL_KEEP_MODES:
            raise ValueError("Unknown Partial reveal mode.")
        for field_name in (
            "mask_length",
            "keep_count",
            "keep_left",
            "keep_right",
            "middle_skip",
            "middle_length",
        ):
            value = int(getattr(rule, field_name))
            if not 0 <= value <= 128:
                raise ValueError(f"Partial {field_name} must be between 0 and 128.")
            setattr(rule, field_name, value)
        if not 1 <= rule.mask_length <= 128:
            raise ValueError("Partial mask length must be between 1 and 128.")
        rule.match_hidden_length = bool(rule.match_hidden_length)
    return settings


def masking_value(
    original_value: str,
    category: str,
    mode: str,
    settings: MaskingSettings | None = None,
) -> str:
    """Return the configured replacement for one value."""

    return (settings or default_masking_settings()).render(
        original_value, category, mode
    )


def tier_for_confidence(confidence: float) -> str:
    """Map a model score to the product's three review levels."""

    if confidence >= 0.85:
        return "high"
    if confidence >= 0.60:
        return "medium"
    return "low"


HEADER_ALIASES = {
    "name": {
        "name",
        "employee name",
        "full name",
        "staff name",
        "contact name",
        "\u59d3\u540d",
        "\u5458\u5de5\u59d3\u540d",
        "\u8054\u7cfb\u4eba",
    },
    "email": {
        "email",
        "email address",
        "work email",
        "personal email",
        "\u90ae\u7bb1",
        "\u7535\u5b50\u90ae\u7bb1",
        "\u90ae\u4ef6\u5730\u5740",
    },
    "phone": {
        "phone",
        "phone number",
        "mobile",
        "mobile number",
        "contact number",
        "telephone",
        "tel",
        "\u7535\u8bdd",
        "\u624b\u673a",
        "\u8054\u7cfb\u7535\u8bdd",
    },
    "salary": {
        "salary",
        "monthly salary",
        "basic salary",
        "basic pay",
        "pay",
        "gross pay",
        "\u85aa\u8d44",
        "\u6708\u85aa",
        "\u5de5\u8d44",
    },
    "personal_id": {
        "personal id",
        "employee id",
        "staff id",
        "id number",
        "nric",
        "fin",
        "\u4e2a\u4eba\u7f16\u53f7",
        "\u5458\u5de5\u7f16\u53f7",
        "\u8bc1\u4ef6\u53f7\u7801",
    },
    "dob": {
        "dob",
        "date of birth",
        "birth date",
        "birthday",
        "birthday date",
        "\u751f\u65e5",
        "\u51fa\u751f\u65e5\u671f",
    },
    "address": {
        "address",
        "home address",
        "residential address",
        "mailing address",
        "contact address",
        "\u4f4f\u5740",
        "\u5730\u5740",
        "\u8054\u7cfb\u5730\u5740",
    },
    "org": {
        "organization",
        "organisation",
        "company",
        "company name",
        "employer",
        "\u673a\u6784\u540d\u79f0",
        "\u516c\u53f8\u540d\u79f0",
        "\u7ec4\u7ec7\u540d\u79f0",
    },
}

DEFAULT_PERSONAL_ID_PATTERN = r"\bTEST-ID-\d{3,}\b"


@dataclass(slots=True)
class DetectionConfig:
    """User-selected discovery rules for one scan."""

    enabled_categories: set[str] = field(default_factory=lambda: set(CORE_CATEGORIES))
    reference_names: tuple[str, ...] = ()
    personal_id_pattern: str = DEFAULT_PERSONAL_ID_PATTERN
    header_scan_rows: int = 100
    use_nlp: bool = False

    def normalized_names(self) -> tuple[str, ...]:
        names = (name.strip() for name in self.reference_names)
        return tuple(sorted({name for name in names if name}, key=len, reverse=True))


@dataclass(slots=True)
class Candidate:
    """One reviewable sensitive value. Raw values stay in memory only."""

    file_path: Path
    file_kind: str
    location: str
    category: str
    original_value: str
    start: int
    end: int
    source_text: str
    rule_id: str
    candidate_id: str = ""
    file_id: str = ""
    whole_value: bool = False
    approved: bool = True
    status: str = "pending"
    mask_mode: str = "label"
    safe_location: str = ""
    confidence: float | None = None
    tier: str = "high"
    evidence: tuple[str, ...] = ()
    nlp_only: bool = False

    def masked_value(self, settings: MaskingSettings | None = None) -> str:
        return masking_value(
            self.original_value, self.category, self.mask_mode, settings
        )


@dataclass(slots=True)
class ProcessorScan:
    candidates: list[Candidate] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    nlp_blocks: int = 0


@dataclass(slots=True)
class FileScanResult:
    file_id: str
    path: Path
    file_kind: str
    candidates: list[Candidate]
    warnings: list[str]
    source_hash: str = ""
    status: str = "scanned"


@dataclass(slots=True)
class BatchScan:
    batch_id: str
    started_at: datetime
    files: list[FileScanResult]
    nlp_status: str = "disabled"
    nlp_model: str = ""

    @property
    def candidates(self) -> list[Candidate]:
        return [candidate for file in self.files for candidate in file.candidates]

    @property
    def warning_count(self) -> int:
        return sum(len(file.warnings) for file in self.files)


@dataclass(slots=True)
class FileExportResult:
    file_id: str
    source_path: Path
    output_path: Path | None
    approved_count: int
    verified_count: int
    warnings: list[str]
    status: str = "skipped"
    error_code: str = ""


@dataclass(slots=True)
class BatchExportResult:
    batch_id: str
    output_dir: Path
    audit_path: Path | None
    files: list[FileExportResult]
    kind: str = "final"

    @property
    def verified_count(self) -> int:
        return sum(result.verified_count for result in self.files)

    @property
    def warning_count(self) -> int:
        return sum(len(result.warnings) for result in self.files)

    @property
    def failed_count(self) -> int:
        return sum(result.status == "failed" for result in self.files)

    @property
    def exported_count(self) -> int:
        return sum(result.status == "exported" for result in self.files)
