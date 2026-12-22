"""Sensitive-value detection using rules and optional local English name NER."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from .models import HEADER_ALIASES, DetectionConfig


EMAIL_PATTERN = re.compile(
    r"(?<![\w.+-])[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}(?![\w-])",
    re.IGNORECASE,
)
PHONE_PATTERN = re.compile(r"(?<!\d)(?:\+65[\s-]?)?[3689]\d{3}[\s-]?\d{4}(?!\d)")
PHONE_CONTEXT = re.compile(
    r"\b(?:phone|mobile|telephone|tel|contact)\b|\u7535\u8bdd|\u624b\u673a|\u8054\u7cfb\u7535\u8bdd",
    re.IGNORECASE,
)

_LABEL_VALUE_PATTERNS = {
    "email": EMAIL_PATTERN.pattern,
    "name": r"[^\r\n,，;；]+",
    "salary": r"(?:(?:SGD|S\$)\s*)?[\d,]+(?:\.\d+)?",
    "personal_id": r"[^\r\n,，;；]+",
    "dob": (
        r"(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|"
        r"\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|"
        r"\d{1,2}\s+[A-Za-z]{3,9}\s+\d{2,4})"
    ),
    "address": r"[^\r\n;；]+",
    "org": r"[^\r\n,，;；]+",
}


def _alias_expression(category: str) -> str:
    aliases = sorted(HEADER_ALIASES[category], key=len, reverse=True)
    return "|".join(re.escape(alias) for alias in aliases)


LABEL_PATTERNS = {
    category: re.compile(
        rf"(?im)(?<!\w)(?:{_alias_expression(category)})"
        rf"\s*[:：]\s*(?P<value>{value_pattern})",
    )
    for category, value_pattern in _LABEL_VALUE_PATTERNS.items()
}


@dataclass(slots=True, frozen=True)
class DetectionHit:
    category: str
    start: int
    end: int
    value: str
    rule_id: str
    priority: int
    confidence: float | None = None
    tier: str = "high"
    evidence: tuple[str, ...] = ()
    is_nlp: bool = False


def normalize_header(value: object) -> str:
    text = str(value or "").casefold().strip()
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", text)


def category_for_header(value: object) -> str | None:
    normalized = normalize_header(value)
    if not normalized:
        return None
    for category, aliases in HEADER_ALIASES.items():
        if any(normalize_header(alias) == normalized for alias in aliases):
            return category
    return None


def _trimmed_range(text: str) -> tuple[int, int]:
    start = len(text) - len(text.lstrip())
    end = len(text.rstrip())
    return start, max(start, end)


def _matches_are_disjoint(
    start: int,
    end: int,
    accepted: list[DetectionHit],
) -> bool:
    return all(end <= item.start or start >= item.end for item in accepted)


def _resolve_overlaps(hits: list[DetectionHit]) -> list[DetectionHit]:
    ordered = sorted(
        hits,
        key=lambda item: (-item.priority, -(item.end - item.start), item.start),
    )
    accepted: list[DetectionHit] = []
    seen: set[tuple[int, int, str]] = set()
    for hit in ordered:
        identity = (hit.start, hit.end, hit.category)
        if identity in seen and not hit.is_nlp:
            continue
        overlaps = [
            index
            for index, item in enumerate(accepted)
            if hit.start < item.end and hit.end > item.start
        ]
        if overlaps:
            merged = False
            for index in overlaps:
                existing = accepted[index]
                # NLP corroboration strengthens an existing deterministic hit
                # instead of disappearing behind it.
                if (
                    existing.category == hit.category
                    and not existing.is_nlp
                    and hit.is_nlp
                ):
                    evidence = tuple(
                        dict.fromkeys(
                            (existing.rule_id, *existing.evidence, *hit.evidence)
                        )
                    )
                    accepted[index] = replace(
                        existing,
                        confidence=max(
                            value for value in (existing.confidence, hit.confidence) if value is not None
                        ),
                        evidence=evidence,
                    )
                    merged = True
            if merged:
                seen.add(identity)
                continue
            if not _matches_are_disjoint(hit.start, hit.end, accepted):
                continue
        seen.add(identity)
        accepted.append(hit)
    return sorted(accepted, key=lambda item: item.start)


def detect_text(
    text: str,
    config: DetectionConfig,
    *,
    context_category: str | None = None,
    allow_nlp: bool = True,
) -> list[DetectionHit]:
    """Find reviewable values in one cell or paragraph."""

    if not text or not text.strip():
        return []
    if context_category in config.enabled_categories:
        start, end = _trimmed_range(text)
        return [
            DetectionHit(
                category=context_category,
                start=start,
                end=end,
                value=text[start:end],
                rule_id="field-context",
                priority=100,
            )
        ]

    hits: list[DetectionHit] = []

    for category, pattern in LABEL_PATTERNS.items():
        if category not in config.enabled_categories:
            continue
        for match in pattern.finditer(text):
            value = match.group("value").strip()
            if not value:
                continue
            value_start, value_end = match.span("value")
            leading = len(match.group("value")) - len(match.group("value").lstrip())
            trailing = len(match.group("value")) - len(match.group("value").rstrip())
            hits.append(
                DetectionHit(
                    category=category,
                    start=value_start + leading,
                    end=value_end - trailing,
                    value=value,
                    rule_id=f"label-{category}",
                    # An explicit Email Address label is more specific than
                    # the generic Address suffix within that same label.
                    priority=95 if category == "email" else 90,
                )
            )

    if "email" in config.enabled_categories:
        for match in EMAIL_PATTERN.finditer(text):
            hits.append(
                DetectionHit(
                    category="email",
                    start=match.start(),
                    end=match.end(),
                    value=match.group(0),
                    rule_id="regex-email",
                    priority=70,
                )
            )

    if "personal_id" in config.enabled_categories:
        try:
            id_pattern = re.compile(config.personal_id_pattern, re.IGNORECASE)
        except re.error:
            id_pattern = None
        if id_pattern:
            for match in id_pattern.finditer(text):
                value = match.group(0)
                if value:
                    hits.append(
                        DetectionHit(
                            category="personal_id",
                            start=match.start(),
                            end=match.end(),
                            value=value,
                            rule_id="regex-personal-id",
                            priority=65,
                        )
                    )

    if "phone" in config.enabled_categories:
        phone_context = bool(PHONE_CONTEXT.search(text))
        for match in PHONE_PATTERN.finditer(text):
            value = match.group(0)
            if not value.startswith("+65") and not phone_context:
                continue
            hits.append(
                DetectionHit(
                    category="phone",
                    start=match.start(),
                    end=match.end(),
                    value=value,
                    rule_id="regex-phone",
                    priority=60,
                )
            )

    if "name" in config.enabled_categories:
        for name in config.normalized_names():
            # Latin names need word boundaries: Ann must not match Annual.
            left = r"(?<!\w)" if name[0].isascii() and name[0].isalnum() else ""
            right = r"(?!\w)" if name[-1].isascii() and name[-1].isalnum() else ""
            for match in re.finditer(
                left + re.escape(name) + right, text, re.IGNORECASE
            ):
                hits.append(
                    DetectionHit(
                        category="name",
                        start=match.start(),
                        end=match.end(),
                        value=match.group(0),
                        rule_id="reference-name",
                        priority=55,
                    )
                )

    if allow_nlp and config.use_nlp and config.enabled_categories.intersection(
        {"name", "address", "org"}
    ):
        from .nlp_detection import find_entities

        for span in find_entities(text):
            if span.category not in config.enabled_categories:
                continue
            hits.append(
                DetectionHit(
                    span.category,
                    span.start,
                    span.end,
                    span.value,
                    f"nlp-{span.category}",
                    40,
                    confidence=span.confidence,
                    tier=span.tier,
                    evidence=(f"nlp-{span.category}:{span.label}:{span.confidence:.3f}",),
                    is_nlp=True,
                )
            )

    return _resolve_overlaps(hits)
