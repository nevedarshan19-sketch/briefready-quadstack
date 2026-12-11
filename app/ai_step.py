"""Optional AI Suggestion Step with EvidenceLock Validation (Darshan Neve - Backend / Output).

Design rules from Round 1 Plan:
1. AI is optional and called only from the server (API key never exposed to client).
2. AI can only propose extra candidates with exact source quotes.
3. Every AI suggestion MUST pass the same EvidenceLock exact-quote and context checks.
4. Validated AI suggestions stay in `ai_suggestions` (needs_review=True) and NEVER override rule results.
5. If AI is unconfigured, disabled, or fails, the backend falls back cleanly to rules and says so.
"""

import json
import re
from typing import Dict, List, Optional, Tuple
import urllib.request

from app.categories import SCOPERADAR_CATEGORIES, normalize_category
from app.config import settings
from app.nlp_helper import NlpSignals
from app.schemas import (
    EvidenceSpan,
    Finding,
    FindingLabel,
    FindingPolarity,
    FindingSource,
)


VALID_SCOPERADAR_CATEGORIES = tuple(SCOPERADAR_CATEGORIES)

NEGATION_CONTEXT_RE = re.compile(
    r"\b(not required|no need|do not|don't|dont|without|exclude|excluding|never|not needed|no)\b",
    re.IGNORECASE,
)
UNCERTAINTY_CONTEXT_RE = re.compile(
    r"\b(maybe|perhaps|possibly|might|could|probably|flexible|tbd|not sure|if possible|asap|soon|quickly|urgent|immediately|modern|simple|fast|user[- ]friendly|intuitive)\b",
    re.IGNORECASE,
)


def _normalize_category(raw_category: object) -> str:
    return normalize_category(raw_category)


def _build_ai_prompt(original_text: str) -> str:
    categories_list = ", ".join(VALID_SCOPERADAR_CATEGORIES)
    return (
        "Extract any explicit or vague project requirement candidates from the text below.\n"
        "Return ONLY a JSON array of objects with keys:\n"
        f"- category: one of [{categories_list}]\n"
        "- label: 'Confirmed' or 'Unclear'\n"
        "- polarity: 'required', 'excluded', 'constraint', or 'unknown'\n"
        "- title: short summary title\n"
        "- detail: concise requirement detail\n"
        "- quote: MUST be an exact verbatim substring from the input text.\n\n"
        f"INPUT:\n{original_text}"
    )


def _post_json(url: str, body: dict, headers: Dict[str, str]) -> dict:
    payload = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=settings.AI_TIMEOUT_SECONDS) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _parse_json_candidates(text_out: str) -> List[dict]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text_out.strip())
    parsed = json.loads(cleaned)
    return parsed if isinstance(parsed, list) else []


def _clause_window(text: str, start: int, end: int, left: int = 35, right: int = 35) -> str:
    """Clip context window at sentence boundaries so adjacent sentences do not bleed."""
    raw_left = text[max(0, start - left) : start]
    raw_right = text[end : min(len(text), end + right)]
    for sep in (".", "!", "?", ";", "\n"):
        if sep in raw_left:
            raw_left = raw_left.rsplit(sep, 1)[-1]
        if sep in raw_right:
            raw_right = raw_right.split(sep, 1)[0]
    return raw_left + text[start:end] + raw_right


def validate_ai_candidate(
    raw_item: dict,
    original_text: str,
    idx: int,
    existing_quotes: set,
) -> Optional[Finding]:
    """Apply EvidenceLock checks to a single AI-proposed candidate."""
    quote = raw_item.get("quote")
    if not isinstance(quote, str) or not quote.strip():
        return None

    # Verify exact substring exists in untouched original_text
    start = raw_item.get("start")
    end = raw_item.get("end")

    if (
        isinstance(start, int)
        and isinstance(end, int)
        and 0 <= start < end <= len(original_text)
        and original_text[start:end] == quote
    ):
        pass
    else:
        found_idx = original_text.find(quote)
        if found_idx == -1:
            return None
        start = found_idx
        end = found_idx + len(quote)

    # Avoid duplicating findings already caught by deterministic rules or earlier AI items
    if quote.lower() in existing_quotes:
        return None

    # Context check: sentence-clipped negation or uncertainty prevents 'Confirmed' required status
    context_window = _clause_window(original_text, start, end)

    label_str = raw_item.get("label", "Unclear")
    polarity_str = raw_item.get("polarity", "unknown")

    if NEGATION_CONTEXT_RE.search(context_window):
        polarity = FindingPolarity.EXCLUDED
        label = FindingLabel.CONFIRMED
    elif UNCERTAINTY_CONTEXT_RE.search(context_window) or label_str == "Unclear":
        label = FindingLabel.UNCLEAR
        polarity = (
            FindingPolarity(polarity_str)
            if polarity_str in FindingPolarity._value2member_map_
            else FindingPolarity.UNKNOWN
        )
    else:
        label = FindingLabel.CONFIRMED if label_str == "Confirmed" else FindingLabel.UNCLEAR
        polarity = (
            FindingPolarity(polarity_str)
            if polarity_str in FindingPolarity._value2member_map_
            else FindingPolarity.UNKNOWN
        )

    try:
        evidence = EvidenceSpan(quote=quote, start=start, end=end)
        return Finding(
            id=f"ai_{idx}",
            category=_normalize_category(raw_item.get("category")),
            label=label,
            polarity=polarity,
            title=str(raw_item.get("title") or "AI-suggested detail"),
            detail=str(raw_item.get("detail") or quote),
            evidence=evidence,
            source=FindingSource.AI_SUGGESTION,
            needs_review=True,
            reason="Suggested by optional AI and verified against exact original text; awaiting human review.",
        )
    except Exception:
        return None


