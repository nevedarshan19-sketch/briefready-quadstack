"""Analysis Bridge & Baseline Rule Core (Integration point for Darshan Bhoge's Analysis Module).

Darshan Bhoge owns the full rule set, EvidenceLock, and ScopeRadar.
Darshan Neve's backend calls `run_analysis(original_text, signals)` and consumes
the standardized Findings, ClientQuestions, and ScopeRadarReport defined in schemas.py.

This module provides:
1. A clean pluggable hook (`register_analysis_engine`) for Darshan Bhoge's engine.
2. A working deterministic baseline rule engine (EvidenceLock v1 + ScopeRadar v1)
   so the FastAPI backend works end-to-end immediately and handles all Round 1 examples.
"""

import re
from typing import Callable, List, Optional, Tuple

from app.categories import (
    CATEGORY_WEIGHTS,
    CRITICAL_CATEGORIES,
    SCOPERADAR_CATEGORIES,
)
from app.nlp_helper import NlpSignals
from app.project_type import apply_project_context, detect_project_type
from app.schemas import (
    CategoryScore,
    CategoryStatus,
    ClientQuestion,
    EvidenceSpan,
    Finding,
    FindingLabel,
    FindingPolarity,
    FindingSource,
    QuestionPriority,
    ScopeRadarReport,
)

AnalysisCallable = Callable[
    [str, NlpSignals],
    Tuple[List[Finding], List[ClientQuestion], ScopeRadarReport],
]

_external_engine: Optional[AnalysisCallable] = None


def register_analysis_engine(engine_fn: AnalysisCallable) -> None:
    """Allow Darshan Bhoge's analysis module to plug directly into the backend."""
    global _external_engine
    _external_engine = engine_fn


def _make_span(original_text: str, start: int, end: int) -> EvidenceSpan:
    """EvidenceLock check: guarantee quote equals exact substring at [start:end]."""
    quote = original_text[start:end]
    return EvidenceSpan(quote=quote, start=start, end=end)


def _clause_window(text: str, start: int, end: int, left: int = 35, right: int = 35) -> str:
    """Return local window clipped at sentence boundaries so adjacent sentences do not bleed."""
    raw_left = text[max(0, start - left) : start]
    raw_right = text[end : min(len(text), end + right)]
    # Clip at last sentence boundary on the left and first sentence boundary on the right
    for sep in (".", "!", "?", "\n"):
        if sep in raw_left:
            raw_left = raw_left.rsplit(sep, 1)[-1]
        if sep in raw_right:
            raw_right = raw_right.split(sep, 1)[0]
    return (raw_left + text[start:end] + raw_right).lower()


def _has_nearby_negation(text: str, start: int, end: int) -> bool:
    window = _clause_window(text, start, end, 35, 35)
    return bool(
        re.search(
            r"\b(not required|no need|do not|don't|dont|without|exclude|excluding|never|not needed|remove)\b",
            window,
        )
    )


def _has_nearby_uncertainty(text: str, start: int, end: int) -> bool:
    window = _clause_window(text, start, end, 30, 30)
    return bool(
        re.search(
            r"\b(maybe|perhaps|possibly|might|could|probably|flexible|tbd|not sure|if possible)\b",
            window,
        )
    )


