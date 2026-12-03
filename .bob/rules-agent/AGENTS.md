# Project Coding Rules (Non-Obvious Only)

- **Granite Guardian is mandatory** — every LLM call must pass through the Guardian safety check; do not short-circuit it even in tests.
- **Docling for all document parsing** — do not add `pdfplumber`, `PyMuPDF`, or similar; Docling is the single ingestion path.
- **Bilingual strings** — user-facing text must exist in both `en` and `es`; never add a string in one language only.
- **Source citation required** — every answer returned to users must carry a reference to the official NY Medicaid / CMS source used; this is a legal/policy requirement.
- **Ruff enforced** — run `ruff check . && ruff format .` before committing; CI will reject non-compliant code.
- **Secrets via `.env`** — IBM API keys and WatsonX credentials go in `.env` (gitignored); never hardcode or log them.
- **Single test**: `pytest tests/path/test_file.py::test_function_name`
