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

Each category has a weight (sum 100), so `overall_score` is a weighted percentage. Partial scores are explainable: `max(25, 100 − 25 × unresolved_gaps)` for a covered category. Empty categories are never complete, and answer-only categories are capped at 75 because they lack original evidence. New detectors cover target users, integrations/stack, and data/security/privacy.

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

### 1.4 Mobile scope intelligence and exclusion awareness

The Round 3 critical fix addresses the mandatory mobile request:

> “Launch by next month maybe. Need an iOS and Android app for personal trainers with workout logs and chat. Do not build a website or handle billing yet. Keep the UI clean and modern.”

- Project type is `application`; the negated website never creates `mixed` scope.
- iOS and Android are confirmed requirements with exact evidence.
- Personal trainers are confirmed as target users.
- Workout logs and chat are confirmed at a high level, with separate Unclear findings for missing detail.
- Website and billing are first-class exclusions in `brief.exclusions`; they never enter the checklist, never count as missing, and are reported in `excluded_count`.
- Mobile questions cover roles, workout fields, chat scope, permissions, notifications, history/progress, app architecture/integrations, privacy, and the uncertain deadline. Website page/hosting/menu questions are suppressed.
- Clarification answers are never silently dropped; exact duplicate submissions are applied once, and coverage never decreases when an answer is applied.

**Files:** `app/scope_language.py`, `app/analysis_engine.py`, `app/project_type.py`, `app/clarify_loop.py`, `app/schemas.py`, `static/app.js`, `tests/test_complete.py`, `tests/labelled_requests.json`

**Verification:** `test_round3_mobile_regression_request`, `test_round3_website_and_exclusion_negation_cases`, `test_round3_answered_details_are_not_asked_again`, `test_round3_uncertain_deadline_and_contradictions`, `test_round3_missing_audience_and_empty_input`, `test_round3_duplicate_answers_and_refresh_safety`.

### 1.5 Coverage integrity and source separation

A verified Round 3 defect let a category display `100% COMPLETE` with `0 confirmed, 0 unclear, 0 missing` after its only gap was answered. The fix:

- The initial analysis and ClarifyLoop now share one `score_category` function, so an answer can never lower coverage.
- An empty category is always `missing`/`0`, never complete.
- Categories distinguish four states: `complete` (all tracked decisions confirmed or explicitly excluded), `partial` (some confirmed coverage plus open gaps), `unclear` (only ambiguous evidence, no confirmed coverage), and `missing` (no decision recorded).
- Answered decisions are counted in `user_provided_count`, separate from original evidence.
- A category covered only by answers is `partial` at `75`, not a false `100`.
- Category cards explain `why_it_matters` and exactly why coverage is complete or incomplete.
- Contradictory answers to the same question are returned in `conflicting_answers` without double-counting coverage.
- ClarifyLoop returns `original_requirements` (exact quotes/offsets), `clarification_answers` (`user_provided`, no offsets), `unresolved_decisions`, and `recommendations` (`recommendation_only`, never confirmed).

**Files:** `app/categories.py`, `app/analysis_engine.py`, `app/clarify_loop.py`, `app/schemas.py`, `static/app.js`, `tests/test_round3_stabilization.py`

**Verification:** `test_empty_categories_never_receive_full_coverage`, `test_partial_and_complete_categories_are_distinct`, `test_duplicate_and_contradictory_answers`, `test_ten_consecutive_updates_are_cumulative_and_monotonic`, `test_missing_security_decisions_have_no_evidence`.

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
| Thin test suite | 37 automated tests and 13 labelled cases, plus a reproducible metrics script | `tests/test_complete.py`, `tests/test_round3_stabilization.py`, `tests/measure_round3.py` |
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
