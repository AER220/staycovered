# StayCovered — Technical Plan

> IBM AI Builders Challenge North America — AI for Good track  
> Submission deadline: **December 9, 2026**  
> Tagline: *"Don't lose Medicaid over paperwork."*

---

## 1. Top-Level Overview

StayCovered is a bilingual (English / Spanish) web chat that helps New York Medicaid members understand the 2027 community-engagement work rules, check whether they qualify for an exemption, track their hours, and set calendar reminders — all without creating an account or sending personal data to a server.

**Scope of this plan:**
- FastAPI backend + plain HTML/CSS/JS frontend, no framework
- RAG pipeline: Docling → Chroma → Granite 4 (watsonx.ai) → Granite Guardian (watsonx.ai)
- Rules engine for exemptions driven by a YAML file, not AI
- Hours tracker + `.ics` calendar export, all client-side
- Deploy to Hugging Face Spaces (Docker), Chroma pre-built and committed

**Non-goals for Dec 9 deadline:**
- OCR letter upload (Granite Vision) — stretch
- Voice input (Watson STT) — stretch
- User accounts, server-side session state

---

## 2. Architecture

```
Browser (HTML/CSS/JS)
│
│  EN/ES toggle  Chat  Exemption form  Hours tracker  .ics export
│
│  ── fetch() calls ──────────────────────────────────────────────
│
FastAPI  (main.py)
├── POST /api/chat          ← RAG + Guardian pipeline
├── POST /api/check-exempt  ← YAML rules engine + AI explanation
├── GET  /api/sources       ← list of ingested source documents
└── GET  /                  ← serves static/index.html
│
├── rag/
│   ├── retriever.py        ← Chroma query, returns ranked chunks with metadata
│   └── embedder.py         ← granite-embedding-multilingual via watsonx.ai
│
├── llm/
│   ├── client.py           ← unified LLM interface (Ollama local | watsonx.ai)
│   └── guardian.py         ← Granite Guardian harm + groundedness checks
│
├── rules/
│   ├── engine.py           ← evaluates exemption_rules.yaml deterministically
│   └── exemption_rules.yaml
│
├── ingest/
│   └── ingest.py           ← Docling → chunk → embed → Chroma (run offline)
│
├── data/
│   ├── sources.yaml        ← corpus manifest (URL + local path + metadata)
│   └── chroma_db/          ← pre-built, committed to repo (read-only at runtime)
│
└── static/
    ├── index.html
    ├── app.js
    ├── i18n.js             ← {en: {...}, es: {...}} translations object
    └── style.css
```

---

## 3. Folder Structure

```
staycovered/
├── docs/
│   ├── PLAN.md             ← this file
│   ├── EVAL.md             ← 40-question evaluation set
│   └── bob-log.md          ← task log
├── src/
│   ├── main.py             ← FastAPI app entry point
│   ├── config.py           ← env-driven settings (LLM backend, model names, etc.)
│   ├── rag/
│   │   ├── __init__.py
│   │   ├── retriever.py
│   │   └── embedder.py
│   ├── llm/
│   │   ├── __init__.py
│   │   ├── client.py
│   │   └── guardian.py
│   ├── rules/
│   │   ├── __init__.py
│   │   ├── engine.py
│   │   └── exemption_rules.yaml
│   └── ingest/
│       └── ingest.py
├── data/
│   ├── sources.yaml
│   ├── raw/                ← downloaded PDFs / HTML snapshots (gitignored if large)
│   └── chroma_db/          ← pre-built vector store (committed)
├── static/
│   ├── index.html
│   ├── app.js
│   ├── i18n.js
│   └── style.css
├── tests/
│   ├── test_rag.py
│   ├── test_rules.py
│   ├── test_guardian.py
│   └── test_api.py
├── pyproject.toml          ← uv, ruff, pytest config
├── Dockerfile
├── .env.example
└── README.md
```

---

## 4. Module Descriptions

### `src/main.py`
FastAPI application. Mounts `static/` as a static files directory. Declares the three API routes. Loads config on startup. Does NOT contain business logic — delegates to rag, llm, and rules packages.