def _call_gemini_api(original_text: str) -> List[dict]:
    """Call Gemini REST API server-side if BRIEFREADY_AI_API_KEY is configured."""
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.AI_MODEL}:generateContent?key={settings.AI_API_KEY}"
    )
    data = _post_json(
        url,
        {
            "contents": [{"parts": [{"text": _build_ai_prompt(original_text)}]}],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json",
            },
        },
        headers={},
    )
    text_out = (
        data.get("candidates", [{}])[0]
        .get("content", {})
        .get("parts", [{}])[0]
        .get("text", "[]")
    )
    return _parse_json_candidates(text_out)


def _call_openai_api(original_text: str) -> List[dict]:
    """Call OpenAI (or OpenAI-compatible) Chat Completions API server-side."""
    url = settings.AI_BASE_URL or "https://api.openai.com/v1/chat/completions"
    data = _post_json(
        url,
        {
            "model": settings.AI_MODEL,
            "temperature": 0.1,
            "messages": [
                {"role": "user", "content": _build_ai_prompt(original_text)},
            ],
        },
        headers={"Authorization": f"Bearer {settings.AI_API_KEY}"},
    )
    text_out = (
        data.get("choices", [{}])[0]
        .get("message", {})
        .get("content", "[]")
    )
    return _parse_json_candidates(text_out)


def _call_anthropic_api(original_text: str) -> List[dict]:
    """Call Anthropic Messages API server-side."""
    url = settings.AI_BASE_URL or "https://api.anthropic.com/v1/messages"
    data = _post_json(
        url,
        {
            "model": settings.AI_MODEL,
            "max_tokens": 1024,
            "temperature": 0.1,
            "messages": [
                {"role": "user", "content": _build_ai_prompt(original_text)},
            ],
        },
        headers={
            "x-api-key": settings.AI_API_KEY,
            "anthropic-version": "2023-06-01",
        },
    )
    content_blocks = data.get("content", [])
    text_out = content_blocks[0].get("text", "[]") if content_blocks else "[]"
    return _parse_json_candidates(text_out)


def _call_provider(provider: str, original_text: str) -> Optional[List[dict]]:
    if provider == "gemini":
        return _call_gemini_api(original_text)
    if provider == "openai":
        return _call_openai_api(original_text)
    if provider == "anthropic":
        return _call_anthropic_api(original_text)
    return None


def run_optional_ai_step(
    original_text: str,
    rule_findings: List[Finding],
    use_ai: bool,
    signals: Optional[NlpSignals] = None,
) -> Tuple[List[Finding], bool, str, Optional[str]]:
    """Run optional AI step with EvidenceLock validation and safe fallback.

    Returns:
        (ai_suggestions, ai_used, ai_status, ai_notice)
    """
    if not use_ai:
        return [], False, "disabled", None

    if not settings.AI_API_KEY:
        return (
            [],
            False,
            "fallback_to_rules",
            "Optional AI mode was requested, but no server-side AI API key is configured. Fell back to rule-based analysis.",
        )

    if settings.AI_PROVIDER not in ("gemini", "openai", "anthropic"):
        return (
            [],
            False,
            "fallback_to_rules",
            f"Unsupported AI provider '{settings.AI_PROVIDER}'. Fell back cleanly to rule-based analysis.",
        )

    existing_quotes = {
        f.evidence.quote.lower()
        for f in rule_findings
        if f.evidence is not None
    }

    try:
        raw_candidates = _call_provider(settings.AI_PROVIDER, original_text) or []
        validated: List[Finding] = []
        rejected = 0
        for idx, item in enumerate(raw_candidates, start=1):
            if isinstance(item, dict):
                finding = validate_ai_candidate(item, original_text, idx, existing_quotes)
                if finding is not None:
                    validated.append(finding)
                    existing_quotes.add(finding.evidence.quote.lower())
                else:
                    rejected += 1
            else:
                rejected += 1

        if not validated and rejected:
            return (
                [],
                False,
                "fallback_to_rules",
                f"Optional AI returned {rejected} suggestion(s) that failed EvidenceLock "
                "quote verification. Fell back cleanly to rule-based analysis.",
            )

        if validated:
            rejected_note = (
                f" {rejected} suggestion(s) failed EvidenceLock and were discarded."
                if rejected
                else ""
            )
            notice = (
                f"Optional AI ({settings.AI_PROVIDER}: {settings.AI_MODEL}) suggestions are shown "
                "separately and require human review; rule results were not overridden."
                f"{rejected_note}"
            )
        else:
            notice = (
                f"Optional AI ({settings.AI_PROVIDER}: {settings.AI_MODEL}) returned no additional "
                "exact-quote candidates; rule results are unchanged."
            )
        return validated, True, "active", notice
    except Exception:
        return (
            [],
            False,
            "fallback_to_rules",
            "Optional AI service failed or timed out. Fell back cleanly to rule-based analysis.",
        )
