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
from typing import List, Optional, Tuple
import urllib.error
import urllib.request

from app.config import settings
from app.nlp_helper import NlpSignals
from app.schemas import (
    EvidenceSpan,
    Finding,
    FindingLabel,
    FindingPolarity,
    FindingSource,
)


NEGATION_CONTEXT_RE = re.compile(
    r"\b(not required|no need|do not|don't|dont|without|exclude|excluding|never|not needed|no)\b",
    re.IGNORECASE,
)
UNCERTAINTY_CONTEXT_RE = re.compile(
    r"\b(maybe|perhaps|possibly|might|could|probably|flexible|tbd|not sure|if possible|asap|soon|modern|simple|fast)\b",
    re.IGNORECASE,
)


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

    # Avoid duplicating findings already caught by deterministic rules
    if quote.lower() in existing_quotes:
        return None

    # Context check: nearby negation or uncertainty must prevent 'Confirmed' required status
    window_start = max(0, start - 35)
    window_end = min(len(original_text), end + 35)
    context_window = original_text[window_start:window_end]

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
            category=str(raw_item.get("category") or "Features & Scope"),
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
    prompt = (
        "Extract any explicit or vague project requirement candidates from the text below.\n"
        "Return ONLY a JSON array of objects with keys: category, label ('Confirmed'|'Unclear'), "
        "polarity ('required'|'excluded'|'constraint'|'unknown'), title, detail, quote.\n"
        "The 'quote' MUST be an exact verbatim substring from the input text.\n\n"
        f"INPUT:\n{original_text}"
    )
    payload = json.dumps(
        {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.1},
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=settings.AI_TIMEOUT_SECONDS) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    text_out = (
        data.get("candidates", [{}])[0]
        .get("content", {})
        .get("parts", [{}])[0]
        .get("text", "[]")
    )
    # Strip markdown code fences if present
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text_out.strip())
    parsed = json.loads(cleaned)
    return parsed if isinstance(parsed, list) else []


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

    existing_quotes = {
        f.evidence.quote.lower()
        for f in rule_findings
        if f.evidence is not None
    }

    try:
        raw_candidates = _call_gemini_api(original_text)
        validated: List[Finding] = []
        for idx, item in enumerate(raw_candidates, start=1):
            if isinstance(item, dict):
                finding = validate_ai_candidate(item, original_text, idx, existing_quotes)
                if finding is not None:
                    validated.append(finding)
        return (
            validated,
            True,
            "active",
            "Optional AI suggestions are shown separately and require human review; rule results were not overridden.",
        )
    except Exception:
        return (
            [],
            False,
            "fallback_to_rules",
            "Optional AI service failed or timed out. Fell back cleanly to rule-based analysis.",
        )