### `src/config.py`
Reads environment variables (via `pydantic-settings`). Key settings:
- `LLM_PROVIDER`: `"watsonx"` | `"ollama"` | `"auto"` (default `"auto"`)
  - `watsonx` — always use watsonx.ai; fail hard if unavailable
  - `ollama` — always use local Ollama; no watsonx calls
  - `auto` — try watsonx.ai first; on any connection error or timeout, retry the same call with Ollama `granite4:micro` on CPU and set `backup_mode=True` in the response
- `WATSONX_API_KEY`, `WATSONX_PROJECT_ID`, `WATSONX_URL`
- `OLLAMA_URL`: base URL for local Ollama (default `"http://localhost:11434"`)
- `GRANITE_MODEL`: model ID for Granite 4 on watsonx.ai
- `GRANITE_FALLBACK_MODEL`: Ollama model tag for the CPU fallback (default `"granite4:micro"`)
- `GUARDIAN_MODEL`: model ID for Granite Guardian
- `EMBED_MODEL`: model ID for granite-embedding-multilingual
- `CHROMA_PATH`: path to pre-built Chroma DB (default `"data/chroma_db"`)
- `TOP_K`: number of RAG chunks to retrieve (default `5`)
- `LLM_TIMEOUT_SECONDS`: watsonx.ai call timeout before triggering fallback (default `15`)

### `src/rag/embedder.py`
Wraps the granite-embedding-multilingual model. Exposes a single `embed(texts: list[str]) -> list[list[float]]` function. Routes to Ollama or watsonx.ai based on `config.LLM_PROVIDER`. Used by both `ingest.py` (write path) and `retriever.py` (query path).

### `src/rag/retriever.py`
Loads the pre-built Chroma collection at startup (read-only). Exposes `retrieve(query: str, top_k: int) -> list[Chunk]`. Each `Chunk` is a dataclass with `text`, `source_id`, `source_title`, `section`, `page`, and `url` fields. Retrieves in the query language (multilingual embedding handles this).

### `src/llm/client.py`
Unified LLM interface. Exposes `generate(prompt: str, context_chunks: list[Chunk]) -> GenerateResult`. `GenerateResult` is a dataclass: `text: str`, `backup_mode: bool` (True when the Ollama fallback was used).

Internally builds a RAG prompt that injects the retrieved chunks and instructs the model to answer only from those chunks, to include citations by source_id, and to respond in the same language as the question.

**Provider routing (`LLM_PROVIDER=auto` path):**
1. Call watsonx.ai with a timeout of `LLM_TIMEOUT_SECONDS`.
2. If the call succeeds → return `GenerateResult(text=..., backup_mode=False)`.
3. If the call raises a connection error, timeout, or HTTP 5xx → log the error, call Ollama `granite4:micro` instead → return `GenerateResult(text=..., backup_mode=True)`.
4. The API includes `"backup_mode": true` in the JSON response when the fallback fired; the UI renders a small amber "⚡ backup mode" badge in the chat header.

### `src/llm/guardian.py`
Wraps Granite Guardian. Exposes two functions:
- `check_harm(text: str) -> GuardianResult` — detects harmful content in the user query or model response
- `check_groundedness(response: str, context_chunks: list[Chunk]) -> GuardianResult` — detects hallucination (response claims not supported by chunks)

`GuardianResult` is a dataclass: `passed: bool`, `risk_level: str`, `details: str`.

If either check fails (`passed=False`), the API returns a safe fallback message instead of the LLM response. The fallback always includes a pointer to NY State of Health and a navigator referral.

### `src/rules/engine.py`
Loads `exemption_rules.yaml` once at startup. Exposes `evaluate(answers: dict[str, bool]) -> ExemptionResult`. Answers are keyed by question ID matching the YAML. `ExemptionResult` contains `exempt: bool`, `matched_categories: list[str]`, `explanation_key: str` (used by the AI to generate a plain-language explanation). The engine is deterministic and has no LLM dependency.

### `src/rules/exemption_rules.yaml`
See Section 6 for the full format specification.

### `src/ingest/ingest.py`
Run once locally (not at app startup). Reads `data/sources.yaml`, uses Docling to load each PDF/URL, chunks the output, calls `embedder.embed()`, and writes to Chroma at `data/chroma_db/`. Stores source metadata in chunk metadata. After running, `chroma_db/` is committed to the repo.

