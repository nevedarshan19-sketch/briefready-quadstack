# Team Contribution Log

**Team:** QuadStack | **Event:** CodeCrafters India 2026

| Member | Primary Role | Key Deliverables & Files Owned |
| --- | --- | --- |
| **Aditya Deshmukh** | Interface (Frontend) | Side-by-side workspace layout, light/dark theme toggle, EvidenceLock click-to-highlight & offset inspector, editable brief `[user-provided]` attribution, ClarifyLoop Lite UI, TXT / Markdown / Print-PDF export (`static/index.html`, `static/styles.css`, `static/app.js`). |
| **Darshan Bhoge** | Analysis Logic | Deterministic rule engine across 8 ScopeRadar decision categories, EvidenceLock exact substring spans, clause-scoped negation & uncertainty detection, dual-quote conflict detection, and High/Medium/Low question generation (`app/analysis_engine.py`, `app/analysis_bridge.py`). |
| **Darshan Neve** | Backend & Output | FastAPI endpoints (`/api/health`, `/api/samples`, `/api/review`, `/api/clarify`), Pydantic models & EvidenceSpan validators, StructuredBrief & checklist output builder, light NLP helper with spaCy/regex fallback, multi-provider optional AI step with EvidenceLock & fallback (`app/main.py`, `app/schemas.py`, `app/config.py`, `app/output_builder.py`, `app/nlp_helper.py`, `app/ai_step.py`, `API_CONTRACT.md`). |
| **Danish Shaikh (Team Leader)** | QA, Deployment & Docs | Labelled evaluation suite (`tests/labelled_requests.json`), end-to-end automated tests (`tests/test_complete.py`), sample request benchmarks (`tests/sample_requests.md`), Render blueprint configuration (`render.yaml`), repository coordination, and architecture/disclosure docs (`docs/`). |

All team members collaborated on integration testing, edge-case reviews, and presentation readiness.
