"""Output Builder for BriefReady (Darshan Neve - Backend / Output).

Builds the StructuredBrief, Deliverables Checklist, and ranked ClientQuestions
strictly from EvidenceLock-validated findings. Never invents details:
- Positive confirmed deliverables -> deliverables + checklist
- Exclusions -> exclusions only (NEVER in checklist)
- Constraints (budget, timeline, design limits) -> constraints / dedicated fields
- Unclear or Missing decisions -> 'To be confirmed' + ranked questions
"""

from typing import List, Tuple
from app.schemas import (
    ChecklistItem,
    ClientQuestion,
    Finding,
    FindingLabel,
    FindingPolarity,
    QuestionPriority,
    StructuredBrief,
)


def build_outputs(
    findings: List[Finding],
    questions: List[ClientQuestion],
) -> Tuple[StructuredBrief, List[ChecklistItem], List[ClientQuestion]]:
    """Build brief, checklist, and prioritized questions from validated findings."""
    brief = StructuredBrief()
    checklist: List[ChecklistItem] = []

    objective_parts: List[str] = []
    responsibility_parts: List[str] = []
    acceptance_parts: List[str] = []
    budget_parts: List[str] = []
    timeline_parts: List[str] = []
    open_items: List[str] = []

    checklist_idx = 1

    for f in findings:
        if f.label == FindingLabel.CONFIRMED and f.evidence is not None:
            if f.polarity == FindingPolarity.EXCLUDED:
                # Exclusions stay separate and NEVER enter the checklist
                brief.exclusions.append(f.detail)
            elif f.polarity == FindingPolarity.CONSTRAINT:
                if f.category == "Budget":
                    budget_parts.append(f.detail)
                elif f.category == "Timeline":
                    timeline_parts.append(f.detail)
                else:
                    brief.constraints.append(f.detail)
            elif f.polarity == FindingPolarity.REQUIRED:
                if f.category == "Project Type & Objective":
                    objective_parts.append(f.detail)
                    brief.deliverables.append(f.detail)
                    checklist.append(
                        ChecklistItem(
                            id=f"chk_{checklist_idx}",
                            task=f.detail,
                            category=f.category,
                            evidence=f.evidence,
                            source=f.source,
                        )
                    )
                    checklist_idx += 1
                elif f.category == "Content & Responsibilities":
                    responsibility_parts.append(f.detail)
                elif f.category == "Acceptance Criteria":
                    acceptance_parts.append(f.detail)
                else:
                    brief.deliverables.append(f.detail)
                    checklist.append(
                        ChecklistItem(
                            id=f"chk_{checklist_idx}",
                            task=f.detail,
                            category=f.category,
                            evidence=f.evidence,
                            source=f.source,
                        )
                    )
                    checklist_idx += 1
        elif f.label in (FindingLabel.UNCLEAR, FindingLabel.MISSING):
            open_items.append(f"{f.category}: {f.title}")

    if objective_parts:
        brief.objective = "; ".join(objective_parts)
    if budget_parts:
        brief.budget = "; ".join(budget_parts)
    if timeline_parts:
        brief.timeline = "; ".join(timeline_parts)
    if responsibility_parts:
        brief.content_and_responsibilities = "; ".join(responsibility_parts)
    if acceptance_parts:
        brief.acceptance_criteria = "; ".join(acceptance_parts)

    brief.open_items = open_items

    # Sort questions: High priority first, then Medium, then Low
    priority_order = {
        QuestionPriority.HIGH: 0,
        QuestionPriority.MEDIUM: 1,
        QuestionPriority.LOW: 2,
    }
    sorted_questions = sorted(questions, key=lambda q: priority_order.get(q.priority, 3))

    return brief, checklist, sorted_questions
