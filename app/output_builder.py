"""Output Builder for BriefReady Sigma (Backend / Output).

Builds the StructuredBrief, Deliverables Checklist, and ranked ClientQuestions
strictly from EvidenceLock-validated findings. Never invents details:
- Positive confirmed deliverables / functional requirements -> deliverables + checklist
- Exclusions -> exclusions only (NEVER in checklist)
- Budget / timeline / constraints -> dedicated fields
- Target users, UI/UX, technical, data/security -> dedicated fields
- Unclear or Missing decisions -> 'To be confirmed' + ranked questions
"""

from typing import Dict, List, Set, Tuple

from app.schemas import (
    ChecklistItem,
    ClientQuestion,
    Finding,
    FindingLabel,
    FindingPolarity,
    QuestionPriority,
    StructuredBrief,
)

_STRING_FIELDS = (
    "objective",
    "target_users",
    "ui_ux",
    "technical_requirements",
    "data_security",
    "content_and_responsibilities",
    "acceptance_criteria",
    "budget",
    "timeline",
)


def _title_text(f: Finding) -> str:
    return f"{f.title} {f.detail}".lower()


def _classify_field(f: Finding) -> str:
    """Map a finding to the single StructuredBrief field it feeds."""
    text = _title_text(f)
    cat = f.category

    if f.polarity == FindingPolarity.EXCLUDED:
        return "exclusions"

    if f.polarity == FindingPolarity.CONSTRAINT:
        if "budget" in text or "price" in text or "cost" in text:
            return "budget"
        if "timeline" in text or "date" in text or "due" in text or "deliver" in text:
            return "timeline"
        if cat == "Data, Security & Privacy":
            return "data_security"
        return "constraints"

    if cat == "Objective & Business Goals":
        return "objective"
    if cat == "Target Users":
        return "target_users"
    if cat == "Functional Requirements":
        return "functional_requirements"
    if cat == "UI/UX":
        return "ui_ux"
    if cat == "Technical & Integrations":
        return "technical_requirements"
    if cat == "Data, Security & Privacy":
        return "data_security"
    if cat == "Deliverables & Acceptance":
        if "content" in text or "responsib" in text or "supplies" in text or "provide" in text:
            return "content_and_responsibilities"
        if "accept" in text or "revision" in text or "done" in text or "sign" in text:
            return "acceptance_criteria"
        return "deliverables"
    if cat == "Timeline, Budget & Constraints":
        if "budget" in text:
            return "budget"
        if "timeline" in text or "date" in text or "due" in text:
            return "timeline"
        return "constraints"
    return "deliverables"


def build_outputs(
    findings: List[Finding],
    questions: List[ClientQuestion],
) -> Tuple[StructuredBrief, List[ChecklistItem], List[ClientQuestion]]:
    """Build brief, checklist, and prioritized questions from validated findings."""
    brief = StructuredBrief()
    checklist: List[ChecklistItem] = []

    string_parts: Dict[str, List[str]] = {key: [] for key in _STRING_FIELDS}
    deliverables: List[str] = []
    exclusions: List[str] = []
    functional_requirements: List[str] = []
    open_items: List[str] = []

    checklist_idx = 1
    seen_tasks: Set[str] = set()

    def add_checklist(task: str, category: str, evidence) -> None:
        nonlocal checklist_idx
        key = task.strip().lower()
        if not key or key in seen_tasks:
            return
        seen_tasks.add(key)
        checklist.append(
            ChecklistItem(
                id=f"chk_{checklist_idx}",
                task=task,
                category=category,
                evidence=evidence,
            )
        )
        checklist_idx += 1

    for f in findings:
        if f.label == FindingLabel.CONFIRMED and f.evidence is not None:
            field = _classify_field(f)

            if field == "exclusions":
                if f.detail not in exclusions:
                    exclusions.append(f.detail)
            elif field == "deliverables":
                if f.detail not in deliverables:
                    deliverables.append(f.detail)
                add_checklist(f.detail, f.category, f.evidence)
            elif field == "functional_requirements":
                if f.detail not in functional_requirements:
                    functional_requirements.append(f.detail)
                add_checklist(f.detail, f.category, f.evidence)
            elif field == "objective":
                string_parts["objective"].append(f.detail)
                if f.detail not in deliverables:
                    deliverables.append(f.detail)
                add_checklist(f.detail, f.category, f.evidence)
            elif field in string_parts:
                string_parts[field].append(f.detail)
            else:
                if f.detail not in deliverables:
                    deliverables.append(f.detail)
                add_checklist(f.detail, f.category, f.evidence)

        elif f.label in (FindingLabel.UNCLEAR, FindingLabel.MISSING):
            open_items.append(f"{f.category}: {f.title}")

    for key in _STRING_FIELDS:
        if string_parts[key]:
            setattr(brief, key, "; ".join(string_parts[key]))

    brief.deliverables = deliverables
    brief.functional_requirements = functional_requirements
    brief.exclusions = exclusions
    brief.open_items = open_items

    priority_order = {
        QuestionPriority.HIGH: 0,
        QuestionPriority.MEDIUM: 1,
        QuestionPriority.LOW: 2,
    }
    sorted_questions = sorted(questions, key=lambda q: priority_order.get(q.priority, 3))

    return brief, checklist, sorted_questions
