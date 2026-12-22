# PrivacyShield v3.1

AN6821 Python Office Automation · Team Project

PrivacyShield scans local `.xlsx` and `.docx` files, shows reviewable sensitive-information candidates with confidence, and exports verified masked copies plus a bilingual Excel audit report.

## Quick start / 快速开始

Run from the `PrivacyShield_v3.1` project folder in PowerShell. No absolute project path is required.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe src\app.py
```

You can also open `src/app.py` in VS Code and run it with the project virtual environment. Python 3.12 64-bit is recommended. Dependency installation needs internet access the first time; document processing and NLP inference run locally.

在项目根目录打开 PowerShell，依次执行以上命令即可启动；也可以在 VS Code 中用项目虚拟环境运行 `src/app.py`。首次安装依赖需要联网，之后处理文档与运行 NLP 均在本地离线完成。

The bundled model is `models/deberta-v3-base_finetuned_ai4privacy_v2` (about 712 MB). Do not delete or move it out of the project.

## What is new in v3.1

- **Reliable candidate display:** review candidates render in an explicit-height, non-virtual `ListView`, so Flet never needs to infer viewport height inside nested flexible containers. Each card gives the original sensitive value its own selectable row. The review-copy and final-export actions sit above the scrollable list, so they remain visible in short windows.
- **Faster, targeted NLP:** the model loads lazily only when an eligible free-text block is scanned. Excel cells already identified by a sensitive header and short structured fields skip NLP. Excel NLP runs for recognized long-text columns such as Details/Notes/Remarks/备注/详细信息, or for unlabelled text of at least 60 characters; Word NLP runs for non-structured paragraphs and table text of at least 24 characters. Rules still scan every supported cell and paragraph.
- **Two-level scan progress:** the UI shows the overall file position plus the current filename and in-file completion percentage while scanning multiple `.xlsx` / `.docx` files.
- **Settings and typography fixes:** Settings now has a top **Back / 返回** action that discards the draft, and all interface text uses the **等线 (DengXian)** font at one regular weight so mixed bold and regular text no longer appears on the same line.

## What was new in v3.0

- **Bilingual interface:** the top `EN / 中文` switch changes the whole interface immediately, persists the choice, and stays synchronized with Settings. English is the default. Audit reports follow the saved interface language at export time.
- **Local NLP:** the bundled Hugging Face DeBERTa token-classification model finds English **names, postal addresses and organizations** in free text, including long paragraphs split into overlapping 512-token windows. Every suggestion includes a model confidence and a tier.
- **Three review tiers:** high = `>= 0.85`, medium = `>= 0.60`, low = `< 0.60`. Rule matches start approved. NLP-only suggestions always start as pending review; evidence from both sources is merged when they overlap the same rule hit.
- **Batch review:** approve/reject everything or batch-approve High, Medium and Low suggestions separately.
- **Reviewable outputs:**
  - **Export review copy / 导出先行审查版本** writes unsafe copies under `review_copies/`. Original values stay visible and approved spans/cells receive one warm three-level background scale; the UI also states the tier in text and confidence.
  - **Export final masked files / 导出最终脱敏版本** writes the actual masked documents and an audit workbook.
- **Configurable masking:**
  - **Full:** choose the mask symbol and either a fixed length or the original value length.
  - **Label:** choose opening/closing brackets and separate middle content for each of the eight categories.
  - **Partial:** configure each category separately with `end`, `start`, `both` or `middle` reveal modes, fixed or hidden-run matching mask length, start/end reveal counts, and middle skip/show lengths.
- **In-app Settings:** save, cancel or reset defaults; change default output directory; edit all masking rules; change language; reserved GitHub repository button for the future public link.
- **Chinese audit reports:** all sheet names, headers, statuses, categories, confidence tiers and controlled warning summaries are translated.

Candidates and documents never leave the computer. `transformers` is loaded with `local_files_only=True`; no model download or external API call happens during a scan.

## User workflow / 使用流程

1. Choose `.xlsx` / `.docx` files or an input folder.
2. Select sensitive categories. Optional NLP applies only to English Name, Address and Organization.
3. Optionally add known names and adjust the personal-ID regular expression under Advanced detection settings.
4. Scan. Follow the overall and current-file progress bars, then review warnings, source values, category, rule/NLP evidence, confidence and tier.
5. Approve or reject candidates individually or by tier. Choose Full, Label or Partial for each candidate.
6. Optionally export a highlighted **review copy** first, inspect it locally, then export the **final masked files**.
7. Open the output folder. The audit report is `privacy_shield_audit_<batch>.xlsx`; sensitive source values are never placed in the audit workbook.

Source files are never overwritten. If a source changes after scanning, export refuses that file and asks you to scan again. Output files are reopened and verified before success is reported. Duplicate output names receive a numeric suffix.

### Output layout

```text
<output folder>/
  F001_masked_<batch>.xlsx or .docx
  privacy_shield_audit_<batch>.xlsx
  review_copies/
    F001_REVIEW_UNSAFE_<batch>.xlsx or .docx
