# AGENTS.md

This file provides guidance to agents when working with code in this repository.

## Project

**StayCovered** — Python app helping NY Medicaid members navigate 2027 work rules (English & Spanish). Built with IBM Granite, Granite Guardian, and Docling. Cited official sources only.

## Stack (inferred from .gitignore)

- Language: **Python**
- Linter/formatter: **Ruff** (`.ruff_cache/` in .gitignore)
- UI candidate: **Streamlit** (`.streamlit/secrets.toml` ignored) or **Marimo**
- Package manager: **uv**, **poetry**, or **pdm** — not yet committed; check for `pyproject.toml` before assuming
- Tests: **pytest** (`.pytest_cache/` ignored)
- IBM stack: `ibm-generative-ai` / `ibm-watson` / `granite` family + `docling` for document parsing

## Commands (to be confirmed once source is committed)

```bash
# Lint / format
ruff check .
ruff format .

# Tests
pytest                        # all tests
pytest tests/test_foo.py::test_name  # single test

# If using uv
uv run pytest
uv run ruff check .
```

## Key Constraints

- **Cited sources only**: all LLM responses must reference official NY Medicaid / CMS documents. Never generate unsourced guidance.
- **Bilingual (EN/ES)**: every user-facing string must have both English and Spanish variants.
- **Granite Guardian**: safety/guardrail layer is non-optional — do not bypass or remove Guardian checks.
- **Docling**: official document parsing; do not replace with ad-hoc PDF/HTML parsers.
- Secrets (API keys, `.env`) are gitignored — never commit credentials.