### `static/app.js`
All frontend logic. Tabs: Chat, Exemption Checker, Hours Tracker + .ics. Calls `/api/chat` and `/api/check-exempt`. Reads/writes hours data to `localStorage`. Generates `.ics` file client-side (no server call needed). Imports translation strings from `i18n.js` and re-renders all UI text on language toggle.

### `static/i18n.js`
Single JS object: `{ en: { ... }, es: { ... } }`. Every user-visible string has an entry. Loaded before `app.js`. The language toggle writes `localStorage.setItem("lang", "es")` and calls a `renderUI()` pass.

---

## 5. Data Flow — One Question End to End

```
User types: "Do I need to work 80 hours if I have a disability?"
(language: English)

1. Browser → POST /api/chat  { "question": "...", "lang": "en" }

2. main.py → guardian.check_harm(question)
   ↓ passes (not harmful)

3. main.py → retriever.retrieve(question, top_k=5)
   ↓ returns 5 Chunk objects with text + source metadata

4. main.py → llm.client.generate(question, chunks)
   ↓ Granite 4 (watsonx.ai) produces answer in English
   ↓ answer includes inline citation tags: [SOURCE:cms-1115-waiver, p.12]

5. main.py → guardian.check_groundedness(answer, chunks)
   ↓ passes (all claims traceable to chunk text)

6. main.py assembles ChatResponse:
   {
     "answer_en": "...",
     "answer_es": "...",   ← second LLM call with same chunks, ES prompt
     "citations": [
       { "source_id": "cms-1115-waiver",
         "title": "CMS 1115 Waiver Approval — NY",
         "section": "Section 4, Community Engagement",
         "page": 12,
         "url": "https://..." }
     ],
     "guardian_passed": true,
     "low_relevance": false
   }

7. Browser receives response
   → renders answer in active language
   → renders citation block below the answer
   → if guardian_passed=false → shows safe fallback card instead
   → if low_relevance=true → shows "this may not fully answer your question" notice
```

**Guardian failure path:**
If `check_harm` fails on the question → return 400 with a safe message immediately (no LLM call).  
If `check_groundedness` fails on the answer → discard the answer, return the safe fallback message with citations still shown so the user can read the sources directly.

---

## 6. Exemption Rules File Format

```yaml
# data/exemption_rules.yaml
# Each rule has a unique id, a yes/no question in EN and ES,
# and the exemption category it maps to.
# The engine evaluates: if any rule with exempt: true matches, the user is exempt.

version: "1.0"
categories:
  - id: disability
    question_en: "Do you have a physical or mental disability that limits your ability to work?"
    question_es: "¿Tiene una discapacidad física o mental que limita su capacidad de trabajar?"
    exempt: true
    explanation_key: "exempt_disability"

  - id: caregiver
    question_en: "Are you the primary caregiver for a child under 6 or a dependent with a disability?"
    question_es: "¿Es usted el/la cuidador/a principal de un niño menor de 6 años o de un dependiente con discapacidad?"
    exempt: true
    explanation_key: "exempt_caregiver"

  - id: pregnant
    question_en: "Are you currently pregnant?"
    question_es: "¿Está embarazada actualmente?"
    exempt: true
    explanation_key: "exempt_pregnant"

  - id: student
    question_en: "Are you enrolled at least half-time in an accredited school or job-training program?"
    question_es: "¿Está inscrito/a al menos a medio tiempo en una escuela acreditada o programa de capacitación laboral?"
    exempt: false   # counts toward hours requirement, not an exemption
    explanation_key: "counts_as_hours_student"

  - id: age_exempt_senior
    question_en: "Are you 65 or older?"
    question_es: "¿Tiene 65 años o más?"
    exempt: true
    explanation_key: "exempt_age_senior"

  - id: age_exempt_young
    question_en: "Are you under 19?"
    question_es: "¿Tiene menos de 19 años?"
    exempt: true
    explanation_key: "exempt_age_young"

  - id: medically_frail
    question_en: "Has a doctor certified that you are medically frail?"
    question_es: "¿Un médico ha certificado que usted es médicamente frágil?"
    exempt: true
    explanation_key: "exempt_medically_frail"

  - id: domestic_violence
    question_en: "Are you a survivor of domestic violence currently receiving protective services?"
    question_es: "¿Es sobreviviente de violencia doméstica y actualmente recibe servicios de protección?"
    exempt: true
    explanation_key: "exempt_domestic_violence"

  - id: tribal
    question_en: "Are you a member of a federally recognized tribe?"
    question_es: "¿Es miembro de una tribu reconocida federalmente?"
    exempt: true
    explanation_key: "exempt_tribal"

explanation_keys:
  exempt_disability:
    en: "Based on your answers, you appear to qualify for a disability exemption. You are not required to meet the work requirement. You should still renew your coverage every 6 months."
    es: "Según sus respuestas, parece que califica para una exención por discapacidad. No está obligado/a a cumplir el requisito de trabajo. Debe renovar su cobertura cada 6 meses."
  exempt_caregiver:
    en: "Based on your answers, you appear to qualify for a caregiver exemption."
    es: "Según sus respuestas, parece que califica para una exención como cuidador/a."
  # ... (remaining keys follow same pattern)

not_exempt:
  en: "Based on your answers, you do not appear to qualify for an exemption. You will need to meet the 80-hour-per-month requirement (or $580/month in earnings). An official navigator can review your situation."
  es: "Según sus respuestas, no parece que califique para una exención. Deberá cumplir el requisito de 80 horas por mes (o $580/mes en ingresos). Un navegador oficial puede revisar su situación."
```

