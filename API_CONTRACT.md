# BriefReady API Contract

**Contract Owner:** Darshan Neve  
**Consumers:** Aditya Deshmukh (Frontend), Darshan Bhoge (Analysis), Danish Shaikh (QA)

## Endpoints

### `GET /api/health`
Returns service health, NLP engine status (`spacy_active`, `nlp_engine`), whether server-side AI is configured (`ai_configured`), and `max_request_chars`.

### `GET /api/samples`
Returns sample project requests for the UI's sample-request button.

### `POST /api/review`
**Request JSON:**
```json
{
  "text": "Build a modern restaurant website with online booking. Budget is Rs 15,000. Deliver it ASAP. Online payments are not required.",
  "use_ai": false
}
```

**Error Responses (`ErrorResponse`):**
- `400 INPUT_TOO_SHORT`: Request shorter than 5 non-whitespace characters.
- `413 INPUT_TOO_LARGE`: Request exceeds 10,000 characters.
- `422 VALIDATION_ERROR`: Empty/whitespace-only `text` or malformed JSON.

**Success Response (`200 OK` - `ReviewResponse`):**
- `original_text`: Untouched input string (used for exact `[start, end]` highlighting).
- `findings`: Array of `Finding` objects (`Confirmed | Unclear | Missing`, `polarity`: `required | excluded | constraint | unknown`, `evidence`: `{ quote, start, end } | null`, `additional_evidence`: `[{ quote, start, end }]`).
- `brief`: `StructuredBrief` (`objective`, `deliverables`, `exclusions`, `constraints`, `budget`, `timeline`, `content_and_responsibilities`, `acceptance_criteria`, `open_items`; open fields default to `"To be confirmed"`).
- `checklist`: Array of `ChecklistItem` (strictly `Confirmed` + `required` deliverables; never exclusions).
- `questions`: Array of `ClientQuestion` sorted `High` priority first, then `Medium`, then `Low`.
- `scope_radar`: `ScopeRadarReport` covering all 8 decision categories + `critical_gaps`.
- `ai_suggestions`: Array of `Finding` (`source: "ai_suggestion"`, `needs_review: true`), separate from `findings`.
- `metadata`: `spacy_active`, `nlp_engine`, `ai_used`, `ai_status` (`disabled | active | fallback_to_rules`), `ai_notice`, `limits_notice`.

### `POST /api/clarify`
Statelessly resolves a client's answer for ClarifyLoop Lite without modifying `original_text` or storing state (`400 EMPTY_ANSWER` if blank, `413 ANSWER_TOO_LARGE` if > 2,000 chars).

## Plugging in Darshan Bhoge's Analysis Module
```python
from app.analysis_bridge import register_analysis_engine

register_analysis_engine(darshan_bhoge_analyze_fn)
```
`darshan_bhoge_analyze_fn(original_text: str, signals: NlpSignals)` must return `(findings, questions, scope_radar)`.
