"""Batch orchestration with source snapshots and transactional file delivery."""

from __future__ import annotations

from collections.abc import Callable
import hashlib
import os
import re
import secrets
import tempfile
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from .audit import write_audit_report
from .models import (
    BatchExportResult,
    BatchScan,
    DetectionConfig,
    FileExportResult,
    FileScanResult,
    MaskingSettings,
    NLP_CATEGORIES,
)
from .processors import (
    ExportValidationError,
    export_excel,
    export_review_excel,
    export_review_word,
    export_word,
    scan_excel,
    scan_word,
)
from .nlp_detection import MODEL_NAME, MODEL_VERSION, NlpUnavailable, ensure_available

SUPPORTED_SUFFIXES = {".xlsx", ".docx"}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _unique_path(path: Path) -> Path:
    for index in range(10000):
        candidate = (
            path if index == 0 else path.with_name(f"{path.stem}_{index}{path.suffix}")
        )
        if not candidate.exists():
            return candidate
    raise RuntimeError("Unable to allocate a unique output name.")


class PrivacyShieldService:
    def scan_files(
        self,
        paths,
        config: DetectionConfig,
        progress: Callable[[dict], None] | None = None,
    ) -> BatchScan:
        self._validate_config(config)
        normalized = {}
        for value in paths:
            path = Path(value).expanduser().resolve()
            normalized.setdefault(os.path.normcase(str(path)), path)
        if not normalized:
            raise ValueError("Select at least one .xlsx or .docx file.")
        nlp_status, nlp_model, nlp_note = "disabled", "", ""
        effective_config = config
        if config.use_nlp and set(config.enabled_categories).intersection(NLP_CATEGORIES):
            # Load the model lazily on the first eligible free-text block. A
            # structured-only workbook should not pay the model startup cost.
            nlp_status = "pending"
        elif config.use_nlp:
            effective_config = replace(config, use_nlp=False)
            nlp_status = "not_applicable"
            nlp_note = (
                "English NLP was not used because Name, Address and Organization are disabled."
            )
        now = datetime.now().astimezone()
        batch_id = f"PS-{now:%Y%m%d-%H%M%S}-{secrets.token_hex(4).upper()}"
        ordered_paths = sorted(
            normalized.values(), key=lambda path: str(path).casefold()
        )
        file_count = len(ordered_paths)
        files, number = [], 1

        def emit(snapshot: dict) -> None:
            if progress is None:
                return
            try:
                progress(snapshot)
            except Exception:
                # A presentation callback must never interrupt document scanning.
                pass

        for index, path in enumerate(ordered_paths, 1):
            last_file_progress = 0.0

            def report_file(value: float, *, stage: str = "scanning") -> None:
                nonlocal last_file_progress
                bounded = max(0.0, min(1.0, float(value)))
                last_file_progress = max(last_file_progress, bounded)
                emit(
                    {
                        "file_index": index,
                        "file_count": file_count,
                        "file_name": path.name,
                        "file_progress": last_file_progress,
                        "overall_progress": (
                            (index - 1) + last_file_progress
                        )
                        / file_count,
                        "stage": stage,
                    }
                )

            report_file(0.0)
            file_id = f"F{index:03d}"
            kind = "Excel" if path.suffix.lower() == ".xlsx" else "Word"
            result = FileScanResult(file_id, path, kind, [], [])
            if path.suffix.lower() not in SUPPORTED_SUFFIXES or path.name.startswith(
                "~$"
            ):
                result.file_kind, result.status = "Unsupported", "failed"
                result.warnings.append(
                    "Unsupported file format or temporary Office lock file."
                )
            else:
                try:
                    before = _sha256(path)
                    scanner = scan_excel if kind == "Excel" else scan_word
                    try:
                        scanned = (
                            scanner(path, effective_config)
                            if progress is None
                            else scanner(path, effective_config, progress=report_file)
                        )
                    except NlpUnavailable:
                        effective_config = replace(effective_config, use_nlp=False)
                        try:
                            nlp_model = nlp_model or ensure_available()
                        except NlpUnavailable as unavailable:
                            nlp_status = "unavailable"
                            nlp_note = (
                                f"NLP unavailable: {unavailable} This batch uses rules only."
                            )
                        else:
                            nlp_status = "partial_fallback"
                            nlp_note = (
                                "NLP failed on a text block. This file and subsequent "
                                "files use rules only; earlier NLP suggestions still "
                                "require approval."
                            )
                        scanned = (
                            scanner(path, effective_config)
                            if progress is None
                            else scanner(
                                path, effective_config, progress=report_file
                            )
                        )
                    if _sha256(path) != before:
                        raise ExportValidationError(
                            "Source changed during scanning; scan again."
                        )
                    result.candidates, result.warnings = (
                        scanned.candidates,
                        scanned.warnings,
                    )
                    if scanned.nlp_blocks:
                        if nlp_status == "pending":
                            nlp_status = "active"
                            nlp_model = (
                                f"{MODEL_NAME} ({MODEL_VERSION}, local)"
                            )
                            nlp_note = (
                                f"Local English NLP is active ({nlp_model}). "
                                "Model scores are shown per suggestion; NLP-only "
                                "items require approval."
                            )
                    if nlp_note:
                        result.warnings.append(nlp_note)
                    result.source_hash = before
                    for candidate in result.candidates:
                        candidate.file_id = file_id
                        candidate.candidate_id = f"C{number:05d}"
                        number += 1
                except Exception as exc:
                    result.status = "failed"
                    # Keep external exception strings/paths out of reports and the UI.
                    result.warnings = [
                        f"Read failed ({type(exc).__name__}). Check that the file exists, is readable and is a valid unencrypted Office file."
                    ]
            files.append(result)
            report_file(1.0, stage="done" if result.status == "scanned" else "failed")
        if nlp_status == "pending":
            nlp_status = "not_needed"
            nlp_note = (
                "NLP was enabled, but no eligible long-text cells or paragraphs "
                "were found; structured fields used rules only."
            )
            for result in files:
                result.warnings.append(nlp_note)
        emit(
            {
                "file_index": file_count,
                "file_count": file_count,
                "file_name": ordered_paths[-1].name,
                "file_progress": 1.0,
                "overall_progress": 1.0,
                "stage": "complete",
            }
        )
        return BatchScan(batch_id, now, files, nlp_status, nlp_model)

    def export_batch(
        self,
        batch: BatchScan,
        output_dir,
        masking: MaskingSettings | None = None,
        language: str = "en",
    ) -> BatchExportResult:
        destination = Path(output_dir).expanduser().resolve()
        destination.mkdir(parents=True, exist_ok=True)
        suffix = batch.batch_id.removeprefix("PS-").lower()
        results = []
        for scanned in batch.files:
            approved = [c for c in scanned.candidates if c.approved]
            for c in scanned.candidates:
                c.status = (
                    "approved"
                    if c.approved
                    else "needs_review" if c.status == "needs_review" else "rejected"
                )
            result = FileExportResult(
                scanned.file_id, scanned.path, None, len(approved), 0, []
            )
            results.append(result)
            if scanned.status != "scanned":
                result.status, result.error_code = "failed", "scan_failed"
                for c in approved:
                    c.status = "failed"
                continue
            if not approved:
                result.error_code = "no_approved_candidates"
                continue
            if scanned.file_kind not in {"Excel", "Word"}:
                result.status, result.error_code = "failed", "unsupported_format"
                for c in approved:
                    c.status = "failed"
                continue
            temporary = None
            try:
                if (
                    not scanned.source_hash
                    or _sha256(scanned.path) != scanned.source_hash
                ):
                    result.error_code = "source_changed"
                    raise ExportValidationError(
                        "Source changed since scanning. Scan and review again."
                    )
                output = _unique_path(
                    destination
                    / f"{scanned.file_id}_masked_{suffix}{scanned.path.suffix.lower()}"
                )
                fd, name = tempfile.mkstemp(
                    prefix=".privacyshield-",
                    suffix=scanned.path.suffix.lower(),
                    dir=destination,
                )
                os.close(fd)
                temporary = Path(name)
                exporter = export_excel if scanned.file_kind == "Excel" else export_word
                verified, warnings = exporter(
                    scanned.path, temporary, approved, masking
                )
                if verified != len(approved):
                    raise ExportValidationError(
                        "Not all approved candidates were verified."
                    )
                if _sha256(scanned.path) != scanned.source_hash:
                    result.error_code = "source_changed"
                    raise ExportValidationError(
                        "Source changed during export. Scan and review again."
                    )
                # Reserve a unique filename; never overwrite another run's output.
                while True:
                    try:
                        with output.open("xb"):
                            pass
                        break
                    except FileExistsError:
                        output = _unique_path(output)
                try:
                    temporary.replace(output)
                except Exception:
                    output.unlink(missing_ok=True)  # Remove only our empty reservation.
                    raise
                temporary = None
                result.output_path, result.verified_count = output, verified
                result.status, result.warnings = "exported", warnings
                for c in approved:
                    c.status = "verified"
            except Exception as exc:
                result.status = "failed"
                result.error_code = result.error_code or (
                    "verification_failed"
                    if isinstance(exc, ExportValidationError)
                    else "export_failed"
                )
                result.warnings.append(
                    "Source changed; scan and review again."
                    if result.error_code == "source_changed"
                    else f"Export failed ({type(exc).__name__}); no output copy was delivered. See error code: {result.error_code}."
                )
                for c in approved:
                    c.status = (
                        "source_changed"
                        if result.error_code == "source_changed"
                        else "failed"
                    )
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        audit = _unique_path(destination / f"privacy_shield_audit_{suffix}.xlsx")
        exported = BatchExportResult(batch.batch_id, destination, audit, results)
        write_audit_report(batch, exported, audit, masking=masking, language=language)
        return exported

    def export_review_batch(
        self,
        batch: BatchScan,
        output_dir,
    ) -> BatchExportResult:
        """Generate optional highlighted, still-sensitive review copies.

        ponytail: review copies borrow the final-export transaction and result
        types; add a separate manifest only if review history becomes a need.
        """

        destination = Path(output_dir).expanduser().resolve() / "review_copies"
        destination.mkdir(parents=True, exist_ok=True)
        suffix = batch.batch_id.removeprefix("PS-").lower()
        results = []
        for scanned in batch.files:
            approved = [candidate for candidate in scanned.candidates if candidate.approved]
            result = FileExportResult(
                scanned.file_id, scanned.path, None, len(approved), 0, []
            )
            results.append(result)
            if scanned.status != "scanned":
                result.status, result.error_code = "failed", "scan_failed"
                continue
            if not approved:
                result.error_code = "no_approved_candidates"
                continue
            if scanned.file_kind not in {"Excel", "Word"}:
                result.status, result.error_code = "failed", "unsupported_format"
                continue
            temporary = None
            try:
                if not scanned.source_hash or _sha256(scanned.path) != scanned.source_hash:
                    result.error_code = "source_changed"
                    raise ExportValidationError(
                        "Source changed since scanning. Scan and review again."
                    )
                output = _unique_path(
                    destination
                    / f"{scanned.file_id}_REVIEW_UNSAFE_{suffix}{scanned.path.suffix.lower()}"
                )
                fd, name = tempfile.mkstemp(
                    prefix=".privacyshield-review-",
                    suffix=scanned.path.suffix.lower(),
                    dir=destination,
                )
                os.close(fd)
                temporary = Path(name)
                exporter = (
                    export_review_excel
                    if scanned.file_kind == "Excel"
                    else export_review_word
                )
                verified, warnings = exporter(scanned.path, temporary, approved)
                if verified != len(approved):
                    raise ExportValidationError(
                        "Not all approved review highlights were verified."
                    )
                if _sha256(scanned.path) != scanned.source_hash:
                    result.error_code = "source_changed"
                    raise ExportValidationError(
                        "Source changed during review export. Scan and review again."
                    )
                while True:
                    try:
                        with output.open("xb"):
                            pass
                        break
                    except FileExistsError:
                        output = _unique_path(output)
                try:
                    temporary.replace(output)
                except Exception:
                    output.unlink(missing_ok=True)
                    raise
                temporary = None
                result.output_path, result.verified_count = output, verified
                result.status, result.warnings = "exported", warnings
            except Exception as exc:
                result.status = "failed"
                result.error_code = result.error_code or (
                    "verification_failed"
                    if isinstance(exc, ExportValidationError)
                    else "export_failed"
                )
                result.warnings.append(
                    "Source changed; scan and review again."
                    if result.error_code == "source_changed"
                    else f"Export failed ({type(exc).__name__}); no review copy was delivered. See error code: {result.error_code}."
                )
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        return BatchExportResult(batch.batch_id, destination, None, results, kind="review")

    @staticmethod
    def _validate_config(config: DetectionConfig) -> None:
        if not config.enabled_categories or config.enabled_categories - {
            "name",
            "email",
            "phone",
            "salary",
            "personal_id",
            "dob",
            "address",
            "org",
        }:
            raise ValueError("Select valid sensitive categories.")
        if (
            not isinstance(config.header_scan_rows, int)
            or not 1 <= config.header_scan_rows <= 10000
        ):
            raise ValueError("Header scan rows must be between 1 and 10000.")
        if not isinstance(config.use_nlp, bool):
            raise ValueError("The NLP option must be true or false.")
        if "personal_id" in config.enabled_categories:
            try:
                re.compile(config.personal_id_pattern)
            except re.error as exc:
                raise ValueError("Invalid personal ID regular expression.") from exc
