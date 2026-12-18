# BriefReady Sigma — API Contract

**Contract owner:** Darshan Neve  
**Consumers:** Aditya Deshmukh (frontend), Darshan Bhoge (analysis), Danish Shaikh (QA)

Base URL (local): `http://127.0.0.1:8000`  
Base URL (live): `https://briefready-quadstack.onrender.com`

---

## `GET /api/health`

Returns service status, NLP engine, AI configuration, limits, and privacy flags.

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

`ai_configured` only reports whether a server-side key exists. It never returns the key.

---

## `GET /api/samples`

Returns public sample requests used by the UI: restaurant worked example, full clinic booking demo (`clinic_demo`, with ambiguity + a dual-evidence payment conflict + gaps), gym app, bakery branding, conflicting payments, technical/privacy, and long contradiction.

---

## `POST /api/review`

Runs the deterministic analysis and, optionally, the AI suggestion step.

### Request

```json
{
  "text": "Build a modern restaurant website with online booking. Budget is Rs 15,000. Deliver it ASAP. Online payments are not required.",
  "use_ai": false
}
```

- `text`: 5–10,000 characters after whitespace trimming.
- `use_ai`: optional; defaults to `false`.

### Errors

| Status | Code | Meaning |
| --- | --- | --- |
| 400 | `INPUT_TOO_SHORT` | Fewer than 5 non-whitespace characters |
| 413 | `INPUT_TOO_LARGE` | More than 10,000 characters |
| 422 | `VALIDATION_ERROR` | Empty/whitespace text or malformed JSON |

`ErrorResponse` shape:

```json
{ "error_code": "INPUT_TOO_SHORT", "message": "…", "detail": "…" }
```

### Success (`200`)

```json
{
  "original_text": "…the exact input, untouched…",
  "findings": [
    {
      "id": "f_2",
      "category": "Functional Requirements",
      "label": "Confirmed",
      "polarity": "required",
      "title": "Online booking",
      "detail": "online booking",
      "evidence": { "quote": "online booking", "start": 43, "end": 57 },
      "additional_evidence": [],
      "source": "rules",
      "needs_review": false,
      "reason": null
    }
  ],
  "brief": {
    "objective": "Build a modern restaurant website",
    "target_users": "To be confirmed",
    "deliverables": ["Build a modern restaurant website", "online booking"],
    "functional_requirements": ["online booking"],
    "exclusions": ["online payments"],
    "constraints": [],
    "budget": "Rs 15,000",
    "timeline": "ASAP",
    "ui_ux": "modern",
    "technical_requirements": "To be confirmed",
    "data_security": "To be confirmed",
    "content_and_responsibilities": "To be confirmed",
    "acceptance_criteria": "To be confirmed",
    "open_items": ["Functional Requirements: …"]
  },
  "checklist": [
    {
      "id": "chk_1",
      "task": "Build a modern restaurant website",
      "category": "Objective & Business Goals",
      "evidence": { "quote": "Build a modern restaurant website", "start": 0, "end": 32 },
      "source": "rules"
    }
  ],
  "questions": [
    {
      "id": "q_4",
      "priority": "High",
      "category": "Timeline, Budget & Constraints",
      "question": "What is the exact calendar due date?",
      "why_it_matters": "'ASAP' is ambiguous and can cause missed expectations. Scope context: For a website, this shapes page structure, content, and launch scope.",
      "blocks": ["timing"]
    }
  ],
  "scope_radar": {
    "overall_score": 40,
    "categories": [
      {
        "category": "Objective & Business Goals",
        "status": "complete",
        "score": 100,
        "weight": 15,
        "confirmed_count": 1,
        "unclear_count": 0,
        "missing_count": 0,
        "excluded_count": 0,
        "user_provided_count": 0,
        "why_it_matters": "Defines the core deliverable and business outcome, so effort is not spent building the wrong product.",
        "coverage_explanation": "Complete: 1 confirmed decision(s)."
      }
    ],
    "critical_gaps": ["Target Users", "Data, Security & Privacy"],
    "project_type": "website",
    "project_type_label": "Website",
    "project_type_reason": "Detected from client wording: \"website\"."
  },
  "ai_suggestions": [],
  "metadata": {
    "spacy_active": false,
    "nlp_engine": "regex_fallback",
    "ai_used": false,
    "ai_status": "disabled",
    "ai_notice": null,
    "limits_notice": "Automated extraction checks exact quotes and rules, but may miss unusual wording. Review findings and edit the brief before sending to a client."
  }
}
```

