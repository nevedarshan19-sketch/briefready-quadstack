# BriefReady Sigma — Architecture

**Project:** BriefReady Sigma — Evidence-Backed Project Briefs  
**Team:** QuadStack | **Event:** CodeCrafters India 2026 — Round 3 Final

## 1. System overview

BriefReady Sigma is a single-service FastAPI + vanilla HTML/CSS/JavaScript application. It converts an unstructured client message into an evidence-backed brief, a deliverables checklist, a weighted ScopeRadar report, and a full clarification workflow — without inventing requirements.

```
Browser (static/index.html, app.js, styles.css)
   │
   │  POST /api/review { text, use_ai }
   ▼
FastAPI Backend (app/main.py)
   ├── 1. Input bounds & validation (5–10,000 chars, structured ErrorResponse)
   ├── 2. Light NLP (app/nlp_helper.py: spaCy when available, regex fallback, ₹ + Hinglish cues)
   ├── 3. Analysis engine (app/analysis_engine.py via app/analysis_bridge.py)
   │       ├── EvidenceLock: original_text[start:end] == quote
   │       ├── Clause-scoped negation, uncertainty, exclusion, and conflict detection
   │       ├── Generalized cross-sentence contradiction detection
   │       ├── Detectors: objective, users, features, UI/UX, tech, data/privacy,
   │       │   deliverables, timeline/budget/constraints
   │       └── ScopeRadar: 8 weighted business categories + critical gaps
   ├── 4. Optional server-side AI (app/ai_step.py, only when use_ai=true)
   │       ├── Gemini / OpenAI / Anthropic, key never exposed
   │       ├── EvidenceLock gate rejects non-verbatim candidates
   │       └── ai_suggestions (needs_review=true); clean fallback to rules
   └── 5. Output builder (app/output_builder.py)
           ├── StructuredBrief with explicit business fields
           ├── Checklist (Confirmed + required only; exclusions excluded)
           └── Questions sorted High → Medium → Low

   POST /api/clarify
   ▼
ClarifyLoop (app/clarify_loop.py)
   ├── Link answer → question id + brief field + open findings
   ├── Re-run analysis, remove resolved gaps
   ├── Recompute weighted ScopeRadar
   ├── Update brief + remaining questions
   └── Return before/after changes + append-only version (client keeps history)
```

## 2. Core design invariants

### 2.1 EvidenceLock

- `original_text[start:end] == quote` for every `Confirmed` and `Unclear` finding.
- `Missing` findings are forbidden from attaching an `EvidenceSpan`.
- Conflicting statements preserve multiple exact spans in `additional_evidence`.
- Client answers are not EvidenceLock spans; they are attributed as `user_provided` because they come from the client, not from the original text.

### 2.2 Negation and exclusion safety

Clause-bounded checks prevent negation in one sentence from leaking into another. Negated features (`"Online payments are not required"`, `"Do not use red"`, `"payments nahi chahiye"`) receive `polarity="excluded"` and route strictly to `brief.exclusions`, never to the checklist.

### 2.3 Generalized contradictions

The engine splits the request into clauses, classifies each clause as positive or negative, and binds the negation to its object (the words following the cue, or the last content word before a trailing cue such as `"are not required"`). If the same requirement keyword appears in both polarities, the engine emits an `Unclear` finding with both exact spans and a High-priority question. This works beyond the fixed feature vocabulary.

### 2.4 Weighted ScopeRadar

Eight business categories, weights summing to 100:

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

`overall_score = round(Σ(score × weight) / 100)`.

Partial scoring is explainable: a covered category with `n` unresolved gaps scores `max(25, 100 − 25n)`. No coverage but an unclear statement scores `40`; no coverage scores `0`. Resolving a gap immediately improves the score.

### 2.5 Full ClarifyLoop (10 steps)

1. **Generate** — `/api/review` produces questions.
2. **Prioritize** — questions are sorted High → Medium → Low.
3. **Edit** — the client types an answer in the UI.
4. **Client response** — the answer is posted to `/api/clarify`.
5. **Save** — the server echoes it with `source: "user_provided"`.
6. **Link** — the answer is linked to question ids, a brief field, and open findings.
7. **Re-evaluate** — resolved gaps are removed and the category is re-scored.
8. **Update brief** — the matching field is updated; open items are rebuilt.
9. **Show changes** — a before/after change log and summary are returned.
10. **Preserve history** — the client keeps an append-only version list; the server stores nothing.

## 3. Privacy, security, and limitations

- **Zero storage:** `STORE_REQUESTS = False`; requests are processed in memory.
- **Secret isolation:** AI keys live only in server-side environment variables.
- **XSS-safe rendering:** quotes and user edits are rendered with DOM `textContent` and explicit escaping in print export.
- **Limitations:** deterministic patterns can miss unusual phrasing. Exact quote verification proves phrase presence, not client intent. Human review before sign-off is always required.

## 4. Deployment topology

- Single Render web service, same-origin static assets, no CORS.
- Health check at `/api/health`.
- Free instances sleep after inactivity; the first request can take 30–60 seconds.
- `render.yaml` documents the intended service configuration.

## 5. Extension points

- `register_analysis_engine(fn)` swaps in a different deterministic engine.
- `app/categories.py` is the single source of truth for categories, weights, and legacy aliases.
- Optional AI providers are isolated in `app/ai_step.py` and gated by EvidenceLock.