**Engine logic (pseudocode):**
```
load categories from YAML
for each category where answers[category.id] == True:
    if category.exempt == True:
        matched_categories.append(category.id)
if matched_categories:
    return ExemptionResult(exempt=True, matched=matched_categories)
else:
    return ExemptionResult(exempt=False, matched=[])
```

The engine never calls any LLM. After the engine returns, `main.py` calls `llm.client.generate()` with the `ExemptionResult` and the `explanation_key` to produce a warm, plain-language explanation. The raw determination (exempt/not exempt) is always driven by the YAML.

---

## 7. Citation Schema

Every chunk stored in Chroma carries the following metadata fields:

| Field | Type | Description |
|---|---|---|
| `source_id` | string | Stable slug, e.g. `"cms-1115-waiver-ny"` |
| `source_title` | string | Human-readable document name |
| `source_title_es` | string | Spanish title |
| `section` | string | Section or heading name within the doc |
| `page` | int or null | Page number (null for web pages) |
| `url` | string | Canonical public URL |
| `ingested_at` | ISO-8601 date | When this version was ingested |

**Citation display rules:**
- Every chat answer renders a "Sources" block below the answer text.
- Each citation shows: `[Document title, Section name, p. N]` as a hyperlink to `url`.
- If `page` is null, show just `[Document title, Section name]`.
- Spanish answers show `source_title_es` if present, otherwise `source_title`.
- If the retriever returns no chunks above the similarity threshold, the answer is replaced entirely by the "no official source" fallback.

**`data/sources.yaml` format** (corpus manifest):
```yaml
sources:
  - id: hr1-pl119-21-medicaid
    title: "H.R. 1 (Public Law 119-21) — Medicaid Community Engagement Section"
    title_es: "H.R. 1 (Ley Pública 119-21) — Sección de Participación Comunitaria de Medicaid"
    url: "TODO"          # fill in official govinfo.gov or congress.gov URL
    local_path: "data/raw/hr1-pl119-21-medicaid.pdf"
    type: pdf

  - id: cms-community-engagement-guidance
    title: "CMS Guidance on Medicaid Community Engagement"
    title_es: "Guía de CMS sobre Participación Comunitaria en Medicaid"
    url: "TODO"          # fill in official CMS.gov or Medicaid.gov URL
    local_path: "data/raw/cms-community-engagement-guidance.pdf"
    type: pdf

  - id: nydoh-work-requirement
    title: "NY DOH — Medicaid Work Requirement Pages"
    title_es: "DOH de NY — Páginas sobre el Requisito de Trabajo de Medicaid"
    url: "TODO"          # fill in official health.ny.gov URL
    local_path: "data/raw/nydoh-work-requirement.pdf"
    type: html           # web page — Docling will fetch and parse

  - id: nystateofhealth-renewal
    title: "NY State of Health — Renewal Information"
    title_es: "NY State of Health — Información de Renovación"
    url: "TODO"          # fill in official nystateofhealth.ny.gov URL
    local_path: "data/raw/nystateofhealth-renewal.pdf"
    type: html

  - id: 42-cfr-435-916
    title: "42 CFR § 435.916 — Periodic Renewal of Medicaid Eligibility"
    title_es: "42 CFR § 435.916 — Renovación Periódica de Elegibilidad de Medicaid"
    url: "TODO"          # fill in official eCFR.gov URL
    local_path: "data/raw/42-cfr-435-916.pdf"
    type: pdf
```

