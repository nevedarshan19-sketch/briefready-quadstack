"""Canonical ScopeRadar categories for BriefReady Sigma.

Single source of truth shared by the analysis engine, AI validation, output
builder, ClarifyLoop, frontend contract docs, and tests.

Round 3 uses eight business decision categories. Each category carries a
weight so the overall coverage number is explainable: it is the weighted
mean of category scores, not a flat average.
"""

from typing import Dict, List

SCOPERADAR_CATEGORIES: List[str] = [
    "Objective & Business Goals",
    "Target Users",
    "Functional Requirements",
    "UI/UX",
    "Technical & Integrations",
    "Data, Security & Privacy",
    "Deliverables & Acceptance",
    "Timeline, Budget & Constraints",
]

# Weights sum to 100 so overall_score is a true weighted percentage.
CATEGORY_WEIGHTS: Dict[str, int] = {
    "Objective & Business Goals": 15,
    "Target Users": 10,
    "Functional Requirements": 20,
    "UI/UX": 10,
    "Technical & Integrations": 10,
    "Data, Security & Privacy": 10,
    "Deliverables & Acceptance": 15,
    "Timeline, Budget & Constraints": 10,
}

# Categories whose gaps block a confident estimate.
CRITICAL_CATEGORIES: List[str] = [
    "Objective & Business Goals",
    "Target Users",
    "Functional Requirements",
    "Deliverables & Acceptance",
    "Timeline, Budget & Constraints",
]

# Plain-language rationale shown next to each ScopeRadar category. These are
# product explanations, not client evidence, so they never claim a requirement
# is covered.
CATEGORY_RATIONALE: Dict[str, str] = {
    "Objective & Business Goals": (
        "Defines the core deliverable and business outcome, so effort is not "
        "spent building the wrong product."
    ),
    "Target Users": (
        "Who the product serves changes features, tone, permissions, and "
        "acceptance criteria."
    ),
    "Functional Requirements": (
        "The concrete actions and features determine build scope, architecture, "
        "and cost."
    ),
    "UI/UX": (
        "Visual and usability expectations must be testable to avoid redesign "
        "and subjective sign-off disputes."
    ),
    "Technical & Integrations": (
        "Stack, hosting, and third-party integrations affect architecture, "
        "security, and timeline."
    ),
    "Data, Security & Privacy": (
        "How user data is handled creates legal, security, and maintenance "
        "obligations."
    ),
    "Deliverables & Acceptance": (
        "Clear handover outputs and sign-off criteria prevent scope creep and "
        "payment disputes."
    ),
    "Timeline, Budget & Constraints": (
        "Time, money, and explicit exclusions bound what can realistically be "
        "delivered."
    ),
}


def category_coverage_explanation(
    status: object,
    confirmed: int,
    unclear: int,
    missing: int,
    excluded: int,
    answered: int = 0,
) -> str:
    """Explain, in deterministic wording, why a category is or is not complete.

    Exclusions are decisions, not coverage and not gaps, so they are reported
    separately and never described as missing. User-provided answers are also
    reported separately from original evidence.
    """
    status_value = getattr(status, "value", status)
    counts: List[str] = []
    if confirmed:
        counts.append(f"{confirmed} confirmed")
    if answered:
        counts.append(f"{answered} user-provided")
    if unclear:
        counts.append(f"{unclear} unclear")
    if missing:
        counts.append(f"{missing} missing")
    if excluded:
        counts.append(f"{excluded} excluded (not counted as a gap)")

    if status_value == "complete":
        if confirmed:
            covered = [f"{confirmed} confirmed"]
            if answered:
                covered.append(f"{answered} user-provided")
            tail = " Exclusions are recorded separately." if excluded else ""
            return f"Complete: {_plural_items(covered)}.{tail}"
        if answered:
            return (
                f"Complete: {_plural(answered, 'user-provided answer')} now "
                "covers every tracked decision in this category."
            )
        if excluded:
            return (
                f"Complete: {_plural(excluded, 'explicit exclusion')}. Excluded "
                "items are decisions and are not counted as missing."
            )
        return "Complete: all tracked decisions are confirmed."

    if status_value == "unclear":
        if missing:
            tail = (
                f" {_plural(excluded, 'exclusion')} recorded separately."
                if excluded
                else ""
            )
            return (
                f"Coverage uncertain: {_plural(unclear, 'ambiguous statement')} and "
                f"{_plural(missing, 'unanswered decision')} remain.{tail}"
            )
        return (
            f"Unclear: {_plural(unclear, 'ambiguous statement')} "
            f"{'needs' if unclear == 1 else 'need'} client confirmation before "
            "any of it counts as coverage."
        )

    if status_value == "partial":
        if answered and unclear == 0 and missing == 0 and confirmed == 0:
            return (
                f"Partial: {_plural(answered, 'user-provided answer')}, but no "
                "original requirement evidence was confirmed in this category."
            )
        return (
            "Coverage incomplete: "
            + ", ".join(counts)
            + ". Unresolved decisions still block a confident estimate."
        )

    if missing:
        tail = (
            f" {_plural(excluded, 'explicit exclusion')} recorded separately."
            if excluded
            else ""
        )
        return (
            f"Missing: {_plural(missing, 'tracked decision')} still unanswered, "
            f"with no confirmed requirement evidence.{tail}"
        )
    return "No client decision recorded yet; this category is treated as missing."


