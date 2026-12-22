"""Persistent application settings stored outside the project directory."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import tempfile

from .models import (
    ALL_CATEGORIES,
    DEFAULT_LABEL_CONTENTS,
    FullMaskSettings,
    LabelMaskSettings,
    MaskingSettings,
    PartialMaskSettings,
    validate_masking_settings,
)


SETTINGS_ENV = "PRIVACYSHIELD_SETTINGS_PATH"


def default_settings_path() -> Path:
    override = os.environ.get(SETTINGS_ENV)
    if override:
        return Path(override).expanduser()
    return Path.home() / "PrivacyShield" / "settings.json"


def default_output_dir() -> Path:
    return Path.home() / "PrivacyShield" / "outputs"


def default_app_settings() -> "AppSettings":
    return AppSettings()


@dataclass(slots=True)
class AppSettings:
    language: str = "en"
    output_dir: Path = field(default_factory=default_output_dir)
    masking: MaskingSettings = field(default_factory=MaskingSettings)
    github_url: str = ""


def _int(value: object, default: int, *, low: int = 0, high: int = 128) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return min(high, max(low, number))


def _text(value: object, default: str, max_length: int = 64) -> str:
    if not isinstance(value, str):
        return default
    cleaned = value.strip()
    if not cleaned or len(cleaned) > max_length or any(ord(ch) < 32 for ch in cleaned):
        return default
    return cleaned


def _partial_from_dict(category: str, raw: object) -> PartialMaskSettings:
    defaults = PartialMaskSettings()
    if not isinstance(raw, dict):
        return defaults
    mode = raw.get("keep_mode", defaults.keep_mode)
    if mode not in {"end", "start", "both", "middle"}:
        mode = defaults.keep_mode
    return PartialMaskSettings(
        symbol=_text(raw.get("symbol"), defaults.symbol, 8),
        mask_length=_int(raw.get("mask_length"), defaults.mask_length, low=1),
        match_hidden_length=bool(
            raw.get("match_hidden_length", defaults.match_hidden_length)
        ),
        keep_mode=mode,
        keep_count=_int(raw.get("keep_count"), defaults.keep_count),
        keep_left=_int(raw.get("keep_left"), defaults.keep_left),
        keep_right=_int(raw.get("keep_right"), defaults.keep_right),
        middle_skip=_int(raw.get("middle_skip"), defaults.middle_skip),
        middle_length=_int(raw.get("middle_length"), defaults.middle_length),
    )


def _masking_from_dict(raw: object) -> MaskingSettings:
    defaults = MaskingSettings()
    if not isinstance(raw, dict):
        return defaults

    full_raw = raw.get("full") if isinstance(raw.get("full"), dict) else {}
    full = FullMaskSettings(
        symbol=_text(full_raw.get("symbol"), defaults.full.symbol, 8),
        fixed_length=_int(
            full_raw.get("fixed_length"), defaults.full.fixed_length, low=1
        ),
        match_original_length=bool(
            full_raw.get("match_original_length", defaults.full.match_original_length)
        ),
    )

    label_raw = raw.get("label") if isinstance(raw.get("label"), dict) else {}
    contents_input = (
        label_raw.get("contents") if isinstance(label_raw.get("contents"), dict) else {}
    )
    contents = {}
    for category in ALL_CATEGORIES:
        default = DEFAULT_LABEL_CONTENTS[category]
        contents[category] = _text(
            contents_input.get(category), default, max_length=64
        )
    label = LabelMaskSettings(
        open_bracket=(
            str(label_raw.get("open_bracket", defaults.label.open_bracket))[:8]
            if isinstance(label_raw.get("open_bracket", "["), str)
            else "["
        ),
        close_bracket=(
            str(label_raw.get("close_bracket", defaults.label.close_bracket))[:8]
            if isinstance(label_raw.get("close_bracket", "]"), str)
            else "]"
        ),
        contents=contents,
    )
    # Brackets may intentionally be empty, but control characters are rejected.
    if any(ord(ch) < 32 for ch in label.open_bracket + label.close_bracket):
        label.open_bracket, label.close_bracket = "[", "]"

    partial_raw = raw.get("partial") if isinstance(raw.get("partial"), dict) else {}
    partial = {
        category: _partial_from_dict(category, partial_raw.get(category))
        for category in ALL_CATEGORIES
    }
    return validate_masking_settings(
        MaskingSettings(full=full, label=label, partial=partial)
    )


def settings_from_dict(raw: object) -> AppSettings:
    defaults = AppSettings()
    if not isinstance(raw, dict):
        return defaults
    language = raw.get("language", "en")
    if language not in {"en", "zh"}:
        language = "en"
    output_value = raw.get("output_dir")
    try:
        output_dir = (
            Path(output_value).expanduser()
            if isinstance(output_value, str) and output_value.strip()
            else defaults.output_dir
        )
    except (OSError, RuntimeError, ValueError):
        output_dir = defaults.output_dir
    github = raw.get("github_url", "")
    return AppSettings(
        language=language,
        output_dir=output_dir,
        masking=_masking_from_dict(raw.get("masking")),
        github_url=github.strip() if isinstance(github, str) else "",
    )


def load_settings(path: Path | None = None) -> AppSettings:
    target = Path(path) if path is not None else default_settings_path()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return default_app_settings()
    return settings_from_dict(raw)


def save_settings(settings: AppSettings, path: Path | None = None) -> Path:
    target = Path(path) if path is not None else default_settings_path()
    if settings.language not in {"en", "zh"}:
        raise ValueError("Language must be 'en' or 'zh'.")
    if not isinstance(settings.output_dir, Path):
        settings.output_dir = Path(settings.output_dir).expanduser()
    validate_masking_settings(settings.masking)
    payload = {
        "version": 1,
        "language": settings.language,
        "output_dir": str(settings.output_dir),
        "github_url": settings.github_url,
        "masking": {
            "full": {
                "symbol": settings.masking.full.symbol,
                "fixed_length": settings.masking.full.fixed_length,
                "match_original_length": settings.masking.full.match_original_length,
            },
            "label": {
                "open_bracket": settings.masking.label.open_bracket,
                "close_bracket": settings.masking.label.close_bracket,
                "contents": dict(settings.masking.label.contents),
            },
            "partial": {
                category: {
                    "symbol": rule.symbol,
                    "mask_length": rule.mask_length,
                    "match_hidden_length": rule.match_hidden_length,
                    "keep_mode": rule.keep_mode,
                    "keep_count": rule.keep_count,
                    "keep_left": rule.keep_left,
                    "keep_right": rule.keep_right,
                    "middle_skip": rule.middle_skip,
                    "middle_length": rule.middle_length,
                }
                for category, rule in settings.masking.partial.items()
            },
        },
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    temp_name = ""
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=target.parent,
            prefix=".settings-",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_name = handle.name
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
        temp_name = ""
    finally:
        if temp_name:
            Path(temp_name).unlink(missing_ok=True)
    return target