def _baseline_analyze(
    original_text: str, signals: NlpSignals
) -> Tuple[List[Finding], List[ClientQuestion], ScopeRadarReport]:
    """Deterministic EvidenceLock v1 + ScopeRadar v1 baseline."""
    findings: List[Finding] = []
    questions: List[ClientQuestion] = []
    fid = 1
    qid = 1

    def next_fid() -> str:
        nonlocal fid
        val = f"f_{fid}"
        fid += 1
        return val

    def next_qid() -> str:
        nonlocal qid
        val = f"q_{qid}"
        qid += 1
        return val

    # 1. Project Type & Objective
    proj_match = re.search(
        r"\b(?:build|make|create|need|design|develop)\s+(?:a|an)?\s*[^.!?\n]{3,60}?\b(?:website|site|app|application|logo|store|platform|dashboard|posts?)\b",
        original_text,
        re.IGNORECASE,
    )
    if proj_match:
        span = _make_span(original_text, proj_match.start(), proj_match.end())
        findings.append(
            Finding(
                id=next_fid(),
                category="Objective & Business Goals",
                label=FindingLabel.CONFIRMED,
                polarity=FindingPolarity.REQUIRED,
                title="Project type identified",
                detail=span.quote,
                evidence=span,
                source=FindingSource.RULES,
            )
        )
    else:
        findings.append(
            Finding(
                id=next_fid(),
                category="Objective & Business Goals",
                label=FindingLabel.MISSING,
                polarity=FindingPolarity.UNKNOWN,
                title="Project type not stated",
                detail="To be confirmed",
            )
        )
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.HIGH,
                category="Objective & Business Goals",
                question="What exact product or deliverable do you want built (e.g., website, mobile app, logo)?",
                why_it_matters="Defines the core scope and technology needed.",
                blocks=["scope", "cost"],
            )
        )

    # 2. Features & Exclusions (check negation, uncertainty, and conflicts)
    feature_patterns = [
        (r"\bonline\s+booking\b", "Online booking"),
        (r"\bonline\s+payments?\b", "Online payments"),
        (r"\bpayments?\b", "Payments"),
        (r"\blogin\b|\baccounts?\b", "User accounts / login"),
        (r"\binstagram\s+posts?\b|\b\d+\s+instagram\s+posts?\b", "Instagram posts"),
        (r"\b(?:a\s+)?logo\b", "Logo design"),
        (r"\blike\s+uber\b", "Reference to Uber-like features"),
    ]
    seen_spans = set()
    for pat, label_title in feature_patterns:
        matches = list(re.finditer(pat, original_text, re.IGNORECASE))
        if not matches:
            continue
        # Check for conflicting instructions (e.g. "Include payments. Remove payments.")
        polarities = []
        for m in matches:
            if _has_nearby_negation(original_text, m.start(), m.end()):
                polarities.append("excluded")
            elif _has_nearby_uncertainty(original_text, m.start(), m.end()):
                polarities.append("uncertain")
            else:
                polarities.append("required")

        first_m = matches[0]
        if (first_m.start(), first_m.end()) in seen_spans:
            continue
        seen_spans.add((first_m.start(), first_m.end()))
        span = _make_span(original_text, first_m.start(), first_m.end())

        if len(set(polarities)) > 1:
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Functional Requirements",
                    label=FindingLabel.UNCLEAR,
                    polarity=FindingPolarity.UNKNOWN,
                    title=f"Conflicting instructions for {label_title}",
                    detail=f"Conflicting mentions found: '{span.quote}'",
                    evidence=span,
                    needs_review=True,
                    reason="Conflicting positive and negative statements detected.",
                )
            )
            questions.append(
                ClientQuestion(
                    id=next_qid(),
                    priority=QuestionPriority.HIGH,
                    category="Functional Requirements",
                    question=f"Should {label_title.lower()} be included or excluded?",
                    why_it_matters="The request contains conflicting instructions.",
                    blocks=["scope", "cost"],
                )
            )
        elif polarities[0] == "excluded":
            # Expand span slightly if negation phrase immediately follows/precedes
            neg_clause = re.search(
                rf"(?:do\s+not|don't|without|no)\s+{pat}|{pat}\s+(?:are|is)?\s*(?:not\s+required|not\s+needed|excluded)",
                original_text,
                re.IGNORECASE,
            )
            if neg_clause:
                span = _make_span(original_text, neg_clause.start(), neg_clause.end())
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Timeline, Budget & Constraints",
                    label=FindingLabel.CONFIRMED,
                    polarity=FindingPolarity.EXCLUDED,
                    title=f"{label_title} excluded",
                    detail=span.quote,
                    evidence=span,
                )
            )
        elif polarities[0] == "uncertain" or "like uber" in span.quote.lower():
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Functional Requirements",
                    label=FindingLabel.UNCLEAR,
                    polarity=FindingPolarity.UNKNOWN,
                    title=f"Unclear scope: {span.quote}",
                    detail=f"'{span.quote}' is vague or conditional",
                    evidence=span,
                    needs_review=True,
                )
            )
            questions.append(
                ClientQuestion(
                    id=next_qid(),
                    priority=QuestionPriority.HIGH,
                    category="Functional Requirements",
                    question=f"Which specific features do you need for '{span.quote}'?",
                    why_it_matters="Vague comparisons can mean a small page or a large product.",
                    blocks=["scope", "cost", "timing"],
                )
            )
        else:
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Functional Requirements",
                    label=FindingLabel.CONFIRMED,
                    polarity=FindingPolarity.REQUIRED,
                    title=label_title,
                    detail=span.quote,
                    evidence=span,
                )
            )

    # 3. Design & References (vague words like "modern", "simple", "fast", or exclusions like "Do not use red")
    color_excl = re.search(
        r"\b(?:do\s+not|don't|never)\s+use\s+[a-z]+\b",
        original_text,
        re.IGNORECASE,
    )
    if color_excl:
        span = _make_span(original_text, color_excl.start(), color_excl.end())
        findings.append(
            Finding(
                id=next_fid(),
                category="Timeline, Budget & Constraints",
                label=FindingLabel.CONFIRMED,
                polarity=FindingPolarity.EXCLUDED,
                title="Design exclusion",
                detail=span.quote,
                evidence=span,
            )
        )

    vague_design = list(
        re.finditer(r"\b(modern|simple|fast|clean|minimal|professional)\b", original_text, re.IGNORECASE)
    )
    if vague_design:
        for vm in vague_design[:2]:
            span = _make_span(original_text, vm.start(), vm.end())
            findings.append(
                Finding(
                    id=next_fid(),
                    category="UI/UX",
                    label=FindingLabel.UNCLEAR,
                    polarity=FindingPolarity.UNKNOWN,
                    title=f"Vague design term: '{span.quote}'",
                    detail=f"'{span.quote}' is subjective without references",
                    evidence=span,
                    needs_review=True,
                )
            )
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.MEDIUM,
                category="UI/UX",
                question="Do you have 2-3 example websites or design references you like?",
                why_it_matters="Clarifies subjective terms like 'modern' or 'simple'.",
                blocks=["acceptance"],
            )
        )
    else:
        findings.append(
            Finding(
                id=next_fid(),
                category="UI/UX",
                label=FindingLabel.MISSING,
                polarity=FindingPolarity.UNKNOWN,
                title="Design style or references not stated",
                detail="To be confirmed",
            )
        )
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.MEDIUM,
                category="UI/UX",
                question="What visual style or reference links should we follow?",
                why_it_matters="Avoids rework on layout, colors, and look-and-feel.",
                blocks=["acceptance"],
            )
        )

    # 4. Budget
    if signals.amounts:
        amt_text, s, e = signals.amounts[0]
        span = _make_span(original_text, s, e)
        if _has_nearby_uncertainty(original_text, s, e):
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Timeline, Budget & Constraints",
                    label=FindingLabel.UNCLEAR,
                    polarity=FindingPolarity.CONSTRAINT,
                    title="Unclear budget",
                    detail=span.quote,
                    evidence=span,
                    needs_review=True,
                )
            )
            questions.append(
                ClientQuestion(
                    id=next_qid(),
                    priority=QuestionPriority.HIGH,
                    category="Timeline, Budget & Constraints",
                    question="What is your exact budget range?",
                    why_it_matters="Pricing and scope options depend on a clear budget.",
                    blocks=["cost", "scope"],
                )
            )
        else:
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Timeline, Budget & Constraints",
                    label=FindingLabel.CONFIRMED,
                    polarity=FindingPolarity.CONSTRAINT,
                    title="Budget stated",
                    detail=span.quote,
                    evidence=span,
                )
            )
    else:
        flex_budget = re.search(r"\bbudget\s+(?:is\s+)?flexible\b", original_text, re.IGNORECASE)
        if flex_budget:
            span = _make_span(original_text, flex_budget.start(), flex_budget.end())
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Timeline, Budget & Constraints",
                    label=FindingLabel.UNCLEAR,
                    polarity=FindingPolarity.UNKNOWN,
                    title="Budget marked 'flexible' with no amount",
                    detail=span.quote,
                    evidence=span,
                    needs_review=True,
                )
            )
        else:
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Timeline, Budget & Constraints",
                    label=FindingLabel.MISSING,
                    polarity=FindingPolarity.UNKNOWN,
                    title="Budget not stated",
                    detail="To be confirmed",
                )
            )
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.HIGH,
                category="Timeline, Budget & Constraints",
                question="What is your budget range for this project?",
                why_it_matters="Without a budget, the builder cannot estimate or scope the work.",
                blocks=["cost", "scope"],
            )
        )

    # 5. Timeline
    if signals.dates:
        dt_text, s, e = signals.dates[0]
        span = _make_span(original_text, s, e)
        vague_time = bool(
            re.search(r"\b(asap|soon|quickly|friday|monday|tuesday|wednesday|thursday|saturday|sunday)\b", dt_text, re.IGNORECASE)
            and not re.search(r"\d", dt_text)
        )
        if vague_time or _has_nearby_uncertainty(original_text, s, e):
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Timeline, Budget & Constraints",
                    label=FindingLabel.UNCLEAR,
                    polarity=FindingPolarity.CONSTRAINT,
                    title=f"Vague timeline: '{span.quote}'",
                    detail=span.quote,
                    evidence=span,
                    needs_review=True,
                )
            )
            questions.append(
                ClientQuestion(
                    id=next_qid(),
                    priority=QuestionPriority.HIGH,
                    category="Timeline, Budget & Constraints",
                    question="What is the exact target delivery date?",
                    why_it_matters=f"'{span.quote}' does not specify a calendar date.",
                    blocks=["timing"],
                )
            )
        else:
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Timeline, Budget & Constraints",
                    label=FindingLabel.CONFIRMED,
                    polarity=FindingPolarity.CONSTRAINT,
                    title="Delivery timeline stated",
                    detail=span.quote,
                    evidence=span,
                )
            )
    else:
        findings.append(
            Finding(
                id=next_fid(),
                category="Timeline, Budget & Constraints",
                label=FindingLabel.MISSING,
                polarity=FindingPolarity.UNKNOWN,
                title="Delivery date not stated",
                detail="To be confirmed",
            )
        )
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.HIGH,
                category="Timeline, Budget & Constraints",
                question="When do you need this delivered?",
                why_it_matters="Required to plan schedule and milestones.",
                blocks=["timing"],
            )
        )

    # 6. Content & Responsibilities
    content_match = re.search(
        r"\b(?:we\s+will\s+provide|client\s+will\s+supply|photos?\s+and\s+text\s+included)\b",
        original_text,
        re.IGNORECASE,
    )
    if content_match:
        span = _make_span(original_text, content_match.start(), content_match.end())
        findings.append(
            Finding(
                id=next_fid(),
                category="Deliverables & Acceptance",
                label=FindingLabel.CONFIRMED,
                polarity=FindingPolarity.REQUIRED,
                title="Content responsibility stated",
                detail=span.quote,
                evidence=span,
            )
        )
    else:
        findings.append(
            Finding(
                id=next_fid(),
                category="Deliverables & Acceptance",
                label=FindingLabel.MISSING,
                polarity=FindingPolarity.UNKNOWN,
                title="Who supplies text, photos, and assets is not stated",
                detail="To be confirmed",
            )
        )
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.HIGH,
                category="Deliverables & Acceptance",
                question="Who will provide the text, images, and brand assets?",
                why_it_matters="Content delays are a top cause of missed deadlines.",
                blocks=["scope", "timing"],
            )
        )

    # 7. Acceptance Criteria
    accept_match = re.search(
        r"\b(?:counts?\s+as\s+done|acceptance\s+criteria|revisions?\s+included|launch\s+ready)\b",
        original_text,
        re.IGNORECASE,
    )
    if accept_match:
        span = _make_span(original_text, accept_match.start(), accept_match.end())
        findings.append(
            Finding(
                id=next_fid(),
                category="Deliverables & Acceptance",
                label=FindingLabel.CONFIRMED,
                polarity=FindingPolarity.REQUIRED,
                title="Acceptance criteria stated",
                detail=span.quote,
                evidence=span,
            )
        )
    else:
        findings.append(
            Finding(
                id=next_fid(),
                category="Deliverables & Acceptance",
                label=FindingLabel.MISSING,
                polarity=FindingPolarity.UNKNOWN,
                title="What counts as done / accepted is not stated",
                detail="To be confirmed",
            )
        )
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.MEDIUM,
                category="Deliverables & Acceptance",
                question="What counts as done and how many revision rounds are expected?",
                why_it_matters="Prevents end-of-project disputes over sign-off.",
                blocks=["acceptance"],
            )
        )

    # Build ScopeRadar 8-category completeness report
    cat_scores: List[CategoryScore] = []
    critical_gaps: List[str] = []

    for cat in SCOPERADAR_CATEGORIES:
        cat_findings = [f for f in findings if f.category == cat]
        conf = sum(1 for f in cat_findings if f.label == FindingLabel.CONFIRMED)
        uncl = sum(1 for f in cat_findings if f.label == FindingLabel.UNCLEAR)
        miss = sum(1 for f in cat_findings if f.label == FindingLabel.MISSING)

        open_gaps = uncl + miss
        if conf > 0 and open_gaps == 0:
            status = CategoryStatus.COMPLETE
            score = 100
        elif conf > 0:
            status = CategoryStatus.PARTIAL
            score = max(25, 100 - 25 * open_gaps)
        elif uncl > 0:
            status = CategoryStatus.PARTIAL
            score = 40
        else:
            status = CategoryStatus.MISSING
            score = 0

        if status != CategoryStatus.COMPLETE and cat in CRITICAL_CATEGORIES:
            critical_gaps.append(cat)

        cat_scores.append(
            CategoryScore(
                category=cat,
                status=status,
                score=score,
                weight=CATEGORY_WEIGHTS.get(cat, 0),
                confirmed_count=conf,
                unclear_count=uncl,
                missing_count=miss,
            )
        )

    total_weight = sum(CATEGORY_WEIGHTS.values()) or 1
    overall = round(sum(c.score * c.weight for c in cat_scores) / total_weight)
    scope_radar = ScopeRadarReport(
        overall_score=overall,
        categories=cat_scores,
        critical_gaps=critical_gaps,
    )
    return findings, questions, scope_radar


def run_analysis(
    original_text: str, signals: NlpSignals
) -> Tuple[List[Finding], List[ClientQuestion], ScopeRadarReport]:
    """Run plugged-in Darshan Bhoge engine if registered, else baseline rule engine.

    Project-type context is deterministic and additive: it is derived from exact
    wording in the untouched request, never changes scores, and is attached here
    so both the primary and baseline engines share the same behaviour.
    """
    if _external_engine is not None:
        findings, questions, radar = _external_engine(original_text, signals)
    else:
        findings, questions, radar = _baseline_analyze(original_text, signals)

    context = detect_project_type(original_text)
    if not getattr(radar, "project_type", None) or radar.project_type == "unknown":
        radar.project_type = context.key
        radar.project_type_label = context.label
        radar.project_type_reason = context.reason
    apply_project_context(questions, context)
    return findings, questions, radar
