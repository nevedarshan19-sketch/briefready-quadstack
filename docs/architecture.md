# BriefReady Architecture Note

**Project:** BriefReady — Evidence-Backed Project Briefs  
**Team:** QuadStack | **Event:** CodeCrafters India 2026

## 1. System Overview

BriefReady is a single-service FastAPI + vanilla HTML/CSS/JavaScript web application that converts a raw, unstructured client message into an evidence-backed project brief, a deliverables checklist, and prioritized clarification questions without inventing unstated requirements.

```
Browser (static/index.html, app.js, styles.css)
   │
   │  POST /api/review { text, use_ai }
   ▼
FastAPI Backend (app/main.py)
   ├── 1. Input Bounds & Validation (5–10,000 chars; structured ErrorResponse)
   ├── 2. Light NLP Preparation (app/nlp_helper.py: spaCy when available, regex fallback)
   ├── 3. Deterministic Analysis Engine (app/analysis_engine.py via app/analysis_bridge.py)
   │       ├── EvidenceLock: exact original_text[start:end] == quote
   │       ├── Clause-scoped Negation, Uncertainty, and Conflict detection
   │       └── ScopeRadar: 8-category completeness scoring + High/Medium/Low questions
   ├── 4. Optional Server-Side AI Step (app/ai_step.py, only when use_ai=true)
   │       ├── Server-side Gemini / OpenAI / Anthropic call (key never exposed)
   │       ├── EvidenceLock filter rejects any candidate without exact substring match
   │       └── Isolated in ai_suggestions (needs_review=true); automatic fallback to rules
   └── 5. Output Builder (app/output_builder.py)
           ├── StructuredBrief (open fields default to "To be confirmed")
           ├── Checklist (strictly Confirmed + required deliverables; exclusions excluded)
           └── ClientQuestions sorted High -> Medium -> Low
```

## 2. Core Design Invariants

1. **EvidenceLock (`original_text[start:end] == quote`):**  
   Every `Confirmed` and `Unclear` finding carries an `EvidenceSpan` whose character offsets are validated by `app/schemas.py` (`end > start`, `end - start == len(quote)`). `Missing` findings are prohibited from attaching an `EvidenceSpan`. Conflicting statements preserve multiple exact spans via `additional_evidence`.
2. **Negation & Exclusion Separation:**  
   Clause-bounded checks (`_clause_bounds`) prevent negation in one sentence from leaking into neighboring clauses. Negated features (e.g., `"Online payments are not required"`, `"Do not use red"`) receive `polarity="excluded"` and are routed strictly to `brief.exclusions`, never `checklist`.
3. **ScopeRadar 8-Category Coverage:**  
   Evaluates `Project Type & Objective`, `Features & Scope`, `Design & References`, `Budget`, `Timeline`, `Content & Responsibilities`, `Exclusions & Constraints`, and `Acceptance Criteria`:
   - `100` (`complete`): `confirmed_count > 0`, `unclear_count == 0`, `missing_count == 0`
   - `60` (`partial`): `confirmed_count > 0` and `missing_count == 0` (has `unclear` terms)
   - `40` (`partial`): `confirmed_count > 0` and `missing_count > 0`
   - `25` (`partial`): `confirmed_count == 0` and `unclear_count > 0`
   - `0` (`missing`): no confirmed or unclear items
4. **ClarifyLoop Lite (`POST /api/clarify`):**  
   Client answers entered in the UI are resolved statelessly (`source: "user_provided"`) and update the editable brief while keeping `original_text` and EvidenceLock highlights untouched.

## 3. Privacy, Security & Limitations

- **Zero Storage:** `STORE_REQUESTS = False` in `app/config.py`. Requests are processed in memory and never persisted to disk or a database.
- **Secret Isolation:** Optional AI keys (`BRIEFREADY_AI_API_KEY`) stay strictly server-side in environment variables.
- **XSS-Safe Rendering:** The frontend renders `original_text`, quotes, and user edits with DOM `textContent` / `createTextNode` and explicit HTML escaping for PDF print export.
- **Known Limitations:** Deterministic pattern matching can miss unusual phrasing or domain-specific jargon; exact quote verification guarantees phrase presence rather than unstated client intent, so human review before sign-off is always recommended.

## 4. Post-Event Roadmap

- Multi-language request analysis
- Domain-specific brief templates (websites, mobile apps, branding, video)
- Shareable client Q&A link to resolve open items directly into the brief
- Trained domain classifier still gated by the EvidenceLock exact-quote validator
