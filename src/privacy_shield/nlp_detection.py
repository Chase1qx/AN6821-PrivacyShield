"""Offline English PII recognition with bundled Hugging Face model scores.

The model is loaded only from ``models/`` and never downloads at runtime.
Long inputs are split into overlapping 512-token windows, token probabilities
are reduced to word-level predictions, and spans are mapped back to the
original character offsets. No document text is logged or sent over a network.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import importlib.util
import os
from pathlib import Path
import re
import threading

from .models import tier_for_confidence


MODEL_NAME = "deberta-v3-base_finetuned_ai4privacy_v2"
MODEL_ID = "Isotonic/deberta-v3-base_finetuned_ai4privacy_v2"
MODEL_VERSION = "ai4privacy-v2"
MODEL_PATH = Path(__file__).resolve().parents[2] / "models" / MODEL_NAME
MAX_TEXT_LENGTH = 250_000
MAX_TOKENS = 512
STRIDE = 96
NLP_MIN_CONFIDENCE = 0.30
_LOCK = threading.RLock()


class NlpUnavailable(RuntimeError):
    """A controlled diagnostic that never includes document text."""


@dataclass(frozen=True, slots=True)
class EntitySpan:
    start: int
    end: int
    value: str
    label: str
    category: str
    confidence: float

    @property
    def tier(self) -> str:
        return tier_for_confidence(self.confidence)


@dataclass(frozen=True, slots=True)
class PersonSpan:
    """Compatibility view for callers interested only in names."""

    start: int
    end: int
    value: str
    confidence: float = 0.0
    label: str = "FIRSTNAME+LASTNAME"


@dataclass(frozen=True, slots=True)
class _WordPrediction:
    start: int
    end: int
    category: str
    label: str
    confidence: float


# AI4Privacy v2 has 54 fine-grained classes. Only the requested categories
# enter the review flow: names, postal addresses and organizations.
NAME_LABELS = {"FIRSTNAME", "LASTNAME", "MIDDLENAME", "PREFIX"}
ADDRESS_LABELS = {
    "STREET",
    "CITY",
    "STATE",
    "COUNTY",
    "BUILDINGNUMBER",
    "ZIPCODE",
    "SECONDARYADDRESS",
}
ORG_LABELS = {"COMPANYNAME"}
LABEL_CATEGORIES = {
    **{label: "name" for label in NAME_LABELS},
    **{label: "address" for label in ADDRESS_LABELS},
    **{label: "org" for label in ORG_LABELS},
}
_EDGE_PUNCTUATION = " \t\r\n.,;:()[]{}<>\"'"
_BRIDGE = {
    "name": re.compile(r"^[\s'\-]*$"),
    "address": re.compile(r"^[\s,;\-]*$"),
    "org": re.compile(r"^[\s&\-']*$"),
}


def availability_message() -> str:
    if importlib.util.find_spec("torch") is None or importlib.util.find_spec("transformers") is None:
        return "Not installed. Install requirements.txt to enable local NLP detection."
    required = ("config.json", "model.safetensors", "tokenizer.json", "spm.model")
    if not all((MODEL_PATH / name).is_file() for name in required):
        return "Bundled Hugging Face model is missing. Restore the models directory from this release."
    return "Available locally. NLP suggestions show model confidence and require approval."


@lru_cache(maxsize=1)
def _load_pipeline():
    try:
        import torch
        from transformers import AutoModelForTokenClassification, AutoTokenizer
    except ImportError as exc:
        raise NlpUnavailable("Required NLP dependencies are not installed. Install requirements.txt.") from exc
    except Exception as exc:
        raise NlpUnavailable("The local NLP runtime could not start. Check requirements.txt.") from exc
    required = ("config.json", "model.safetensors", "tokenizer.json", "spm.model")
    if not all((MODEL_PATH / name).is_file() for name in required):
        raise NlpUnavailable("Bundled Hugging Face model is missing. Restore the models directory.")
    try:
        # Documents never leave this process; local_files_only also blocks Hub
        # lookups if a teammate runs the app without internet access.
        tokenizer = AutoTokenizer.from_pretrained(
            MODEL_PATH, local_files_only=True, use_fast=True
        )
        model = AutoModelForTokenClassification.from_pretrained(
            MODEL_PATH, local_files_only=True
        )
        model.eval()
        torch.set_num_threads(max(1, min(8, os.cpu_count() or 1)))
        labels = {int(key): value for key, value in model.config.id2label.items()}
        missing = {label.removeprefix("B-").removeprefix("I-") for label in labels.values()}
        if not {"FIRSTNAME", "STREET", "COMPANYNAME"}.issubset(missing):
            raise ValueError("Unexpected model label schema")
        return torch, tokenizer, model, labels
    except Exception as exc:
        raise NlpUnavailable("The bundled Hugging Face model could not be loaded. Check the models directory.") from exc


def ensure_available() -> str:
    with _LOCK:
        _load_pipeline()
    return f"{MODEL_NAME} ({MODEL_VERSION}, local)"


def _trimmed_span(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and text[start] in _EDGE_PUNCTUATION:
        start += 1
    while end > start and text[end - 1] in _EDGE_PUNCTUATION:
        end -= 1
    return start, end


def _word_predictions(
    text: str,
    input_ids: list[int],
    offsets: list[tuple[int, int]],
    word_ids: list[int | None],
    predicted_labels: list[int],
    predicted_probabilities: list[float],
) -> list[_WordPrediction]:
    predictions: list[_WordPrediction] = []
    index = 0
    while index < len(input_ids):
        word_id = word_ids[index]
        if word_id is None or offsets[index][0] == offsets[index][1]:
            index += 1
            continue
        group_start = index
        start = offsets[index][0]
        end = offsets[index][1]
        index += 1
        while index < len(input_ids) and word_ids[index] == word_id:
            token_start, token_end = offsets[index]
            if token_end > token_start:
                start = min(start, token_start)
                end = max(end, token_end)
            index += 1
        start, end = _trimmed_span(text, start, end)
        if start >= end:
            continue
        raw_label = predicted_labels[group_start]
        probability = predicted_probabilities[group_start]
        label = raw_label[2:] if raw_label[:2] in {"B-", "I-"} else raw_label
        category = LABEL_CATEGORIES.get(label)
        if category and probability >= NLP_MIN_CONFIDENCE:
            predictions.append(
                _WordPrediction(start, end, category, label, probability)
            )
    return predictions


def _merge_words(text: str, words: list[_WordPrediction]) -> list[EntitySpan]:
    if not words:
        return []
    ordered = sorted(words, key=lambda word: (word.start, word.end))
    spans: list[EntitySpan] = []

    def flush(group: list[_WordPrediction]) -> None:
        if not group:
            return
        start, end = group[0].start, group[-1].end
        value = text[start:end]
        labels = list(dict.fromkeys(word.label for word in group))
        spans.append(
            EntitySpan(
                start=start,
                end=end,
                value=value,
                label="+".join(labels),
                category=group[0].category,
                # The weakest word controls the confidence of the whole span.
                confidence=min(word.confidence for word in group),
            )
        )

    group: list[_WordPrediction] = []
    for word in ordered:
        if not group:
            group = [word]
            continue
        previous = group[-1]
        gap = text[previous.end : word.start]
        same_entity = (
            word.category == previous.category
            and word.start >= previous.end
            and bool(_BRIDGE[word.category].fullmatch(gap))
        )
        if same_entity:
            group.append(word)
        else:
            flush(group)
            group = [word]
    flush(group)
    return spans


def find_entities(text: str) -> list[EntitySpan]:
    """Return English name, address and organization spans with confidence."""

    if (
        len(text) > MAX_TEXT_LENGTH
        or len(text.strip()) < 2
        or not any(character.isalpha() for character in text)
    ):
        return []
    with _LOCK:
        torch, tokenizer, model, labels = _load_pipeline()
        try:
            encoded = tokenizer(
                text,
                return_offsets_mapping=True,
                return_overflowing_tokens=True,
                max_length=MAX_TOKENS,
                stride=STRIDE,
                truncation=True,
                padding=False,
            )
            best_words: dict[tuple[int, int], _WordPrediction] = {}
            for chunk_index, input_ids in enumerate(encoded["input_ids"]):
                attention = [1] * len(input_ids)
                with torch.inference_mode():
                    logits = model(
                        input_ids=torch.tensor([input_ids], dtype=torch.long),
                        attention_mask=torch.tensor([attention], dtype=torch.long),
                    ).logits[0]
                probabilities, predicted = torch.softmax(logits, dim=-1).max(dim=-1)
                words = _word_predictions(
                    text,
                    input_ids,
                    [tuple(pair) for pair in encoded["offset_mapping"][chunk_index]],
                    encoded.word_ids(chunk_index),
                    [labels[int(value)] for value in predicted.tolist()],
                    probabilities.tolist(),
                )
                for word in words:
                    key = (word.start, word.end)
                    existing = best_words.get(key)
                    if existing is None or word.confidence > existing.confidence:
                        best_words[key] = word
            return [
                span
                for span in _merge_words(text, list(best_words.values()))
                if 0 <= span.start < span.end <= len(text)
                and text[span.start : span.end] == span.value
            ]
        except NlpUnavailable:
            raise
        except Exception as exc:
            raise NlpUnavailable(
                "Local NLP inference failed. The affected file will be rescanned using rules only."
            ) from exc


def find_people(text: str) -> list[PersonSpan]:
    """Compatibility wrapper returning only name entities."""

    return [
        PersonSpan(
            span.start,
            span.end,
            span.value,
            confidence=span.confidence,
            label=span.label,
        )
        for span in find_entities(text)
        if span.category == "name"
    ]
