# Evaluation

## Historical v2 / spaCy results (not v3 model results)

The table below is inherited from the earlier delivery that used `en_core_web_sm` (spaCy) for English person names. PrivacyShield v3.1 keeps the bundled `deberta-v3-base_finetuned_ai4privacy_v2` model for English names, addresses and organizations, with v3.1 lazy loading and long-text-only routing in the application. Do not cite the table as v3/v3.1 DeBERTa performance.

For current v3 measurements run:

```powershell
.\.venv\Scripts\python.exe evaluate.py samples --out evaluation_results
```

The evaluator uses the same 80 fictional files and compares rules only with rules + local NLP. `examples/evaluation` remains the old v2 snapshot unless replaced by a fresh run. New results should be taken from `evaluation_results/metrics.json`, `comparison.csv` and `comparison.md`.

| Evaluation Metric | Without NLP (historical spaCy run) | With NLP (historical spaCy run) |
|---|---:|---:|
| Files processed | 80 | 80 |
| Actual sensitive items | 10849 | 10849 |
| Correctly identified | 9800 | 10788 |
| Missed | 1049 | 61 |
| False positives | 0 | 213 |
| Recall | 90.33% | 99.44% |
| Precision | 100.00% | 98.06% |
| Approved items | 9800 | 11001 |
| Successfully masked | 9800 | 11001 |
| Masking Success Rate | 100.00% | 100.00% |
| Processing Time (seconds) | 28.092 | 73.954 |

Masking Success Rate applies to approved suggestions, including false positives; it does not mean all sensitive information was found. Outputs are reopened and checked independently against source text and ground-truth replacements.

All suggestions are approved only for this fictional-data comparison. Human review time is excluded. Add measured manual/review time separately before claiming business time savings. These generated templates are not a real-world benchmark.

## Metric definitions

- Precision: correctly detected items divided by all detected items.
- Recall: correctly detected items divided by all expected sensitive items.
- Masking Success Rate: independently verified changes divided by approved items.
- Processing Time: scanning and export/audit time, including initial NLP model loading when enabled.

Detection matches require the same file, location, category, original value and character span. All detected suggestions are approved for this synthetic Label-masking experiment only. False positives can be masked successfully but still count as incorrect detections. Ground Truth is independent of detection. The evaluator reopens actual output documents; an empty denominator is reported as N/A.

NLP reduced misses but introduced false positives and additional processing time. Human review and separate evaluator checks are excluded from the recorded processing time. A manual baseline has not been measured; measure manual and review time before claiming business time savings.

The original delivery reported 71 passing tests on Windows with Python 3.12.14 and pinned dependencies, and zero scan/export failures in both evaluation modes. Native GUI end-to-end acceptance on another computer and Office visual inspection remain necessary. These tests and figures are historical evidence from the original delivery.