def _plural(count: int, noun: str) -> str:
    """Render '1 answer' / '2 answers' deterministically."""
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def _plural_items(items: List[str]) -> str:
    """Join count phrases with correct agreement for the trailing noun."""
    joined = ", ".join(items)
    total = sum(int(item.split(" ", 1)[0]) for item in items)
    return f"{joined} {'decision' if total == 1 else 'decisions'}"


def score_category(
    confirmed: int,
    unclear: int,
    missing: int,
    excluded: int,
    answered: int = 0,
):
    """Single source of truth for category status and score.

    Used by both the initial analysis and ClarifyLoop re-scoring so an answer can
    never lower coverage. An empty category is never complete, and answers that
    are the only coverage stay partial because they lack original evidence.
    """
    from app.schemas import CategoryStatus

    open_gaps = unclear + missing
    covered = confirmed + answered

    if confirmed + answered + open_gaps + excluded == 0:
        return CategoryStatus.MISSING, 0

    if open_gaps == 0:
        if confirmed > 0:
            return CategoryStatus.COMPLETE, 100
        if answered > 0:
            return CategoryStatus.PARTIAL, 75
        if excluded > 0:
            return CategoryStatus.COMPLETE, 100
        return CategoryStatus.MISSING, 0

    if covered > 0:
        return CategoryStatus.PARTIAL, max(25, 100 - 25 * open_gaps)

    if unclear > 0:
        score = 40 if missing == 0 else max(25, 100 - 25 * open_gaps)
        return CategoryStatus.UNCLEAR, score

    return CategoryStatus.MISSING, 0

# Default brief field a category writes into. Merged categories are resolved
# more precisely by the output builder and ClarifyLoop using finding titles
# and the linked question text.
CATEGORY_TO_BRIEF_FIELD: Dict[str, str] = {
    "Objective & Business Goals": "objective",
    "Target Users": "target_users",
    "Functional Requirements": "functional_requirements",
    "UI/UX": "ui_ux",
    "Technical & Integrations": "technical_requirements",
    "Data, Security & Privacy": "data_security",
    "Deliverables & Acceptance": "acceptance_criteria",
    "Timeline, Budget & Constraints": "constraints",
}

# Backward-compatible aliases for the Round 2 product categories.
LEGACY_CATEGORY_ALIASES: Dict[str, str] = {
    "Project Type & Objective": "Objective & Business Goals",
    "Features & Scope": "Functional Requirements",
    "Design & References": "UI/UX",
    "Budget": "Timeline, Budget & Constraints",
    "Timeline": "Timeline, Budget & Constraints",
    "Content & Responsibilities": "Deliverables & Acceptance",
    "Exclusions & Constraints": "Timeline, Budget & Constraints",
    "Acceptance Criteria": "Deliverables & Acceptance",
}


def normalize_category(raw: object) -> str:
    """Map free-form or legacy category labels onto the canonical eight."""
    if not isinstance(raw, str):
        return "Functional Requirements"
    cleaned = raw.strip()
    if not cleaned:
        return "Functional Requirements"
    for cat in SCOPERADAR_CATEGORIES:
        if cat.lower() == cleaned.lower():
            return cat
    for alias, cat in LEGACY_CATEGORY_ALIASES.items():
        if alias.lower() == cleaned.lower():
            return cat
    return "Functional Requirements"


def weight_for(category: str) -> int:
    return CATEGORY_WEIGHTS.get(normalize_category(category), 0)
