# AI Tools & External Libraries Disclosure

**Team:** QuadStack | **Event:** CodeCrafters India 2026

In accordance with hackathon transparency rules, this document lists all AI tools used during planning, development, and optional runtime execution.

## 1. AI Assistance During Planning & Development
- **Claude / Gemini (Antigravity AI Assistant):** Used to help draft and refine the Round 1 plan, structure boilerplate FastAPI/Pydantic modules, improve UI/CSS layout, expand edge-case tests, and draft documentation.
- **Human Verification:** All team members reviewed, discussed, tested, and edited every generated module, rule, and document. No code was accepted without running the automated test suite (`tests/test_complete.py`) and verifying EvidenceLock invariants.

## 2. Optional Runtime AI Integration (`app/ai_step.py`)
- BriefReady runs **100% deterministically without any AI API key**.
- When the user enables **Optional AI Suggestions** (`use_ai=true`) and the server has `BRIEFREADY_AI_API_KEY` configured:
  - **Supported Providers:** Google Gemini (default `gemini-3.5-flash-lite`), OpenAI (`BRIEFREADY_AI_PROVIDER=openai`), and Anthropic (`BRIEFREADY_AI_PROVIDER=anthropic`), invoked strictly server-side.
  - **EvidenceLock Gate:** Every AI candidate must carry an exact verbatim `quote` present in `original_text`. Hallucinated or non-matching quotes are discarded by `validate_ai_candidate()`.
  - **Non-Overriding Queue & Safe Fallback:** Validated candidates appear separately in `ai_suggestions` (`needs_review: true`) and never alter deterministic `findings`, `checklist`, or `scope_radar` scores. If no key is set or the provider errors/times out, the API sets `ai_status: "fallback_to_rules"` and returns the rule-based analysis cleanly.

## 3. Core Open-Source Libraries (`requirements.txt`)
- **FastAPI** (`>=0.92.0,<0.100.0`) & **Uvicorn** (`>=0.17.6`) — REST API and same-origin static asset serving
- **Pydantic** (`>=1.10.4,<2.0.0`) — Strict request/response schema validation (`EvidenceSpan` invariant enforcement)
- **httpx** (`>=0.23.3,<0.28.0`) & **unittest** / **pytest** — Automated end-to-end API and regression testing
- **spaCy** (optional, commented in `requirements.txt`) — Optional sentence segmentation and NER cues with automatic Python regex fallback (`app/nlp_helper.py`)
