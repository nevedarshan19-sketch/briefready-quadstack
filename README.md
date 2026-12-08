# BriefReady — Evidence-Backed Project Briefs

**Team:** Quadstack | **Event:** CodeCrafters India 2026  
**Team Members & Ownership:**
- **Aditya Deshmukh** — Interface (Frontend): Side-by-side workspace (`static/index.html`, `static/styles.css`, `static/app.js`), exact-quote evidence highlighting, editable brief with `[user-provided]` tags, ClarifyLoop Lite, copy & plain-text export.
- **Darshan Bhoge** — Analysis (Intelligence): Deterministic rules, **EvidenceLock** (exact substring verification + clause-scoped negation, uncertainty, and conflict detection), and **ScopeRadar** 8-category completeness scoring (`app/analysis_engine.py`).
- **Darshan Neve** — Backend / Output: FastAPI & Pydantic API contract (`app/main.py`, `app/schemas.py`), request validation & standardized errors, output builder (`app/output_builder.py`), light NLP (`app/nlp_helper.py` with `spaCy` + regex fallback), optional server-side AI with EvidenceLock & rule fallback (`app/ai_step.py`), and same-origin static hosting.
- **Danish Shaikh (Team Leader)** — Reliability, QA & Delivery: Labelled test set (`tests/labelled_requests.json`), end-to-end test suite (`tests/test_complete.py`), Render single-service deployment (`render.yaml`), and documentation.

## Why BriefReady Wins
1. **Zero Hallucinated Requirements (EvidenceLock):** Every `Confirmed` and `Unclear` finding carries an exact character-offset `EvidenceSpan` verified against `original_text[start:end] == quote`. `Missing` items never invent quotes.
2. **Negation, Uncertainty & Conflict Safe:** `"Online payments are not required"` is classified as an **Exclusion** (never added to the deliverables checklist). `"Include payments. Remove payments."` is flagged as **Unclear** with a High-priority client question.
3. **Rule-Based Core, Optional AI:** Works 100% deterministically without any AI key. When Optional AI Mode is enabled, AI candidates must pass EvidenceLock, stay in a separate review queue, and never override rules.
4. **Side-by-Side Workspace + ClarifyLoop Lite:** Clicking any finding highlights its exact phrase in the untouched original request. Answers to client questions can be applied via ClarifyLoop Lite (`POST /api/clarify`) with `[user-provided]` attribution while keeping original evidence intact.
5. **Responsible Design:** Zero server-side request storage or logging, bounded input size (`5`–`10,000` chars), XSS-safe DOM text rendering, and accessible status badges (text + color).

## Quick Start
```bash
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```
Open `http://127.0.0.1:8000/` in your browser (or `http://127.0.0.1:8000/docs` for Swagger API docs).

## Running Tests & Labelled Evaluation
```bash
python -m unittest discover -s tests -v
```
- **Verified Results:** 11/11 unit and regression tests pass (including all 6 labelled test cases in `tests/labelled_requests.json`: clear+negation, ambiguous gym app, bakery exclusions/flexible budget, conflicting payments with dual-quote EvidenceLock, unstated-assumptions check on `"Build an online store."`, Round 1 worked example `"Build a modern website quickly"` with High/Medium/Low question priorities, and invalid/boundary input rejection).

## Deployment (Render)
Deploy as a single web service using `render.yaml` (`uvicorn app.main:app --host 0.0.0.0 --port $PORT`). Same-origin hosting eliminates CORS complexity. See `docs/architecture.md`, `docs/ai_tools_used.md`, and `docs/contribution_log.md` for details.
