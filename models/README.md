# Bundled Hugging Face model

`deberta-v3-base_finetuned_ai4privacy_v2/` contains the unmodified model files downloaded from:

- Repository: https://huggingface.co/Isotonic/deberta-v3-base_finetuned_ai4privacy_v2
- Publisher: Isotonic
- Base model: `microsoft/deberta-v3-base`
- Training data: `ai4privacy/pii-masking-200k` / `Isotonic/pii-masking-200k`
- License declared by the model repository: **CC-BY-NC-4.0** (non-commercial)
- Runtime: PyTorch 2.5.1 CPU, Transformers 4.46.3, sentencepiece tokenizer

The directory is loaded with `local_files_only=True`; scans never download files or send document text to a remote service. The upstream README and training metrics remain inside the model folder. Those metrics describe the upstream dataset, not PrivacyShield's performance.

PrivacyShield v3 maps only the requested label groups into its review flow:

- Names: `FIRSTNAME`, `LASTNAME`, `MIDDLENAME`, `PREFIX`
- Addresses: `STREET`, `CITY`, `STATE`, `COUNTY`, `BUILDINGNUMBER`, `ZIPCODE`, `SECONDARYADDRESS`
- Organizations: `COMPANYNAME`

All other model label classes are ignored. Long text is processed in overlapping windows (`MAX_TOKENS=512`, `STRIDE=96`). Subword probabilities are aggregated to word spans; a span takes the minimum word probability and applies the `0.30` suggestion threshold. These scores help prioritize human review and are not calibrated legal or statistical guarantees.

`MODEL_SHA256.json` lists the SHA-256 digest of every shipped model file.