### Finding rules

- `label`: `Confirmed | Unclear | Missing`
- `polarity`: `required | excluded | constraint | unknown`
- `Confirmed` and `Unclear` **must** include an exact `EvidenceSpan`.
- `Missing` **must not** include an `EvidenceSpan`.
- Explicit exclusions are `label="Confirmed"` with `polarity="excluded"`, keep their own exact evidence, and appear in `brief.exclusions`. They never become checklist deliverables.
- `additional_evidence` holds contrasting quotes for conflicts.
- `source`: `rules | ai_suggestion | user_provided`

### ScopeRadar categories (8, weighted)

`Objective & Business Goals` (15), `Target Users` (10), `Functional Requirements` (20), `UI/UX` (10), `Technical & Integrations` (10), `Data, Security & Privacy` (10), `Deliverables & Acceptance` (15), `Timeline, Budget & Constraints` (10).

Weights sum to 100. `overall_score = round(Σ(score × weight) / 100)`.

Partial scoring: a covered category with `n` remaining gaps scores `max(25, 100 − 25n)`. No coverage + unclear = `40`; no coverage and no decision = `0`.

Exclusions are reported in `excluded_count`, never counted as confirmed coverage and never reported as missing. A category whose requirements were all explicitly excluded can be `complete` with no positive coverage.

Clarification answers are reported in `user_provided_count`, separate from original evidence. A category covered only by an answer is `partial` at `75`, never a false `100`; a category with no confirmed, unclear, missing, excluded, or user-provided decisions is always `missing`/`0`. Category status distinguishes `complete`, `partial`, `unclear` (ambiguous evidence only), and `missing`. `why_it_matters` explains the category's product relevance and `coverage_explanation` states exactly why coverage is complete or incomplete.

Project context is deterministic and additive: `project_type` is one of `website | application | logo_design | mixed | unknown`, `project_type_label` is human-readable, and `project_type_reason` quotes the exact request wording that supports it. It never changes scores. High-priority questions receive a concise `Scope context:` sentence tuned to the detected type.

---

## `POST /api/clarify`

Full ClarifyLoop: save an answer, link it to the question and open findings, re-evaluate the brief and ScopeRadar, return a change log, and preserve the original request.

### Request (batch — recommended)

```json
{
  "original_text": "Build a restaurant website.",
  "clarifications": [
    {
      "question_id": "q_3",
      "question_category": "Timeline, Budget & Constraints",
      "question_text": "What is your budget range for this project?",
      "client_answer": "Rs 20,000"
    }
  ],
  "use_ai": false
}
```

### Request (legacy single answer — still supported)

```json
{
  "original_text": "Build a restaurant website.",
  "question_category": "Budget",
  "question_text": "What is your budget range?",
  "client_answer": "Rs 20,000"
}
```

Legacy category names (`Budget`, `Timeline`, `Features & Scope`, …) are normalized to the canonical eight.

### Errors

| Status | Code | Meaning |
| --- | --- | --- |
| 400 | `INPUT_TOO_SHORT` | `original_text` has fewer than 5 non-whitespace characters |
| 413 | `INPUT_TOO_LARGE` | `original_text` exceeds 10,000 characters |
| 400 | `NO_CLARIFICATIONS` | No batch items and no legacy single answer |
| 400 | `EMPTY_ANSWER` | A blank answer |
| 413 | `ANSWER_TOO_LARGE` | An answer longer than 2,000 characters |
| 413 | `TOO_MANY_CLARIFICATIONS` | More than 50 answers in one call |
| 413 | `QUESTION_TEXT_TOO_LARGE` | `question_text` longer than 500 characters |
| 413 | `CATEGORY_TOO_LARGE` | `question_category` longer than 100 characters |
| 413 | `PAYLOAD_TOO_LARGE` | Combined request + answers + question metadata exceeds 60,000 characters |
| 500 | `INTERNAL_ERROR` | Unexpected server failure (generic JSON; no request text echoed) |

### Success (`200`)

