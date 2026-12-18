# BriefReady Sigma — Evidence-Backed Project Briefs

**Team:** QuadStack | **Event:** CodeCrafters India 2026 — Round 3 Final  
**Live app:** https://briefready-quadstack.onrender.com  
**Repository:** https://github.com/nevedarshan19-sketch/briefready-quadstack

BriefReady Sigma turns a vague client message into a reviewable project brief, a deliverables checklist, and a prioritized clarification workflow. It runs fully deterministically without an AI key, and optionally adds server-side AI suggestions that must pass the same evidence checks.

> **Core promise:** no invented requirements. Every confirmed or unclear finding carries an exact `original_text[start:end]` quote, and client clarifications are attributed as `user-provided` without modifying the original request.

---

## What is new in Round 3

| Area | Round 2 | Round 3 (Sigma) |
| --- | --- | --- |
| ScopeRadar | 8 product categories, flat average | **8 business categories, weighted and explainable** |
| Categories | Features, Design, Budget, Timeline… | **Objective & Business Goals, Target Users, Functional Requirements, UI/UX, Technical & Integrations, Data/Security/Privacy, Deliverables & Acceptance, Timeline/Budget/Constraints** |
| Contradictions | Fixed feature vocabulary only | **Generalized cross-sentence contradiction detection** |
| ClarifyLoop | Client-side echo only | **Server-side link → re-evaluate → update brief → change log → version history** |
| Languages | English regex | **Adds ₹ amounts and light Hinglish cues** |
| Tests | 11 tests, 6 labelled cases | **20 tests, 10 labelled cases, measured metrics** |
| Exports | AI suggestions excluded | **AI suggestions + ClarifyLoop history included** |

See [`docs/round3_improvements.md`](docs/round3_improvements.md) for the full history and [`docs/round4_final.md`](docs/round4_final.md) for the final QA hardening pass.

### Final QA hardening (submission pass)

- **ClarifyLoop answer lifecycle:** every answer is explicitly classified as `Unanswered`, `Answered`, `Needs Review`, or `Resolved` in the UI, history, and all exports. Irrelevant answers are recorded for human review but never inflate coverage.
- **Stricter input limits:** `/api/clarify` now validates `original_text` (5–10,000 chars), question text (≤500), category (≤100), answers (≤2,000), item count (≤50), and total payload (≤60,000 chars) with consistent JSON errors.
- **Consistent failure envelope:** unexpected server errors return `500 INTERNAL_ERROR` JSON without echoing request text or internal details.
- **Complete exports:** TXT, Markdown, and print-PDF exports now include the verbatim original request, weighted ScopeRadar coverage, remaining questions with statuses, unresolved items clearly marked **Not confirmed**, and ClarifyLoop history with status.
- **Deduplicated conflicts:** overlapping feature patterns (`Online payments` vs `Payments`) no longer create duplicate conflict findings.
- **Full demo sample:** `Clinic Booking Platform (Full Demo)` exercises ambiguity, linked evidence, a dual-evidence payment conflict, gaps, clarification, rescoring, and export.
- **48 automated tests** (up from 42) cover the new validation, review-only answers, conflict deduplication, export contract, error envelope, and demo sample.

---

## The eight ScopeRadar categories

Weights sum to 100, so the overall score is a true weighted percentage rather than a flat average.

| Category | Weight | What it checks |
| --- | ---: | --- |
| Objective & Business Goals | 15 | Product type plus the business outcome |
| Target Users | 10 | Who the product is for |
| Functional Requirements | 20 | Features, pages, roles, platforms |
| UI/UX | 10 | Visual style, references, accessibility |
| Technical & Integrations | 10 | Stack, hosting, APIs, payment gateways |
| Data, Security & Privacy | 10 | Data handling, compliance, security |
| Deliverables & Acceptance | 15 | Concrete outputs, revisions, sign-off |
| Timeline, Budget & Constraints | 10 | Budget, deadline, exclusions, limits |