New sources are added to `sources.yaml` and `ingest.py` is re-run to rebuild the Chroma store.

---

## 8. Guardian Call Sequence

```
POST /api/chat received
│
├─ 1. guardian.check_harm(user_question)
│      model: granite-guardian-3-2b (or as configured)
│      input: { "question": "..." }
│      if result.passed == False:
│          return 400 { "error": "safe_fallback", "message": SAFE_MSG }
│          (no LLM call, no embeddings)
│
├─ 2. retriever.retrieve(question, top_k=5)
│
├─ 3. llm.client.generate(question, chunks)   ← Granite 4
│
├─ 4. guardian.check_groundedness(answer, chunks)
│      model: granite-guardian-3-2b
│      input: { "response": "...", "context": [chunk.text, ...] }
│      if result.passed == False:
│          answer_en = SAFE_MSG_GROUNDED
│          answer_es = SAFE_MSG_GROUNDED_ES
│          guardian_passed = False
│      else:
│          guardian_passed = True
│
└─ 5. if guardian_passed:
│       llm.client.generate(question_es_prompt, chunks)  ← ES answer
│   else:
│       answer_es = SAFE_MSG_GROUNDED_ES
│
└─ 6. return ChatResponse
```

**Safe fallback message (EN):**
> "I wasn't able to generate a verified answer for your question. Please visit [NY State of Health](https://nystateofhealth.ny.gov) or call 1-855-355-5777 to speak with a certified navigator."

The safe fallback is hardcoded in `config.py` (both EN and ES) so it is never generated by the LLM.

---

## 9. Day-by-Day Build Order (Dec 3 – Dec 8, 2026)

> All coding and deployment finishes by end of Dec 8.
> Dec 9 is reserved for the 40-question eval run, 3-minute demo video, slides, and submission.

### Day 1 — Dec 3: Project scaffold and config
**Goal:** Runnable skeleton with no business logic yet.
- [ ] Init `pyproject.toml` with uv, declare dependencies: fastapi, uvicorn, pydantic-settings, chromadb, docling, ibm-watsonx-ai, ruff, pytest
- [ ] `src/config.py` — pydantic-settings class with `LLM_PROVIDER` (`watsonx`/`ollama`/`auto`, default `auto`), all watsonx keys, `OLLAMA_URL`, `GRANITE_FALLBACK_MODEL`, `LLM_TIMEOUT_SECONDS`
- [ ] `src/main.py` — FastAPI app, three stub routes returning 501
- [ ] `static/index.html` — single-page shell with nav tabs (Chat, Exemption, Tracker), EN/ES toggle button, amber "⚡ backup mode" badge element (hidden by default)
- [ ] `static/i18n.js` — initial EN and ES strings for nav, placeholders, backup mode badge text
- [ ] `Dockerfile` — Python 3.11, copies static + src + data, `CMD uvicorn src.main:app`
- [ ] `.env.example` — all config keys documented including `LLM_PROVIDER`
- [ ] `ruff check .` passes on empty project

### Day 2 — Dec 4: Ingestion pipeline
**Goal:** Chroma vector store built from the five official sources.
- [ ] `data/sources.yaml` — populate all five entries (URLs filled in by user before ingestion)
- [ ] `src/rag/embedder.py` — calls granite-embedding-multilingual via watsonx.ai
- [ ] `src/ingest/ingest.py` — Docling load → chunk (500 tokens, 50 overlap) → embed → Chroma write with metadata
- [ ] Run ingestion locally once URLs are filled in, verify chunks stored with correct metadata
- [ ] Commit `data/chroma_db/` to repo
- [ ] `tests/test_rag.py` — test retriever returns chunks for a sample query

