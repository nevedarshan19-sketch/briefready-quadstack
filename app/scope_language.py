"""Shared deterministic scope-language helpers.

Used by project-type detection and the analysis engine so exclusions are read
the same way everywhere. Offsets always refer to the untouched original text.
"""

import re
from typing import Optional, Tuple

# Cues that turn a following object into an exclusion ("Do not build X",
# "No need for X", "Without X", "Out of scope: X", "Not yet X").
NEGATION_CUE_RE = re.compile(
    r"\b(?:do\s+not|don't|dont|not\s+required|not\s+needed|no\s+need(?:\s+for)?|"
    r"without|exclude|excluding|excluded|never|remove|removed|skip|drop|"
    r"shouldn'?t|should\s+not|must\s+not|no\s+longer|out\s+of\s+scope|"
    r"not\s+yet|at\s+this\s+stage|for\s+now|nahi|nahin|mat)\b",
    re.IGNORECASE,
)

# Cues that follow the object ("payments are not required", "billing excluded",
# "payments nahi chahiye").
TRAILING_EXCLUSION_RE = re.compile(
    r"^\s*(?:is|are|was|were|will\s+be|has\s+been|have\s+been)?\s*"
    r"(?P<cue>not\s+required|not\s+needed|not\s+included|excluded|removed|"
    r"out\s+of\s+scope|not\s+yet|nahi(?:\s+chahiye)?)\b",
    re.IGNORECASE,
)

# "not a website", "no app" — the cue directly precedes the object.
_IMMEDIATE_NEGATION_RE = re.compile(
    r"\b(?:not|no)\s+(?:a|an|the)?\s*$",
    re.IGNORECASE,
)

# "No workout history or progress tracking" — a bare "no" can govern a short
# coordinated object list. The body is deliberately restricted so a new clause
# or a directive verb cannot inherit the negation.
_COORDINATED_NEGATION_RE = re.compile(
    r"\b(?:not|no)\s+(?:a|an|the)?\s*"
    r"(?P<body>[A-Za-z][A-Za-z0-9 '/&-]{0,60}?)"
    r"(?:,?\s+(?:or|and)\s+(?:a|an|the)?\s*)$",
    re.IGNORECASE,
)

CLAUSE_VERB_RE = re.compile(
    r"\b(?:build|create|make|need|want|design|develop|add|include|provide|"
    r"support|handle|use|launch|deliver|implement)\b",
    re.IGNORECASE,
)

# "no website or billing required", "no login or payments", "no GDPR compliance needed"
_NO_LIST_RE = re.compile(r"\bno\b", re.IGNORECASE)
_CONTRAST_OR_POSITIVE_VERB_RE = re.compile(
    r"\b(?:but|however|instead|though|although|rather|build|make|create|need|want|have|support|require|add|include)\b",
    re.IGNORECASE,
)

_BOUNDARY_RE = re.compile(r"[.!?;\n]")


def clause_bounds(text: str, start: int, end: int) -> Tuple[int, int]:
    """Return sentence/clause bounds around [start:end] without punctuation."""
    left = 0
    for match in _BOUNDARY_RE.finditer(text, 0, start):
        left = match.end()
    boundary = _BOUNDARY_RE.search(text, end)
    right = boundary.start() if boundary else len(text)
    return left, right


def exclusion_cue(
    text: str, start: int, end: int
) -> Optional[Tuple[int, int, str]]:
    """Return (cue_start, cue_end, side) when this mention is excluded.

    side is "leading" when the cue precedes the object and "trailing" when the
    object is followed by wording such as "is not required".
    """
    clause_start, clause_end = clause_bounds(text, start, end)

    prefix = text[clause_start:start]
    leading = list(NEGATION_CUE_RE.finditer(prefix))
    if leading:
        match = leading[-1]
        between = prefix[match.end() :]
        # A contrast between the cue and the object means the object is not
        # actually the thing being excluded ("don't have a budget, but need a
        # website"). A new directive after a comma also starts a new thought
        # ("without a website, build an app").
        if not re.search(
            r"\b(?:but|however|instead|though|although|rather)\b",
            between,
            re.IGNORECASE,
        ) and not re.search(
            r"[,;:]\s*(?:(?:and|then|also)\s+)?(?:please\s+)?"
            r"(?:build|create|make|need|want|design|develop|add|include|"
            r"provide|support|handle|use|launch|deliver|implement)\b",
            between,
            re.IGNORECASE,
        ):
            return clause_start + match.start(), clause_start + match.end(), "leading"

    immediate = _IMMEDIATE_NEGATION_RE.search(prefix)
    if immediate:
        return (
            clause_start + immediate.start(),
            clause_start + immediate.end(),
            "leading",
        )

    coordinated = _COORDINATED_NEGATION_RE.search(prefix)
    if coordinated:
        body = coordinated.group("body")
        if not re.search(r"[,;:]", body) and not CLAUSE_VERB_RE.search(body):
            return (
                clause_start + coordinated.start(),
                clause_start + coordinated.end("body"),
                "leading",
            )

    no_matches = list(_NO_LIST_RE.finditer(prefix))
    if no_matches:
        no_m = no_matches[-1]
        between = prefix[no_m.end() :]
        words_between = re.findall(r"[A-Za-z0-9'-]+", between)
        if (
            len(words_between) <= 4
            and not _CONTRAST_OR_POSITIVE_VERB_RE.search(between)
            and ("," not in between or re.search(r"\b(?:or|and)\b", between, re.IGNORECASE))
        ):
            return (
                clause_start + no_m.start(),
                clause_start + no_m.end(),
                "leading",
            )

    suffix = text[end:clause_end]
    trailing = TRAILING_EXCLUSION_RE.match(suffix)
    if trailing:
        return (
            end + trailing.start("cue"),
            end + trailing.end("cue"),
            "trailing",
        )

    return None


def is_negated_mention(text: str, start: int, end: int) -> bool:
    return exclusion_cue(text, start, end) is not None


def first_positive_match(text: str, pattern: str) -> Optional[re.Match]:
    """First match that is not inside an exclusion context."""
    regex = re.compile(pattern, re.IGNORECASE)
    for match in regex.finditer(text):
        if not is_negated_mention(text, match.start(), match.end()):
            return match
    return None
