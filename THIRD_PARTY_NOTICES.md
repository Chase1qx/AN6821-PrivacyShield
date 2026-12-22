# Third-party notices

## Bundled Hugging Face token-classification model

- **Model:** `Isotonic/deberta-v3-base_finetuned_ai4privacy_v2`
- **Publisher:** Isotonic
- **Source:** https://huggingface.co/Isotonic/deberta-v3-base_finetuned_ai4privacy_v2
- **Base model:** `microsoft/deberta-v3-base`
- **Training data:** `ai4privacy/pii-masking-200k` and `Isotonic/pii-masking-200k`
- **Declared model license:** Creative Commons Attribution-NonCommercial 4.0 International (**CC-BY-NC-4.0**), https://creativecommons.org/licenses/by-nc/4.0/

The model files are redistributed unmodified. Keep this notice, `models/README.md`, and the upstream `README.md` inside the model directory when sharing the project. The CC-BY-NC-4.0 terms restrict commercial use; the model is used for this non-commercial course project and should not be represented as commercially licensed.

PrivacyShield does not claim ownership of the model or training data. Model confidence is an inference score used for review triage, not a guarantee of accuracy. Upstream benchmark figures inside the model README are not PrivacyShield measurements.

## Python dependencies

The project installs Flet, openpyxl, python-docx, Faker, PyTorch (CPU build), Transformers, safetensors, sentencepiece, pytest and their transitive dependencies through `requirements.txt`. Each package retains its own license. Virtual environments and Python runtimes are development dependencies and are not intended as part of a source-code submission.
