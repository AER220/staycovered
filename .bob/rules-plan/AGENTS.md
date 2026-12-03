# Project Architecture Rules (Non-Obvious Only)

- **Guardian is a pipeline stage, not optional middleware** — architecture must treat Granite Guardian as a required gate before any response reaches the user.
- **Docling owns ingestion** — plan document-loading components around Docling's output format; designing around raw PDFs will cause rework.
- **Bilingual-first design** — data models for user-facing content must carry both `en` and `es` fields from day one; retrofitting is costly.
- **Citation as a first-class field** — response objects must include a `source` field (URL + document title); do not treat citation as a display concern.
- **Streamlit vs Marimo undecided** — `.gitignore` excludes both; confirm UI framework before designing component boundaries.
- **Package manager unset** — `uv`, `poetry`, and `pdm` are all gitignored candidates; pin one in `pyproject.toml` before planning dependency management.
