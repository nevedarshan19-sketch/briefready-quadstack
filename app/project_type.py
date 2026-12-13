"""Deterministic project-type context for ScopeRadar.

The project type is inferred only from explicit words in the untouched client
request. It never adds requirements and never changes coverage scoring; it only
makes the existing explanations more specific.

Detected values:
  - website      -> website / web presence wording
  - application  -> app, platform, dashboard, software wording
  - logo_design  -> logo, branding, or visual-deliverable wording
  - mixed        -> at least two of the groups above are stated
  - unknown      -> no explicit project-type wording was found
"""

from dataclasses import dataclass
import re
from typing import Dict, List, Sequence, Tuple

from app.schemas import ClientQuestion
from app.scope_language import is_negated_mention


@dataclass(frozen=True)
class ProjectTypeContext:
    key: str
    label: str
    reason: str
    question_context: str


_PATTERNS: Tuple[Tuple[str, str, re.Pattern], ...] = (
    (
        "website",
        "Website",
        re.compile(
            r"\b(?:website|web\s+site|webpage|web\s+page|landing\s+page|"
            r"microsite|online\s+store|e-?commerce)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "application",
        "Application",
        re.compile(
            r"\b(?:app|application|mobile\s+app|web\s+app|platform|dashboard|"
            r"portal|software|saas)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "logo_design",
        "Logo / Design",
        re.compile(
            r"\b(?:logos?|branding|brand\s+identity|visual\s+identity|"
            r"posters?|flyers?|banners?|social\s+media\s+(?:posts?|graphics?)|"
            r"instagram\s+posts?|graphic\s+design)\b",
            re.IGNORECASE,
        ),
    ),
)

_LABELS: Dict[str, str] = {
    "website": "Website",
    "application": "Application",
    "logo_design": "Logo / Design",
    "mixed": "Mixed scope",
    "unknown": "Unspecified",
}

_QUESTION_CONTEXT: Dict[str, str] = {
    "website": "For a website, this shapes page structure, content, and launch scope.",
    "application": "For an application, this shapes platform, data flow, and build scope.",
    "logo_design": "For logo/design work, this shapes deliverables, revision rounds, and brand consistency.",
    "mixed": "For mixed web and design scope, this shapes how build and creative deliverables are sequenced.",
    "unknown": "Confirming the project type keeps scope, cost, and acceptance aligned.",
}

_UNKNOWN_REASON = "No explicit website, application, or design deliverable was stated."


def _matched_quotes(text: str) -> Tuple[List[str], List[str]]:
    """Return (detected type keys, exact matched phrases) in deterministic order."""
    keys: List[str] = []
    quotes: List[str] = []
    seen_quotes = set()

    for key, _label, pattern in _PATTERNS:
        # An excluded technology ("do not build a website") must never define
        # the project type.
        matches = [
            m.group(0).strip()
            for m in pattern.finditer(text)
            if not is_negated_mention(text, m.start(), m.end())
        ]
        if not matches:
            continue
        keys.append(key)
        for quote in matches:
            lowered = quote.lower()
            if lowered not in seen_quotes:
                seen_quotes.add(lowered)
                quotes.append(quote)

    return keys, quotes


def detect_project_type(text: str) -> ProjectTypeContext:
    """Infer project type from explicit wording only."""
    keys, quotes = _matched_quotes(text or "")

    if not keys:
        return ProjectTypeContext(
            key="unknown",
            label=_LABELS["unknown"],
            reason=_UNKNOWN_REASON,
            question_context=_QUESTION_CONTEXT["unknown"],
        )

    key = "mixed" if len(keys) > 1 else keys[0]

    shown = quotes[:4]
    quoted = ", ".join(f'"{q}"' for q in shown)
    if len(quotes) > len(shown):
        quoted += ", …"
    reason = f"Detected from client wording: {quoted}."

    return ProjectTypeContext(
        key=key,
        label=_LABELS[key],
        reason=reason,
        question_context=_QUESTION_CONTEXT[key],
    )


def apply_project_context(
    questions: Sequence[ClientQuestion], context: ProjectTypeContext
) -> List[ClientQuestion]:
    """Add a concise, project-specific scope note to High-priority questions."""
    for question in questions:
        priority = getattr(question.priority, "value", question.priority)
        if priority != "High":
            continue
        suffix = f"Scope context: {context.question_context}"
        if suffix not in question.why_it_matters:
            question.why_it_matters = f"{question.why_it_matters.rstrip()} {suffix}"
    return list(questions)
