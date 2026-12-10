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