### Day 3 — Dec 5: RAG retriever + LLM client with fallback
**Goal:** `/api/chat` returns a real grounded answer; fallback to Ollama fires when watsonx times out.
- [ ] `src/rag/retriever.py` — load Chroma, query, return `list[Chunk]`
- [ ] `src/llm/client.py` — implement `auto` provider logic: try watsonx.ai → on timeout/error retry with Ollama `granite4:micro`; return `GenerateResult(text, backup_mode)`
- [ ] Wire `POST /api/chat` in `main.py` (without Guardian yet); include `backup_mode` in response
- [ ] `static/app.js` — show/hide backup mode badge based on `backup_mode` field
- [ ] Manual test: ask a question, verify answer cites a real source; simulate watsonx timeout, verify fallback fires and badge appears
- [ ] `tests/test_rag.py` — add retriever integration test; add client test mocking watsonx timeout

### Day 4 — Dec 6: Guardian integration + citation rendering
**Goal:** Every answer is Guardian-checked; citations appear in the UI.
- [ ] `src/llm/guardian.py` — `check_harm` and `check_groundedness`
- [ ] Wire Guardian into `/api/chat` per Section 8 sequence
- [ ] `static/app.js` — chat tab: send question, render answer + citations block + safe fallback if guardian_passed=false
- [ ] `tests/test_guardian.py` — test harm pass/fail, groundedness pass/fail with mock chunks

### Day 5 — Dec 7: Exemption checker + rules engine
**Goal:** Exemption checker works end to end, AI explains result.
- [ ] `src/rules/exemption_rules.yaml` — all categories from Section 6
- [ ] `src/rules/engine.py` — deterministic evaluator
- [ ] Wire `POST /api/check-exempt` in `main.py`
- [ ] `static/app.js` — exemption tab: render yes/no form from API-provided questions, submit, show result + AI explanation
- [ ] `tests/test_rules.py` — test every exemption category and the not-exempt path

### Day 6 — Dec 8: Hours tracker, .ics export, Spanish, polish, deploy
**Goal:** All four features work bilingually; app is live on Hugging Face by end of day.
- [ ] `static/app.js` — hours tracker tab: log entries to localStorage, running total, progress bar toward 80 hrs, earnings vs $580 toggle
- [ ] `.ics` generation client-side: reporting date + 6-month renewal date, download link
- [ ] `static/i18n.js` — complete all EN and ES strings
- [ ] Language toggle wires up: re-renders all UI strings + re-fetches answer in active language
- [ ] End-to-end smoke test across all three tabs in both languages
- [ ] `tests/test_api.py` — FastAPI TestClient tests for all three endpoints
- [ ] Final `ruff check .` and `pytest` pass
- [ ] Build and test Docker image locally
- [ ] Push to Hugging Face Space (Docker), set secrets in HF UI
- [ ] Verify live Space works end to end

### Day 7 — Dec 9: Eval, video, slides, submission
**Goal:** Submission package complete and submitted.
- [ ] Run the 40-question EVAL.md set against the live Space; record pass/fail in the evaluation log table
- [ ] Record 3-minute demo video (screen capture of live Space, both languages, all three tabs)
- [ ] Create submission slides (problem → solution → stack → demo → impact)
- [ ] Update README with demo link, stack badges, IBM AI challenge tag
- [ ] Submit to IBM AI Builders Challenge

---

## 10. Sub-Tasks for Agent Mode

Each subtask below maps to one day's work. When switching to Agent mode, create one `start_subtask` per item.

| # | Sub-Task | Day | Status |
|---|---|---|---|
| 1 | Project scaffold and config | Dec 3 | [ ] pending |
| 2 | Ingestion pipeline | Dec 4 | [ ] pending |
| 3 | RAG retriever and LLM client with fallback | Dec 5 | [ ] pending |
| 4 | Guardian integration and citation rendering | Dec 6 | [ ] pending |
| 5 | Exemption checker and rules engine | Dec 7 | [ ] pending |
| 6 | Hours tracker, .ics, bilingual polish, deploy | Dec 8 | [ ] pending |
| 7 | Eval run, video, slides, submission | Dec 9 | [ ] pending |
