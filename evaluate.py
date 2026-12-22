"""A small Office-file comparison: rules only versus rules plus local NLP.

Intended for synthetic generator data. All suggestions are explicitly approved
with label masking in both runs; normal GUI review behavior is unchanged.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
import re
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from docx import Document
from openpyxl import load_workbook
from privacy_shield.models import ALL_CATEGORIES, DetectionConfig
from privacy_shield.service import PrivacyShieldService

# Reference policy, deliberately independent of the application's masking code.
MASKS = {
    "name": "[NAME]",
    "email": "[EMAIL]",
    "phone": "[PHONE]",
    "salary": "[SALARY]",
    "personal_id": "[PERSONAL_ID]",
    "dob": "[DOB]",
    "address": "[ADDRESS]",
    "org": "[ORG]",
}


def read_texts(path):
    """Read ordinary cells/paragraphs/tables without using export verification."""
    if path.suffix.lower() == ".xlsx":
        book = load_workbook(path, data_only=False)
        try:
            return {
                f"{sheet.title}!{cell.coordinate}": str(cell.value)
                for sheet in book
                for row in sheet
                for cell in row
                if cell.value is not None
            }
        finally:
            book.close()
    doc = Document(path)
    result = {f"Body / P{i:04d}": p.text for i, p in enumerate(doc.paragraphs, 1)}
    for ti, table in enumerate(doc.tables, 1):
        for ri, row in enumerate(table.rows, 1):
            for ci, cell in enumerate(row.cells, 1):
                for pi, paragraph in enumerate(cell.paragraphs, 1):
                    result[f"Table {ti} / R{ri}C{ci} / P{pi}"] = paragraph.text
    return result


def load_truth(folder, originals):
    with (folder / "ground_truth.csv").open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = {
            "file_name",
            "location",
            "category",
            "expected_value",
            "expected_replacement",
            "start",
            "end",
        }
        if not required.issubset(reader.fieldnames or []):
            raise ValueError(
                "Regenerate samples with the current generator; ground truth must include character offsets."
            )
        rows = list(reader)
    answers = {}
    for number, row in enumerate(rows, 2):
        filename = row["file_name"]
        if Path(filename).name != filename or filename not in originals:
            raise ValueError(f"Invalid ground-truth filename at CSV row {number}.")
        start, end = int(row["start"]), int(row["end"])
        text = originals[filename].get(row["location"], "")
        if (
            not 0 <= start < end <= len(text)
            or text[start:end] != row["expected_value"]
        ):
            raise ValueError(
                f"Ground truth does not match source text at CSV row {number}."
            )
        key = (
            filename,
            row["location"],
            row["category"],
            start,
            end,
            row["expected_value"],
        )
        if key in answers:
            raise ValueError(f"Duplicate ground-truth span at CSV row {number}.")
        answers[key] = row["expected_replacement"]
    return answers


def candidate_key(candidate):
    return (
        candidate.file_path.name,
        candidate.location,
        candidate.category,
        candidate.start,
        candidate.end,
        candidate.original_value,
    )


def check_masks(batch, exported, originals, answers):
    """Reopen actual copies and check expected edits, ignoring verified_count."""
    outputs = {result.file_id: result.output_path for result in exported.files}
    actual, grouped = {}, defaultdict(list)
    for candidate in batch.candidates:
        if candidate.approved:
            grouped[
                (candidate.file_id, candidate.file_path.name, candidate.location)
            ].append(candidate)
    success = 0
    for (file_id, filename, location), candidates in grouped.items():
        if file_id not in actual:
            try:
                actual[file_id] = (
                    read_texts(outputs[file_id]) if outputs.get(file_id) else {}
                )
            except Exception:
                actual[file_id] = {}
        original = originals[filename].get(location, "")
        ordered = sorted(candidates, key=lambda c: c.start)
        previous, valid = -1, True
        for candidate in ordered:
            if (
                not 0 <= candidate.start < candidate.end <= len(original)
                or candidate.start < previous
            ):
                valid = False
            if original[candidate.start : candidate.end] != candidate.original_value:
                valid = False
            previous = candidate.end
        if not valid:
            continue

        def replacement(candidate):
            return answers.get(candidate_key(candidate), MASKS[candidate.category])

        if any(candidate.whole_value for candidate in candidates):
            if len(candidates) != 1:
                continue
            expected = replacement(candidates[0])
            if actual[file_id].get(location) == expected:
                success += 1
        else:
            # Each span may be unchanged or correctly masked. Literal surrounding
            # text anchors the check even when replacement lengths differ.
            parts, cursor = [], 0
            for i, candidate in enumerate(ordered):
                parts.append(re.escape(original[cursor : candidate.start]))
                parts.append(
                    f"(?P<m{i}>{re.escape(replacement(candidate))}|{re.escape(candidate.original_value)})"
                )
                cursor = candidate.end
            parts.append(re.escape(original[cursor:]))
            match = re.fullmatch(
                "".join(parts), actual[file_id].get(location, ""), flags=re.DOTALL
            )
            if match:
                success += sum(
                    match.group(f"m{i}") == replacement(c)
                    for i, c in enumerate(ordered)
                )
    return success


def compare(folder: Path, output: Path):
    folder, output = folder.resolve(), output.resolve()
    if output == folder or folder in output.parents:
        raise ValueError("Keep evaluation outputs outside the input dataset directory.")
    if output.exists() and any(output.iterdir()):
        raise FileExistsError("Choose an empty evaluation output directory.")
    paths = sorted([*folder.glob("*.xlsx"), *folder.glob("*.docx")])
    if not paths:
        raise ValueError("No Office input files were found.")
    originals = {p.name: read_texts(p) for p in paths}
    before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    answers = load_truth(folder, originals)
    expected = Counter(answers.keys())
    report = dict(
        files=len(paths),
        actual_sensitive_items=len(answers),
        matching="Same file, location, category, character span and original value.",
        approval="All suggestions approved with label masking for this synthetic comparison only.",
        timing="Scan plus export/audit time; includes first model load, excludes human review and independent evaluation checks.",
    )
    service = PrivacyShieldService()
    for mode, use_nlp in [("without_nlp", False), ("with_nlp", True)]:
        print(
            f'Processing {len(paths)} Office files: {mode.replace("_", " ")}...',
            flush=True,
        )
        started = time.perf_counter()
        batch = service.scan_files(
            paths,
            DetectionConfig(enabled_categories=set(ALL_CATEGORIES), use_nlp=use_nlp),
        )
        scanned_at = time.perf_counter()
        if use_nlp and batch.nlp_status != "active":
            raise RuntimeError(
                "The NLP comparison requires a working local model. Install requirements.txt and check the models directory."
            )
        detected = Counter(candidate_key(c) for c in batch.candidates)
        for candidate in batch.candidates:
            candidate.approved, candidate.mask_mode = True, "label"
        export_started = time.perf_counter()
        exported = service.export_batch(batch, output / mode)
        export_finished = time.perf_counter()
        tp = sum((expected & detected).values())
        fp, fn = sum((detected - expected).values()), sum(
            (expected - detected).values()
        )
        approved = sum(c.approved for c in batch.candidates)
        successful = check_masks(batch, exported, originals, answers)
        report[mode] = dict(
            correctly_identified=tp,
            missed=fn,
            false_positives=fp,
            precision=tp / (tp + fp) if tp + fp else None,
            recall=tp / (tp + fn) if tp + fn else None,
            approved_items=approved,
            successfully_masked=successful,
            masking_success_rate=successful / approved if approved else None,
            scan_seconds=round(scanned_at - started, 3),
            export_seconds=round(export_finished - export_started, 3),
            processing_seconds=round(
                (scanned_at - started) + (export_finished - export_started), 3
            ),
            scan_failed=sum(f.status == "failed" for f in batch.files),
            export_failed=exported.failed_count,
            nlp_status=batch.nlp_status,
        )
    report["sources_unchanged"] = all(
        hashlib.sha256(p.read_bytes()).hexdigest() == before[p] for p in paths
    )
    output.mkdir(parents=True, exist_ok=True)
    (output / "metrics.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    rows = comparison_rows(report)
    with (output / "comparison.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        writer = csv.writer(stream)
        writer.writerow(["Evaluation Metric", "Without NLP", "With NLP"])
        writer.writerows(rows)
    table = "| Evaluation Metric | Without NLP | With NLP |\n|---|---:|---:|\n"
    table += "".join(f"| {label} | {left} | {right} |\n" for label, left, right in rows)
    (output / "comparison.md").write_text(
        "# Office automation evaluation\n\n"
        + table
        + "\nMasking Success Rate applies to approved suggestions, including false positives; it does not mean all sensitive information was found. Outputs are reopened and checked independently against source text and ground-truth replacements.\n\n"
        "All suggestions are approved only for this fictional-data comparison. Human review time is excluded. Add measured manual/review time separately before claiming business time savings. These generated templates are not a real-world benchmark.\n",
        encoding="utf-8",
    )
    return report


def comparison_rows(report):
    left, right = report["without_nlp"], report["with_nlp"]

    def percent(value):
        return "N/A" if value is None else f"{value:.2%}"

    rows = [
        ("Files processed", report["files"], report["files"]),
        (
            "Actual sensitive items",
            report["actual_sensitive_items"],
            report["actual_sensitive_items"],
        ),
    ]
    for label, key in [
        ("Correctly identified", "correctly_identified"),
        ("Missed", "missed"),
        ("False positives", "false_positives"),
    ]:
        rows.append((label, left[key], right[key]))
    for label, key in [("Recall", "recall"), ("Precision", "precision")]:
        rows.append((label, percent(left[key]), percent(right[key])))
    rows.extend(
        [
            ("Approved items", left["approved_items"], right["approved_items"]),
            (
                "Successfully masked",
                left["successfully_masked"],
                right["successfully_masked"],
            ),
            (
                "Masking Success Rate",
                percent(left["masking_success_rate"]),
                percent(right["masking_success_rate"]),
            ),
            (
                "Processing Time (seconds)",
                left["processing_seconds"],
                right["processing_seconds"],
            ),
        ]
    )
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path, default=Path("samples"))
    parser.add_argument("--out", type=Path, default=Path("evaluation_results"))
    args = parser.parse_args()
    try:
        report = compare(args.folder, args.out)
    except (ValueError, FileExistsError, RuntimeError) as exc:
        parser.error(str(exc))
    print((args.out / "comparison.md").read_text(encoding="utf-8"))
    failed = not report["sources_unchanged"] or any(
        report[m]["scan_failed"]
        or report[m]["export_failed"]
        or report[m]["successfully_masked"] != report[m]["approved_items"]
        for m in ("without_nlp", "with_nlp")
    )
    sys.exit(1 if failed else 0)
