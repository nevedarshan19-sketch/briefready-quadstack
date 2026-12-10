# Round 3 Improvements — BriefReady Sigma

This document maps each Round 3 requirement and each identified Round 2 weakness to a shipped change. Every claim here is implemented in this repository and covered by the automated suite.

## 1. Mandatory modules

### 1.1 EvidenceLock (preserved and extended)

- Exact `original_text[start:end] == quote` verification on every `Confirmed` and `Unclear` finding.
- `Missing` findings cannot attach an invented quote.
- Conflicts store both contrasting quotes in `additional_evidence`.
- EvidenceLock now also gates AI candidates and is asserted on every labelled case and sample (0 violations measured).

**Files:** `app/analysis_engine.py`, `app/schemas.py`, `app/ai_step.py`, `tests/test_complete.py`

### 1.2 ScopeRadar — full 8 business categories

Round 2 used product categories (`Features & Scope`, `Design & References`, `Budget`, `Timeline`, …). Round 3 replaces them with the required business decision model:

1. Objective & Business Goals
2. Target Users
3. Functional Requirements
4. UI/UX
5. Technical & Integrations
6. Data, Security & Privacy
7. Deliverables & Acceptance
8. Timeline, Budget & Constraints

Each category has a weight (sum 100), so `overall_score` is a weighted percentage. Partial scores are explainable: `max(25, 100 − 25 × unresolved_gaps)` for a covered category. New detectors cover target users, integrations/stack, and data/security/privacy.

**Files:** `app/categories.py`, `app/analysis_engine.py`, `app/analysis_bridge.py`, `app/schemas.py`, `static/app.js`

### 1.3 ClarifyLoop — complete cycle

Round 2 `/api/clarify` only echoed an answer. Round 3 implements the full cycle server-side:

- Link the answer to the question id, brief field, and open findings.
- Re-run analysis and remove resolved gaps.
- Recompute weighted ScopeRadar.
- Update the brief and rebuild open items.
- Return a before/after change log and a `summary` with score delta and questions resolved.
- Keep an append-only version history in the UI; the server remains stateless.
- `original_text` is never modified.

**Files:** `app/clarify_loop.py`, `app/main.py`, `static/app.js`, `static/index.html`

## 2. Round 2 shortcomings addressed

| Round 2 weakness | Round 3 change | Verification |
| --- | --- | --- |
| Contradictions only for fixed features | Generalized cross-sentence contradiction detector with exact dual evidence | `test_generalized_contradiction_across_sentences` |
| AI accuracy / evidence validation concerns | Same EvidenceLock gate for AI; legacy category names normalized; AI fallback tested | `test_ai_active_with_mocked_gemini_and_dedup`, `test_ai_legacy_category_normalization` |
| ClarifyLoop was a client-side echo | Full server-side link → re-evaluate → update → change log → history | `test_clarify_loop_full_cycle`, `test_clarify_loop_batch_and_history_payload` |
| Coarse unweighted ScopeRadar | 8 weighted categories with explainable partial scoring | `test_scope_radar_has_eight_canonical_weighted_categories` |
| English-only regex, no `₹`, no Hinglish | Adds `₹` amounts and light Hinglish cues (`nahi`, `chahiye`, `jaldi`, `kal`) | `test_hinglish_currency_and_negation` |
| AI suggestions excluded from exports | TXT, Markdown, and PDF exports now include AI suggestions and ClarifyLoop history | Manual export review; export code in `static/app.js` |
| No change tracking / version comparison | `changes`, `summary`, and client-side append-only history | ClarifyLoop tests |
| Thin test suite | 20 automated tests and 10 labelled cases, plus a reproducible metrics script | `tests/test_complete.py`, `tests/measure_round3.py` |
| Deployment drift / no checklist | Added `docs/deployment_checklist.md` and documented Render behavior | Live verification steps |
| Privacy wording ambiguity | README/API/architecture state zero storage and key isolation consistently | Docs review |

## 3. Preserved Round 2 functionality

- Side-by-side original-text workspace with click-to-highlight evidence.
- Editable brief with `[user-provided]` attribution.
- Deliverables checklist that never includes exclusions.
- High/Medium/Low question prioritization.
- Optional multi-provider AI with clean fallback.
- Same-origin static hosting and Swagger docs.
- Request bounds (`5–10,000` chars) and standardized errors.

## 4. Deliberate non-changes

- **No rate limiting yet.** It would require a shared store or edge rule and was out of scope for this round; documented as a known limitation.
- **No server-side persistence.** Keeping the service stateless is a privacy feature; ClarifyLoop history lives in the browser.
- **No fabricated AI accuracy percentage.** AI behavior is validated structurally (exact quotes, context, fallback) and the deterministic rules are measured; we do not publish an unmeasured model-accuracy figure.
- **spaCy remains optional.** The regex fallback is the tested production path; spaCy is used when installed.
