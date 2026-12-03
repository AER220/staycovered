# StayCovered — Bob Task Log

This file is updated after every task Bob performs on this project.  
Format: `| Date | Mode | Task | What changed |`

---

| Date | Mode | Task | What changed |
|---|---|---|---|
| 2026-12-03 | Plan | Initial planning session — gathered 7 design decisions from user, wrote docs/PLAN.md, docs/EVAL.md, and this log | Created `docs/PLAN.md` (architecture, folder structure, 7 modules, data flow, exemption rules YAML format, citation schema, Guardian call sequence, day-by-day Dec 3–9 build order); created `docs/EVAL.md` (40-question eval set: 30 EN, 10 ES, 5 trick questions); created `docs/bob-log.md` |
| 2026-12-03 | Plan | Plan amendment — 3 changes to docs/PLAN.md | (1) Replaced `LLM_BACKEND` with `LLM_PROVIDER` (`watsonx`/`ollama`/`auto`, default `auto`); added `OLLAMA_URL`, `GRANITE_FALLBACK_MODEL`, `LLM_TIMEOUT_SECONDS` to config; expanded `src/llm/client.py` description to cover `GenerateResult(text, backup_mode)` and the auto-retry logic; added backup mode badge to Day 1 scaffold checklist and Day 3 fallback test checklist. (2) Replaced sources.yaml examples with exactly 5 official sources (H.R. 1 PL 119-21, CMS community engagement guidance, NY DOH work requirement, NY State of Health renewal, 42 CFR 435.916) — all URLs marked TODO. (3) Moved all coding and deploy tasks from Dec 9 into Dec 8; Dec 9 is now eval run + 3-min video + slides + submission only; build order header updated to Dec 3–8; sub-tasks table rows 6 and 7 updated accordingly. |
| 2026-12-03 | Agent | Day 1 scaffold — project skeleton, config, stubs, tests | Created `pyproject.toml` (uv, Python 3.11, hatchling, ruff, pytest, fastapi, uvicorn, pydantic-settings, chromadb, docling, ibm-watsonx-ai); `src/config.py` (pydantic-settings `Settings` with `LLM_PROVIDER` watsonx/ollama/auto, all watsonx keys, `OLLAMA_URL`, `GRANITE_FALLBACK_MODEL`, `LLM_TIMEOUT_SECONDS`, `TOP_K`, `CHROMA_PATH`); `src/main.py` (FastAPI app, three stub routes returning 501); `static/index.html` (nav tabs Chat/Exemption/Tracker, EN/ES toggle, amber `⚡ backup mode` badge); `static/i18n.js` (bilingual EN/ES strings); `static/app.js` (tab switching, language toggle, `StayCovered.setBackupMode`); `static/style.css`; `Dockerfile` (Python 3.11-slim, port 7860); `.env.example`; `tests/test_config.py` (6 passing tests). `ruff check .` and `pytest` both pass clean. |
