"""Create fictional HR Office files with Faker and an independent answer file."""

from __future__ import annotations

import argparse
import csv
from datetime import date, datetime
from pathlib import Path
import random
import re

from faker import Faker
from docx import Document
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

LABELS = {
    "name": "[NAME]",
    "email": "[EMAIL]",
    "phone": "[PHONE]",
    "salary": "[SALARY]",
    "personal_id": "[PERSONAL_ID]",
    "dob": "[DOB]",
    "address": "[ADDRESS]",
}
HEADERS = {
    "name": ["Name", "Employee Name", "Full Name"],
    "email": ["Email", "Work Email", "Email Address"],
    "phone": ["Phone", "Mobile Number", "Contact Number"],
    "salary": ["Monthly Salary", "Basic Pay"],
    "personal_id": ["Employee ID", "Staff ID"],
    "dob": ["Date of Birth", "DOB"],
    "address": ["Home Address", "Residential Address"],
    "department": ["Department"],
    "notes": ["Review Notes"],
    "revenue": ["Revenue"],
}
DEPARTMENTS = {
    "Finance": (4500, 13000),
    "Human Resources": (3800, 10000),
    "Operations": (3200, 9500),
    "Sales": (3500, 11000),
    "Information Technology": (4500, 14500),
}
TRUTH_FIELDS = [
    "file_name",
    "format",
    "location",
    "category",
    "expected_value",
    "expected_replacement",
    "start",
    "end",
    "whole_value",
]


def _person(fake, rng, number):
    first, last = fake.first_name(), fake.last_name()
    name = f"{first} {last}"
    slug = re.sub(r"[^a-z0-9]+", ".", name.lower()).strip(".")
    department = rng.choice(list(DEPARTMENTS))
    low, high = DEPARTMENTS[department]
    return dict(
        name=name,
        email=f"{slug}.{number:05d}@example.com",
        phone=f"+65 {rng.choice((8, 9))}{rng.randrange(1000):03d} {rng.randrange(10000):04d}",
        salary=rng.randrange(low, high + 1, 50),
        personal_id=f"TEST-ID-{number:06d}",
        dob=fake.date_between_dates(
            date_start=date(1975, 1, 1), date_end=date(2003, 12, 31)
        ).isoformat(),
        address=f"{fake.building_number()} {fake.street_name()}, Singapore {rng.randrange(100000, 800000)}",
        department=department,
        revenue=rng.randrange(150000, 800001, 1000),
    )


def _note(person, variant):
    name = person["name"]
    choices = [
        f"Please ask {name} to review the attached document.",
        f"{name} confirmed the onboarding schedule.",
        "The Finance Department reviewed the monthly report.",
        f"The draft was checked by {name} before submission.",
    ]
    text = choices[variant % len(choices)]
    return text, name if name in text else None


def _answer(truth, path, kind, location, category, text, value=None, whole=False):
    value = str(text) if value is None else value
    text = str(text)
    start = text.index(value)
    truth.append(
        dict(
            file_name=path.name,
            format=kind,
            location=location,
            category=category,
            expected_value=value,
            expected_replacement=LABELS[category],
            start=start,
            end=start + len(value),
            whole_value=str(whole).lower(),
        )
    )


def _excel(folder, index, people, rng, truth):
    path = folder / f"employee_register_{index + 1:02d}.xlsx"
    book = Workbook()
    sheet = book.active
    sheet.title = ["Employees", "Staff Register", "Payroll Review"][index % 3]
    columns = [
        "name",
        "email",
        "phone",
        "department",
        "salary",
        "personal_id",
        "dob",
        "address",
        "notes",
        "revenue",
    ]
    if index % 3 == 1:
        rng.shuffle(columns)
    header_row = [1, 4, 2][index % 3]
    if header_row > 1:
        sheet["A1"] = "Synthetic HR export - fictional records only"
    for ci, category in enumerate(columns, 1):
        cell = sheet.cell(header_row, ci, rng.choice(HEADERS[category]))
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="243447")
    for ri, person in enumerate(people, header_row + 1):
        note, note_name = _note(person, index + ri)
        values = dict(person, notes=note)
        for ci, category in enumerate(columns, 1):
            cell = sheet.cell(ri, ci, values[category])
            location = f"{sheet.title}!{cell.coordinate}"
            if category in LABELS:
                _answer(truth, path, "xlsx", location, category, cell.value, whole=True)
            elif category == "notes" and note_name:
                _answer(truth, path, "xlsx", location, "name", note, note_name)
    for ci, category in enumerate(columns, 1):
        sheet.column_dimensions[sheet.cell(header_row, ci).column_letter].width = (
            68
            if category == "notes"
            else 42 if category == "address" else 36 if category == "email" else 24
        )
    sheet.freeze_panes = f"A{header_row + 1}"
    sheet.auto_filter.ref = (
        f"A{header_row}:{sheet.cell(sheet.max_row, len(columns)).coordinate}"
    )
    book.properties.creator = "PrivacyShield synthetic generator"
    book.properties.created = book.properties.modified = datetime(2026, 1, 1)
    book.save(path)
    book.close()
    return path


