# Team Contribution Log — Round 3

**Team:** QuadStack | **Event:** CodeCrafters India 2026 — Round 3 Final

Ownership below is declared by the team and corresponds to file-level contributions in this repository. We intentionally avoid unverified time or percentage claims.

| Member | Role | Round 3 deliverables & files |
| --- | --- | --- |
| **Aditya Deshmukh** | Interface (Frontend) | Side-by-side workspace, evidence highlighting, editable brief with new business fields, full ClarifyLoop UI (answer → re-evaluate → change toast → append-only history panel), updated category descriptions, and TXT/Markdown/PDF exports that now include AI suggestions and ClarifyLoop history (`static/index.html`, `static/styles.css`, `static/app.js`). |
| **Darshan Bhoge** | Analysis (Intelligence) | Migration to the 8 weighted business categories, new Target Users / Technical & Integrations / Data-Security-Privacy detectors, generalized cross-sentence contradiction detection with negation binding, and evidence-preserving question generation (`app/analysis_engine.py`, `app/analysis_bridge.py`). |
| **Darshan Neve** | Backend & Output | Canonical category/weight module, weighted ScopeRadar contract, `StructuredBrief` expansion, field-driven output builder, full server-side ClarifyLoop (`app/clarify_loop.py`), batch/legacy clarify API, AI category normalization and EvidenceLock gate, ₹ + Hinglish NLP cues, and documentation (`app/main.py`, `app/schemas.py`, `app/categories.py`, `app/output_builder.py`, `app/clarify_loop.py`, `app/nlp_helper.py`, `app/ai_step.py`, `API_CONTRACT.md`). |
| **Danish Shaikh (Team Leader)** | QA, Deployment & Docs | Expanded suite to 20 automated tests and 10 labelled cases, reproducible metrics script (`tests/measure_round3.py`), measured testing report, demo script, deployment checklist, Render coordination, and release verification (`tests/`, `render.yaml`, `docs/`). |

All members reviewed integration behavior, edge cases, and the final demo flow before submission.