**Explainable partial score:** a covered category with `n` unresolved gaps scores `max(25, 100 − 25n)`. A category with no coverage but an unclear statement scores `40`; a fully missing category scores `0`. Resolving one gap immediately improves the score.

---

## Why BriefReady wins

1. **EvidenceLock.** Every `Confirmed` and `Unclear` finding points to an exact substring. `Missing` findings are forbidden from inventing a quote. Conflicting statements preserve both quotes in `additional_evidence`.
2. **Negation and exclusion safety.** `"Online payments are not required"` becomes an exclusion and never enters the checklist. `"Include payments. Remove payments."` becomes an Unclear finding with dual evidence.
3. **Generalized contradictions.** The engine compares positive and negative clauses across a long request, so contradictions outside the fixed feature list are still caught (e.g. `"supports user profiles"` vs `"should not have profiles"`).
4. **Full ClarifyLoop.** A client answer is linked to its question and open findings, the analysis is re-run, the brief and ScopeRadar are updated, a before/after change log is returned, and the UI keeps an append-only history. `original_text` is never mutated. Answers that do not address the question are marked `Needs Review` and excluded from coverage.
5. **Rule-based, optional AI.** The deterministic core always works. AI candidates must pass the same exact-quote and context checks, stay in `ai_suggestions`, and never override rules. If AI is unconfigured or fails, the API falls back cleanly.
6. **Responsible design.** Zero server-side request storage, bounded input (`5–10,000` chars plus per-answer limits), XSS-safe DOM rendering, and accessible text + color status badges.
7. **Explainable, judge-ready exports.** TXT, Markdown, and print-ready PDF carry the untouched original request, weighted category table, evidence quotes with offsets, unresolved items marked **Not confirmed**, and full ClarifyLoop status history.

---

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Open <http://127.0.0.1:8000/> for the workspace or <http://127.0.0.1:8000/docs> for Swagger.

### Optional AI configuration

The deterministic app needs **no** AI key. To enable optional AI suggestions, set server-side environment variables only:

```bash
export BRIEFREADY_AI_PROVIDER=gemini          # gemini | openai | anthropic
export BRIEFREADY_AI_API_KEY=your-key-here
export BRIEFREADY_AI_MODEL=gemini-3.5-flash-lite
export BRIEFREADY_AI_TIMEOUT=12.0
```

Never put the key in `static/` or commit it. See [`.env.example`](.env.example). If the key is absent, `/api/health` reports `ai_configured: false` and reviews still work.

---

## Tests and measured results

```bash
python -m pytest -q
python -m unittest discover -s tests -v
python -m tests.measure_round3 > docs/round3_metrics.json
node --check static/app.js
```

Measured locally on Python 3.11 (see [`docs/testing_report.md`](docs/testing_report.md) and the generated [`docs/round3_metrics.json`](docs/round3_metrics.json)):

- **48/48 automated tests pass** (`pytest` reports 48 passed plus 31 subtests; `unittest` reports 48 OK).
- **13/13 labelled request cases pass.**
- **0 EvidenceLock violations** across all labelled cases and samples.
- **7/7 public samples** reviewed successfully; 90 findings checked.
- **Every sample clarification** preserved `original_text`; deltas `[6, 5, 0, 3, 5, 11, 5]` with measured question-relevant answers.
- Local review latency: mean **2.35 ms**, median **2.00 ms**, max **5.70 ms** (deterministic rules only).

These numbers are produced by the script, not hardcoded. `gym_app` legitimately shows `+0` on its first reinforced feature answer because its Functional Requirements category was already at that coverage band; the answer still resolves the question and preserves the original text.

---

## API at a glance

| Endpoint | Purpose | Key limits / behavior |
| --- | --- | --- |
| `GET /api/health` | Service, NLP engine, AI config state, limits | Never returns keys; reports `stores_requests: false` |
| `GET /api/samples` | Seven demo requests incl. `clinic_demo` | Stateless fixtures served for the UI |
| `POST /api/review` | EvidenceLock findings, brief, checklist, questions, ScopeRadar | `text` 5–10,000 chars; optional `use_ai: false` |
| `POST /api/clarify` | Apply answers, re-score, return change log | `original_text` 5–10,000; ≤50 answers; answer ≤2,000; question ≤500; total ≤60,000 chars |