```

Review copies contain original sensitive values. Keep them local and delete them when review is finished.

## Detection and masking

Regular expressions, recognized headers, explicit labels and the optional known-name list detect **Name, Email, Phone, Salary, Personal ID, Date of birth and Address**. Exact header aliases cover common English and Chinese column names. Personal ID can be customized with a Python regular expression.

The local model recognizes English entities mapped from AI4Privacy labels:

- **Name:** `FIRSTNAME`, `LASTNAME`, `MIDDLENAME`, `PREFIX`
- **Address:** `STREET`, `CITY`, `STATE`, `COUNTY`, `BUILDINGNUMBER`, `ZIPCODE`, `SECONDARYADDRESS`
- **Organization:** `COMPANYNAME`

Subword probabilities are merged into word spans; overlapping 512-token windows cover long text. A span's confidence is the weakest included word probability. Predictions below `0.30` are discarded. Model confidence is a review-priority signal, not a guarantee of correctness.

NLP is optional and local. The model is loaded on demand only after an eligible free-text block is found; a workbook containing only structured columns reports `not needed` without starting the model. If dependencies or model files are missing, the batch reports an explicit warning and falls back to rules only. If inference fails during scanning, that file and subsequent files are rescanned with rules only and reported as a partial fallback. Thresholds and long-text header aliases live in `processors.py` (`NLP_MIN_LONG_TEXT_LENGTH`, `NLP_MIN_UNLABELLED_TEXT_LENGTH`, `LONG_TEXT_HEADER_ALIASES`).

### Masking behavior

- **Full** returns the chosen symbol repeated by fixed length or by stripped original length.
- **Label** returns `<open><per-category content><close>`, defaulting to `[NAME]`, `[EMAIL]`, `[PHONE]`, `[SALARY]`, `[PERSONAL_ID]`, `[DOB]`, `[ADDRESS]`, `[ORG]`.
- **Partial end/start:** keeps the configured suffix/prefix only when it is shorter than the whole value; shorter values are fully masked.
- **Partial both:** keeps configured prefix and suffix only when their combined count is shorter than the value.
- **Partial middle:** hides `middle_skip` characters, reveals `middle_length`, and masks remaining trailing characters.
- Every hidden run uses `mask_length` characters, or the actual hidden-run length when "match each hidden run length" is enabled.

## Settings and persistence

Settings are stored atomically as JSON at:

```text
~/PrivacyShield/settings.json
```

Override this location for testing or separate profiles with `PRIVACYSHIELD_SETTINGS_PATH`. The default output folder is `~/PrivacyShield/outputs`. Settings persist language, default output directory, Full/Label/Partial rules and a reserved GitHub URL field. The GitHub button stays disabled until the team publishes a repository. The top **Back / 返回** button exits Settings without saving the draft; **Cancel / 取消** remains at the bottom with the same discard behavior.

## Synthetic samples and evaluation

`samples/` contains 80 fictional files: 40 Excel workbooks and 40 Word documents, with varied layouts generated by Faker and a `ground_truth.csv` containing values, locations and character offsets.

```powershell
.\.venv\Scripts\python.exe src\generate_samples.py --out generated_samples --count 40 --rows 25 --word-records 10 --seed 6821
.\.venv\Scripts\python.exe evaluate.py samples --out evaluation_results
```

The evaluator compares rules-only against rules + local NLP using Precision, Recall, masking success rate and processing time. It approves every suggestion with label masking only for the controlled evaluation; it does not measure human-review time. The shipped `examples/evaluation` report came from the earlier v2 spaCy model and is historical. Run the command above and use the newly generated `evaluation_results` when reporting v3 numbers. Do not present historical figures as v3 measurements.

## Verification and project map

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

| Path | Purpose |
|---|---|
| `src/app.py` | Flet desktop UI, bilingual copy wiring, settings page, scan progress |
| `src/privacy_shield/models.py` | Categories, candidates, tiers, configurable masking rules |
| `src/privacy_shield/detection.py` | Regex/header/label/list rules and NLP merging |
| `src/privacy_shield/nlp_detection.py` | Offline DeBERTa inference, long-text windows, confidence |
| `src/privacy_shield/processors.py` | Office scanning, final export, review-copy highlighting |
| `src/privacy_shield/service.py` | Batch orchestration, source-change checks, atomic publication |
| `src/privacy_shield/audit.py` | English / Chinese audit workbook |
| `src/privacy_shield/settings_store.py` | Atomic settings persistence and validation |
| `src/privacy_shield/localization.py` | Bilingual UI messages and warning summaries |
| `tests/` | Unit, integration, real-model, v3.1 regression and GUI-handler tests |

## Processing boundaries

Excel: ordinary cells and hidden sheets are scanned; formulas, comments, images, charts, merged cells, print headers/footers, sheet names and unselected links are not made safe automatically and produce warnings. Export clears hyperlinks on replaced cells and standard document properties.

Word: body paragraphs, table cells and nested tables are scanned. Headers/footers, text boxes, comments, tracked changes, content controls, fields, images, embedded objects and footnotes/endnotes are not processed and produce warnings. Export clears standard core properties.

Verification proves that approved replacements were applied and reopened correctly; the output is still redaction and does not guarantee complete anonymization. Inspect warnings and the final document before external sharing.

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for the model attribution and CC-BY-NC-4.0 license notice.
