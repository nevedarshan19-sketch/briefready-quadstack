# BriefReady Sigma — Project Documentation

**Team:** QuadStack  
**Event:** CodeCrafters India 2026 — Round 3 Final  
**Live app:** https://briefready-quadstack.onrender.com  
**Repository:** https://github.com/nevedarshan19-sketch/briefready-quadstack  
**Date:** 10 December 2026

---

## 1. Executive summary

BriefReady Sigma converts a vague client request into an evidence-backed project brief, a deliverables checklist, a weighted ScopeRadar report, and a complete clarification workflow.

The core problem is not writing text — it is deciding what is actually known. Most tools summarize a request and quietly fill gaps with assumptions. BriefReady does the opposite:

- every confirmed or unclear finding points to an exact quote in the original request;
- missing decisions are shown as missing, never invented;
- contradictions are surfaced with both quotes;
- client answers are attributed as `user-provided` and the original text is never modified;
- coverage is scored across eight business categories with explicit weights.

The deterministic engine works with no AI key. Optional AI suggestions must pass the same exact-quote gate and never override rule results.

---

## 2. Problem and approach

A typical client message mixes confirmed facts, vague adjectives, exclusions, and contradictions:

> “Build a modern restaurant website with online booking. Budget is Rs 15,000. Deliver it ASAP. Online payments are not required.”

A naive summary might list “online payments” as a feature. BriefReady classifies it as an exclusion because the clause is negated. It flags “modern” and “ASAP” as unclear, asks targeted questions, and keeps the exact source spans for review.

The approach has four layers:

1. **EvidenceLock** — exact substring verification for every claim.
2. **Rule-based extraction** — deterministic, testable, explainable.
3. **Weighted ScopeRadar** — business coverage, not a flat checklist.
4. **ClarifyLoop** — link answers, re-evaluate, show changes, preserve history.

---

## 3. System architecture

```
Browser (static/)
   │  POST /api/review
   ▼
FastAPI (app/main.py)
   ├── validation & bounds
   ├── NLP helper (spaCy optional, regex fallback)
   ├── analysis engine (EvidenceLock + ScopeRadar + contradictions)
   ├── optional AI (EvidenceLock-gated, isolated queue, fallback)
   └── output builder (brief, checklist, ranked questions)

   │  POST /api/clarify
   ▼
ClarifyLoop (app/clarify_loop.py)
   ├── link answer → question + field + open findings
   ├── re-run analysis and remove resolved gaps
   ├── recompute weighted ScopeRadar
   ├── update brief and remaining questions
   └── return a change log + version (client keeps history)
```

The service is a single FastAPI process serving the API and static assets same-origin. There is no database and no server-side request storage.

---

## 4. Modules

### 4.1 EvidenceLock

- `original_text[start:end] == quote` for every `Confirmed` and `Unclear` finding.
- `Missing` findings cannot attach a quote.
- Conflicts preserve both spans in `additional_evidence`.
- The same gate validates AI candidates.

### 4.2 ScopeRadar

Eight business categories with weights summing to 100:

| Category | Weight |
| --- | ---: |
| Objective & Business Goals | 15 |
| Target Users | 10 |
| Functional Requirements | 20 |
| UI/UX | 10 |
| Technical & Integrations | 10 |
| Data, Security & Privacy | 10 |
| Deliverables & Acceptance | 15 |
| Timeline, Budget & Constraints | 10 |

Overall score is the weighted mean. Partial scoring is explainable: a covered category with `n` unresolved gaps scores `max(25, 100 − 25n)`. Resolving one gap improves the score immediately. The initial analysis and ClarifyLoop use one shared scorer, so an answer can never lower coverage. An empty category is always `missing`/`0`; a category covered only by clarification answers is `partial` at `75`, never a false `100`. Categories distinguish `complete`, `partial`, `unclear`, and `missing`, and each carries `why_it_matters` plus a deterministic `coverage_explanation`.

