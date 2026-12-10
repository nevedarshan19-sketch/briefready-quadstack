# AI Tools & External Libraries Disclosure — Round 3

**Team:** QuadStack | **Event:** CodeCrafters India 2026

In accordance with hackathon transparency rules, this document lists all AI tools used during planning, development, and optional runtime execution.

## 1. AI assistance during planning and development

- **Claude / Gemini coding assistants** were used to help draft and refine the plan, structure FastAPI/Pydantic modules, improve the UI, expand tests, and draft documentation.
- **Human verification:** every generated module, rule, and document was reviewed, edited, and tested. No code was accepted without running `python -m unittest discover -s tests -v` and checking EvidenceLock invariants.

## 2. Optional runtime AI (`app/ai_step.py`)

- BriefReady Sigma runs **100% deterministically without any AI key**.
- If the user enables optional AI and the server has `BRIEFREADY_AI_API_KEY`:
  - Supported providers: Google Gemini (default `gemini-3.5-flash-lite`), OpenAI, and Anthropic.
  - Every AI candidate must contain an exact verbatim quote from `original_text`; hallucinated quotes are discarded by `validate_ai_candidate()`.
  - Validated candidates are normalized to the canonical eight categories and appear in `ai_suggestions` with `needs_review: true`.
  - AI never overrides deterministic findings, the checklist, or ScopeRadar.
  - Missing key, unsupported provider, timeout, or error → `ai_status: "fallback_to_rules"` with a clear notice.

**No AI accuracy percentage is claimed.** The AI path is validated structurally (exact-quote gate, deduplication, context checks, fallback, legacy-category normalization). A measured model-accuracy figure would require a labelled live-AI corpus and repeated calls, which was not part of this round's deterministic measurements.

## 3. Deterministic analysis

The production path is rule-based and testable. It does not call a model. Round 3 adds:

- eight weighted business categories (`app/categories.py`);
- generalized cross-sentence contradiction detection;
- target-users, technical/integrations, and data/security/privacy detectors;
- `₹` currency and light Hinglish cues in `app/nlp_helper.py`.

## 4. Core open-source libraries (`requirements.txt`)

- **FastAPI** (`>=0.92.0,<0.100.0`) and **Uvicorn** (`>=0.17.6`) — REST API and same-origin static serving.
- **Pydantic** (`>=1.10.4,<2.0.0`) — request/response schemas and `EvidenceSpan` invariants.
- **httpx** (`>=0.23.3,<0.28.0`) and **unittest** — API and regression testing.
- **spaCy** (optional, commented in `requirements.txt`) — sentence segmentation and NER cues with automatic regex fallback.

## 5. Data handling

- No request text, clarification answer, or history is stored server-side.
- AI, when enabled, sends the request text to the configured provider; users are told the AI step is optional.
- Keys stay in server-side environment variables and are never included in the browser bundle.