```json
{
  "original_text": "Build a restaurant website.",
  "original_text_unchanged": true,
  "clarifications": [
    {
      "question_id": "q_3",
      "question_category": "Timeline, Budget & Constraints",
      "question_text": "What is your budget range for this project?",
      "client_answer": "Rs 20,000",
      "resolved_value": "Rs 20,000",
      "brief_field": "budget",
      "source": "user_provided",
      "status": "answered",
      "applied_to_brief": true,
      "needs_review_reason": null,
      "linked_question_ids": ["q_3"],
      "linked_finding_ids": ["f_6"]
    }
  ],
  "changes": [
    {
      "step": "re-evaluated",
      "category": "Timeline, Budget & Constraints",
      "brief_field": "budget",
      "before": "To be confirmed",
      "after": "Rs 20,000",
      "submitted_answer": "Rs 20,000",
      "question_id": "q_3",
      "source": "user_provided",
      "accepted": true,
      "status": "answered"
    }
  ],
  "updated_brief": { "…": "full StructuredBrief after clarification" },
  "updated_scope_radar": { "…": "full ScopeRadarReport after re-evaluation" },
  "remaining_questions": [ "…unresolved ClientQuestion objects…" ],
  "resolved_categories": ["Timeline, Budget & Constraints"],
  "completed_categories": ["Timeline, Budget & Constraints"],
  "resolved_finding_ids": ["f_6"],
  "version": 1,
  "original_requirements": [
    {
      "category": "Objective & Business Goals",
      "title": "Project deliverable identified",
      "quote": "Build a restaurant website",
      "start": 0,
      "end": 25,
      "source": "original_text"
    }
  ],
  "clarification_answers": [ "…same user_provided entries as clarifications…" ],
  "unresolved_decisions": [
    { "category": "Target Users", "title": "Target users or audience not stated", "label": "Missing", "needs_review": false }
  ],
  "recommendations": [
    {
      "category": "Target Users",
      "text": "Confirm 'Target users or audience not stated' with the client before estimating or signing off.",
      "status": "recommendation_only",
      "confirmed": false
    }
  ],
  "conflicting_answers": [],
  "summary": {
    "score_before": 15,
    "score_after": 22,
    "score_delta": 7,
    "categories_resolved": 1,
    "categories_completed": 1,
    "questions_before": 9,
    "questions_after": 8,
    "questions_resolved": 1,
    "original_requirements": 1,
    "user_provided_answers": 1,
    "unresolved_decisions": 8,
    "conflicting_answers": 0
  },
  "source": "user_provided",
  "note": "Client answers were linked to their questions and open findings, then the brief and ScopeRadar were re-evaluated. The original request text is preserved unchanged and history is append-only. Original evidence, user-provided answers, unresolved decisions, and recommendations are reported separately."
}
```

The server is stateless: history is append-only and kept by the client. `original_text` is never modified.

`resolved_categories` lists categories linked by at least one answer (they may still be partial). `completed_categories` and `summary.categories_completed` list only categories whose coverage is actually `complete` after re-evaluation.

**Answer status.** Each applied entry has `status: "answered"` (linked and applied) or `status: "needs_review"` (recorded but not applied). Irrelevant answers and contradictory answers set `applied_to_brief: false` / `accepted: false`, leave the brief field, scope score, and open question unchanged, and include a `needs_review_reason`. The client UI maps `answered` to `Resolved` for linked questions and shows `Needs Review` warnings. Answers never carry `quote`/`start`/`end` fields and therefore can never masquerade as original evidence.

Source separation is explicit:

- `original_requirements` only contains `Confirmed`, non-excluded findings with exact original-text quotes and offsets.
- `clarification_answers` (and `clarifications`) only contain `source: "user_provided"` answers and never carry quote/offset fields.
- `unresolved_decisions` lists remaining `Unclear`/`Missing` findings.
- `recommendations` are `recommendation_only` and `confirmed: false`; they are never merged into confirmed requirements.
- `conflicting_answers` reports two or more different answers to the same question; coverage is not counted twice.

---

## Engine plug-in

```python
from app.analysis_bridge import register_analysis_engine

register_analysis_engine(my_analyze_fn)
```

`my_analyze_fn(original_text: str, signals: NlpSignals)` must return `(findings, questions, scope_radar)` using the schemas above.