Project-type context is inferred only from explicit request wording: `website`, `application`, `logo_design`, `mixed`, or `unknown`. It is additive, deterministic, and never changes coverage. High-priority questions gain a concise `Scope context:` sentence for the detected type, and `project_type_reason` quotes the wording that supports the classification.

Exclusion-aware parsing treats negated wording (`Do not build…`, `Not required.`, `Exclude…`, `No need for…`, `Out of scope.`, `Without…`, `Not yet.`) as a first-class decision. Excluded items keep their own exact evidence, appear in `brief.exclusions`, never define the project type, never appear in the checklist, are reported in `excluded_count`, and are never counted as missing requirements or as positive coverage.

### 4.2a Mobile-domain questions

For mobile requests the engine asks about decisions that actually change an app build:
trainer/client roles, workout log fields, chat scope, account permissions,
notifications, workout history and progress, iOS/Android release acceptance,
integrations and app architecture, data privacy, and the real delivery date.
Website page, hosting, menu, and catalogue questions are suppressed unless the
request positively includes a website. Questions already answered by the request
are not asked again, duplicate questions are removed, and each question keeps a
`why_it_matters` explanation.

### 4.3 Contradiction detection

The engine compares positive and negative clauses across the whole request. Negation binds to its object, so `"Patients should not have profiles"` negates `profiles`, not `patients`. A keyword that appears in both polarities produces an Unclear finding with dual exact evidence and a High-priority question.

### 4.4 ClarifyLoop

The full ten-step cycle: generate, prioritize, edit, client response, save, link, re-evaluate, update brief, show changes, preserve history. The server is stateless; history is append-only in the browser. `original_text` is never mutated. Answers are tagged `source: "user_provided"` and carry no quote/offset fields, so they can never masquerade as original evidence. The response separates `original_requirements` (exact original quotes), `clarification_answers`, `unresolved_decisions`, and `recommendations` (`recommendation_only`, never confirmed). Exact duplicate answers are applied once; two different answers to the same question are reported in `conflicting_answers` without double-counting coverage.

### 4.5 Optional AI

Gemini, OpenAI, or Anthropic can be called server-side. AI candidates must contain an exact quote from the request, are normalized to the canonical categories, appear in `ai_suggestions` with `needs_review: true`, and never override rules. Missing keys, provider errors, timeouts, and candidates that fail EvidenceLock all fall back cleanly to rules and are reported in metadata.

### 4.6 Frontend

A vanilla HTML/CSS/JS workspace: original text on the left, clickable findings with exact highlighting, an editable brief with `user-provided` attribution, a deliverables checklist, prioritized questions, ClarifyLoop history, and TXT/Markdown/PDF exports.

---

## 5. API surface

- `GET /api/health` — status, NLP engine, AI configuration, limits, privacy flags.
- `GET /api/samples` — public sample requests.
- `POST /api/review` — full analysis.
- `POST /api/clarify` — full ClarifyLoop re-evaluation.

The complete request/response contract is in `API_CONTRACT.md`.

---

## 6. Testing and measured results

Environment: macOS, Python 3.11.17, local virtual environment, deterministic rules only.

| Metric | Result |
| --- | ---: |
| Automated tests | 48 / 48 passed |
| Labelled request cases | 13 / 13 passed |
| EvidenceLock violations | 0 |
| Public samples reviewed | 7 / 7 |
| Findings checked | 90 |
| Review latency | mean 2.35 ms, median 2.00 ms, max 5.70 ms |
| Clarifications preserving original text | 7 / 7 |

Sample scores range from 25 to 70 depending on coverage. ClarifyLoop deltas for the first answered question ranged from 0 to +11 across the seven samples; no sample's coverage decreased. Off-topic answers are classified `needs_review` and do not change coverage.

These numbers are produced by `tests/measure_round3.py` and stored in `docs/round3_metrics.json`. No AI accuracy percentage is claimed because it was not measured with a labelled live-AI corpus.

Full details: `docs/testing_report.md`.

---

## 7. Deployment

The app runs as a single Render web service:

