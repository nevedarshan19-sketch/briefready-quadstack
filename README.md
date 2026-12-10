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

See [`docs/round3_improvements.md`](docs/round3_improvements.md) for the full list and [`docs/testing_report.md`](docs/testing_report.md) for measured results.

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
4. **Full ClarifyLoop.** A client answer is linked to its question and open findings, the analysis is re-run, the brief and ScopeRadar are updated, a before/after change log is returned, and the UI keeps an append-only history. `original_text` is never mutated.
5. **Rule-based, optional AI.** The deterministic core always works. AI candidates must pass the same exact-quote and context checks, stay in `ai_suggestions`, and never override rules. If AI is unconfigured or fails, the API falls back cleanly.
6. **Responsible design.** Zero server-side request storage, bounded input (`5–10,000` chars), XSS-safe DOM rendering, and accessible text + color status badges.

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
python -m unittest discover -s tests -v
python -m tests.measure_round3
```

Measured locally on Python 3.11 (see [`docs/testing_report.md`](docs/testing_report.md) and the generated [`docs/round3_metrics.json`](docs/round3_metrics.json)):

- **20/20 automated tests pass.**
- **10/10 labelled request cases pass.**
- **0 EvidenceLock violations** across all labelled cases and samples.
- **6/6 public samples** reviewed successfully; 74 findings checked.
- **Every sample clarification** preserved `original_text` and produced a positive coverage delta.
- Local review latency: mean **2.04 ms**, median **1.83 ms**, max **5.04 ms** (deterministic rules only).

These numbers are produced by the script, not hardcoded.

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
- [`docs/round3_improvements.md`](docs/round3_improvements.md) — what changed and why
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