def _word_note(doc, path, person, variant, truth):
    text, name = _note(person, variant)
    paragraph = doc.add_paragraph()
    if name:
        start = text.index(name)
        paragraph.add_run(text[:start])
        # Split a name across runs to exercise normal Word formatting.
        first, _, last = name.partition(" ")
        paragraph.add_run(first + " ").bold = True
        paragraph.add_run(last)
        paragraph.add_run(text[start + len(name) :])
    else:
        paragraph.add_run(text)
    if name:
        _answer(
            truth,
            path,
            "docx",
            f"Body / P{len(doc.paragraphs):04d}",
            "name",
            text,
            name,
        )


def _word(folder, index, people, rng, truth):
    path = folder / f"synthetic_contract_{index + 1:02d}.docx"
    doc = Document()
    doc.add_heading(
        ["HR review register", "Employee onboarding brief", "Staff profile forms"][
            index % 3
        ],
        0,
    )
    doc.add_paragraph(
        "Fictional records for testing only. No real employee data is used."
    )
    keys = [
        "name",
        "email",
        "phone",
        "department",
        "salary",
        "personal_id",
        "dob",
        "address",
    ]
    headings = {key: rng.choice(HEADERS[key]) for key in keys}
    if index % 3 == 0:
        table = doc.add_table(rows=len(people) + 1, cols=len(keys))
        table.style = "Table Grid"
        for ci, cell in enumerate(table.rows[0].cells):
            cell.text = headings[keys[ci]]
        for ri, person in enumerate(people, 2):
            for ci, cell in enumerate(table.rows[ri - 1].cells, 1):
                key = keys[ci - 1]
                cell.text = str(person[key])
                if key in LABELS:
                    _answer(
                        truth,
                        path,
                        "docx",
                        f"Table 1 / R{ri}C{ci} / P1",
                        key,
                        cell.text,
                        whole=True,
                    )
    else:
        for person_index, person in enumerate(people, 1):
            doc.add_heading(f"Employee record {person_index}", 2)
            if index % 3 == 1:
                for key in keys:
                    value = (
                        f"SGD {person[key]:,}" if key == "salary" else str(person[key])
                    )
                    text = f"{headings[key]}: {value}"
                    doc.add_paragraph(text)
                    if key in LABELS:
                        _answer(
                            truth,
                            path,
                            "docx",
                            f"Body / P{len(doc.paragraphs):04d}",
                            key,
                            text,
                            value,
                        )
            else:
                table = doc.add_table(rows=len(keys), cols=2)
                table.style = "Table Grid"
                for ri, row in enumerate(table.rows, 1):
                    key = keys[ri - 1]
                    row.cells[0].text, row.cells[1].text = headings[key], str(
                        person[key]
                    )
                    if key in LABELS:
                        _answer(
                            truth,
                            path,
                            "docx",
                            f"Table {person_index} / R{ri}C2 / P1",
                            key,
                            row.cells[1].text,
                            whole=True,
                        )
    for pi, person in enumerate(people):
        _word_note(doc, path, person, index + pi, truth)
    doc.add_paragraph(
        "Revenue totals and departmental workflow notes are retained for business use."
    )
    doc.core_properties.author = "PrivacyShield synthetic generator"
    doc.core_properties.created = doc.core_properties.modified = datetime(2026, 1, 1)
    doc.save(path)
    return path


def generate(
    output_dir: Path,
    count: int,
    seed: int,
    rows: int = 25,
    overwrite: bool = False,
    word_records: int = 10,
):
    if count < 1 or rows < 1 or word_records < 1:
        raise ValueError("Count, Excel rows and Word records must be positive.")
    output_dir = output_dir.expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    previous = [
        *output_dir.glob("employee_register_*.xlsx"),
        *output_dir.glob("synthetic_contract_*.docx"),
    ]
    if (output_dir / "ground_truth.csv").exists():
        previous.append(output_dir / "ground_truth.csv")
    if previous and not overwrite:
        raise FileExistsError(
            "Generated files already exist. Choose another directory or use --overwrite."
        )
    for stale in previous:
        if (
            stale.is_symlink()
            or stale.resolve().parent != output_dir
            or not stale.is_file()
        ):
            raise ValueError("Refusing to replace a path outside the destination.")
    for stale in previous:
        stale.unlink()
    fake, rng = Faker("en_US"), random.Random(seed)
    fake.seed_instance(seed)
    truth, paths, number = [], [], 1
    for index in range(count):
        groups = []
        for quantity in (rows, word_records):
            group = []
            for _ in range(quantity):
                group.append(_person(fake, rng, number))
                number += 1
            groups.append(group)
        paths.append(_excel(output_dir, index, groups[0], rng, truth))
        paths.append(_word(output_dir, index, groups[1], rng, truth))
    answer_path = output_dir / "ground_truth.csv"
    with answer_path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=TRUTH_FIELDS)
        writer.writeheader()
        writer.writerows(truth)
    return paths, answer_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("generated_samples"))
    parser.add_argument(
        "--count",
        type=int,
        default=40,
        help="Files per format; 40 means 80 Office files.",
    )
    parser.add_argument(
        "--rows", type=int, default=25, help="Employee records per Excel file."
    )
    parser.add_argument(
        "--word-records", type=int, default=10, help="Employee records per Word file."
    )
    parser.add_argument("--seed", type=int, default=6821)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    try:
        paths, answer = generate(
            args.out,
            args.count,
            args.seed,
            args.rows,
            args.overwrite,
            args.word_records,
        )
    except (ValueError, FileExistsError) as exc:
        parser.error(str(exc))
    print(
        f"Generated {len(paths)} fictional Office files. Answer file: {answer.resolve()}"
    )