Errors always use `{ "error_code", "message", "detail" }` with `400` (input/content), `413` (size), `422` (schema), or `500 INTERNAL_ERROR` (unexpected, no request text echoed). Full contract: [`API_CONTRACT.md`](API_CONTRACT.md).

---

## Deployment (Render)

The live service is a single Render web service running:

```bash
uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

Static assets are served same-origin, so there is no CORS setup. `render.yaml` documents the intended service configuration. Follow [`docs/deployment_checklist.md`](docs/deployment_checklist.md) to verify a deployment.

Health check: `GET /api/health` returns:

```json
{
  "status": "ok",
  "service": "BriefReady API",
  "version": "1.0.0",
  "spacy_active": false,
  "nlp_engine": "regex_fallback",
  "ai_configured": true,
  "ai_provider": "gemini",
  "ai_model": "gemini-3.5-flash-lite",
  "max_request_chars": 10000,
  "stores_requests": false
}
```

---

## Documentation

- [`docs/architecture.md`](docs/architecture.md) — system design and invariants
- [`API_CONTRACT.md`](API_CONTRACT.md) — request/response contract
- [`docs/round3_improvements.md`](docs/round3_improvements.md) — Round 3 changes and rationale
- [`docs/round4_final.md`](docs/round4_final.md) — final QA pass, validation, exports, demo sample, limitations
- [`docs/testing_report.md`](docs/testing_report.md) — measured test results
- [`docs/demo_script.md`](docs/demo_script.md) — 5-minute demo runbook
- [`docs/deployment_checklist.md`](docs/deployment_checklist.md) — live verification steps
- [`docs/contribution_log.md`](docs/contribution_log.md) — declared file ownership
- [`docs/ai_tools_used.md`](docs/ai_tools_used.md) — AI tools disclosure
- [`docs/PROJECT_DOCUMENTATION.md`](docs/PROJECT_DOCUMENTATION.md) — consolidated project report

---

## Project structure

```
app/
  main.py             FastAPI routes, validation, static hosting
  schemas.py          Pydantic contract and EvidenceSpan invariants
  categories.py       Canonical 8 categories, weights, legacy aliases
  analysis_engine.py  EvidenceLock, ScopeRadar, contradictions, detectors
  analysis_bridge.py  Pluggable engine hook + baseline fallback
  clarify_loop.py     Full server-side ClarifyLoop re-evaluation
  ai_step.py          Optional multi-provider AI + EvidenceLock gate
  nlp_helper.py       spaCy when available, regex fallback
  output_builder.py   Brief, checklist, and question assembly
static/               Vanilla HTML/CSS/JS workspace
tests/                Automated, labelled, and measurement suites
docs/                 Architecture, testing, demo, deployment, disclosures
```

---

## Team and verified ownership

Ownership is declared by the team and corresponds to file-level contributions in this repository. We do not publish unverified time or percentage claims.

- **Aditya Deshmukh** — Interface: `static/index.html`, `static/styles.css`, `static/app.js` (workspace, evidence highlighting, editable brief, ClarifyLoop UI, exports).
- **Darshan Bhoge** — Analysis: `app/analysis_engine.py`, `app/analysis_bridge.py` (EvidenceLock, ScopeRadar, contradiction detection, question generation).
- **Darshan Neve** — Backend/Output: `app/main.py`, `app/schemas.py`, `app/categories.py`, `app/output_builder.py`, `app/clarify_loop.py`, `app/nlp_helper.py`, `app/ai_step.py`, `API_CONTRACT.md`.
- **Danish Shaikh (Team Leader)** — QA, deployment, docs: `tests/`, `render.yaml`, `docs/`, release coordination.

All members reviewed integration behavior and edge cases before submission.