```bash
uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

Static assets are same-origin, so there is no CORS configuration. Health check: `GET /api/health`.

Verification steps and expected results are in `docs/deployment_checklist.md`. Free instances sleep after inactivity; the first request may take 30–60 seconds.

### 7.1 Live deployment verification (13 December 2026)

The checks below were executed against the live URL on commit `f079340`:

| Check | Observed result |
| --- | --- |
| `GET /` and `GET /api/health` | `200` / `200`, `status: ok`, `stores_requests: false` |
| Static `app.js` and `styles.css` | `200` / `200`, exclusion-aware build |
| ScopeRadar categories / weight sum | `8` / `100` |
| Overall score consistency | `39 = round(Σ score × weight / 100)` for the mobile regression |
| Mobile regression project type | `application` / `Application` (website exclusion ignored) |
| Mobile regression exclusions | `Do not build a website`, `billing yet`; `excluded_count = 2` |
| Mobile regression requirements | iOS, Android, workout logs, chat; `for personal trainers` |
| Negated feature routing | excluded features absent from checklist and not reported missing |
| EvidenceLock on review findings | `0` violations |
| Conflict detection | one Unclear finding with two exact spans |
| Generalized contradiction | detected on `profile` with two exact spans from different sentences |
| ClarifyLoop | `original_text_unchanged: true`, duplicate answers applied once, score never decreases |
| Validation codes | short `400`, empty `422`, blank clarify `400`, no clarify `400` |
| Secret exposure | none in `static/app.js` or `/api/health` |
| Optional AI | `ai_status: active`, 3 suggestions, all quotes exact, `needs_review: true` |

---

## 8. Privacy, security, and responsible design

- Zero server-side request storage or logging.
- AI keys remain server-side environment variables; never shipped to the browser.
- Input bounded to 5–10,000 characters; clarify payloads bounded (50 answers × 2,000 chars, question ≤ 500 chars, total ≤ 60,000 chars).
- Unexpected errors return a generic JSON `500` envelope without echoing request content.
- XSS-safe rendering with DOM text nodes and explicit escaping in print export.
- Clear limitations statement: exact quotes prove phrase presence, not unstated client intent.

---

## 9. Known limitations

- Rule-based extraction can miss unusual phrasing or domain jargon.
- Light Hinglish support covers common cues, not full multilingual understanding.
- No rate limiting yet; AI calls are user-triggered and can be abused.
- spaCy is optional; the tested production path is the regex fallback.
- The server is stateless, so ClarifyLoop history lives in the browser.
- Free Render instances have cold-start latency.

These are documented deliberately rather than hidden.

---

## 10. Team contributions

Ownership is declared by the team and corresponds to file-level contributions in this repository. No unverified time or percentage claims are made.

| Member | Role | Files |
| --- | --- | --- |
| Aditya Deshmukh | Interface | `static/index.html`, `static/styles.css`, `static/app.js` |
| Darshan Bhoge | Analysis | `app/analysis_engine.py`, `app/analysis_bridge.py` |
| Darshan Neve | Backend / Output | `app/main.py`, `app/schemas.py`, `app/categories.py`, `app/output_builder.py`, `app/clarify_loop.py`, `app/nlp_helper.py`, `app/ai_step.py`, `API_CONTRACT.md` |
| Danish Shaikh (Team Leader) | QA, deployment, docs | `tests/`, `render.yaml`, `docs/` |

All members reviewed integration behavior and edge cases before submission.

---

## 11. Reproducing the results

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m tests.measure_round3
uvicorn app.main:app --reload --port 8000
```

Then open `http://127.0.0.1:8000/` or `http://127.0.0.1:8000/docs`.

---

## 12. Links

- Live app: https://briefready-quadstack.onrender.com
- Repository: https://github.com/nevedarshan19-sketch/briefready-quadstack
- Architecture: `docs/architecture.md`
- API contract: `API_CONTRACT.md`
- Round 3 improvements: `docs/round3_improvements.md`
- Testing report: `docs/testing_report.md`
- Demo script: `docs/demo_script.md`
- Deployment checklist: `docs/deployment_checklist.md`
- AI disclosure: `docs/ai_tools_used.md`
