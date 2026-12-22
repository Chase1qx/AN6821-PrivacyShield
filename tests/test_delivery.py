"""Delivery contract: v3 model, bilingual copy, hashes and realistic samples."""

import json
from pathlib import Path

from privacy_shield.localization import tr
from privacy_shield.nlp_detection import MODEL_NAME, availability_message


ROOT = Path(__file__).resolve().parents[1]


def test_release_layout_and_bilingual_ui_copy_are_present():
    assert ROOT.name == "PrivacyShield_v3.1"
    assert (ROOT / "README.md").is_file()
    assert (ROOT / "HANDOFF.md").is_file()
    assert tr("en", "settings") == "Settings"
    assert tr("zh", "settings") == "设置"
    assert tr("zh", "export_review") == "导出先行审查版本"
    assert tr("zh", "export_final") == "导出最终脱敏版本"


def test_bundled_huggingface_model_manifest_and_license_notice():
    model = ROOT / "models" / MODEL_NAME
    config = json.loads((model / "config.json").read_text(encoding="utf-8"))
    assert config["architectures"] == ["DebertaV2ForTokenClassification"]
    for filename in (
        "config.json",
        "model.safetensors",
        "tokenizer.json",
        "spm.model",
        "README.md",
    ):
        assert (model / filename).is_file(), filename
    assert availability_message().startswith("Available locally")

    manifest = json.loads(
        (ROOT / "models" / "MODEL_SHA256.json").read_text(encoding="utf-8")
    )
    files = {
        path.relative_to(model).as_posix(): path
        for path in model.rglob("*")
        if path.is_file()
    }
    assert set(manifest) == set(files)
    assert len(manifest) == 28
    notice = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "CC-BY-NC-4.0" in notice and MODEL_NAME in notice
    assert "en_core_web_sm" not in (ROOT / "README.md").read_text(
        encoding="utf-8-sig"
    )
    assert not (ROOT / "models" / "en_core_web_sm").exists()


def test_shipped_office_samples_have_realistic_names_and_answer_offsets():
    import csv

    files = [*ROOT.glob("samples/*.xlsx"), *ROOT.glob("samples/*.docx")]
    assert 50 <= len(files) <= 100
    with (ROOT / "samples/ground_truth.csv").open(encoding="utf-8-sig") as stream:
        rows = list(csv.DictReader(stream))
    assert {r["file_name"] for r in rows} == {p.name for p in files}
    names = [r["expected_value"] for r in rows if r["category"] == "name"]
    assert len(set(names)) > 100
    assert all("Demo Person" not in name for name in names)
    assert all(int(r["end"]) > int(r["start"]) >= 0 for r in rows)
