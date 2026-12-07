"""BriefReady Analysis Engine — EvidenceLock & ScopeRadar (Darshan Bhoge).

Implements:
1. Rule-based + light-NLP extraction across 8 ScopeRadar decision categories
2. EvidenceLock: exact substring verification + clause-scoped negation, uncertainty,
   condition, and conflict detection (never confirms unstated assumptions)
3. ScopeRadar: 8-category completeness scoring, critical gaps, and High/Medium question ranking
"""

import re
from typing import Dict, List, Optional, Tuple

from app.nlp_helper import NlpSignals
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

SCOPERADAR_CATEGORIES = [
    "Project Type & Objective",
    "Features & Scope",
    "Design & References",
    "Budget",
    "Timeline",
    "Content & Responsibilities",
    "Exclusions & Constraints",
    "Acceptance Criteria",
]

NEGATION_RE = re.compile(
    r"\b(not required|no need|do not|don't|dont|without|exclude|excluding|never|not needed|remove|skip|no\s+(?:need|payments?|login|accounts?))\b",
    re.IGNORECASE,
)
UNCERTAINTY_RE = re.compile(
    r"\b(maybe|perhaps|possibly|might|could|probably|flexible|tbd|not sure|if possible|depending on|tentative)\b",
    re.IGNORECASE,
)


def _clause_window(text: str, start: int, end: int, left: int = 40, right: int = 40) -> str:
    raw_left = text[max(0, start - left) : start]
    raw_right = text[end : min(len(text), end + right)]
    for sep in (".", "!", "?", ";", "\n"):
        if sep in raw_left:
            raw_left = raw_left.rsplit(sep, 1)[-1]
        if sep in raw_right:
            raw_right = raw_right.split(sep, 1)[0]
    return (raw_left + text[start:end] + raw_right).lower()


def _evidence_lock_span(original_text: str, start: int, end: int) -> EvidenceSpan:
    """EvidenceLock invariant: quote is strictly original_text[start:end]."""
    quote = original_text[start:end]
    return EvidenceSpan(quote=quote, start=start, end=end)


def analyze_request(
    original_text: str, signals: NlpSignals
) -> Tuple[List[Finding], List[ClientQuestion], ScopeRadarReport]:
    """Run full EvidenceLock + ScopeRadar analysis on untouched original_text."""
    findings: List[Finding] = []
    questions: List[ClientQuestion] = []
    fid_counter = 1
    qid_counter = 1

    def next_fid() -> str:
        nonlocal fid_counter
        val = f"f_{fid_counter}"
        fid_counter += 1
        return val

    def next_qid() -> str:
        nonlocal qid_counter
        val = f"q_{qid_counter}"
        qid_counter += 1
        return val

    used_spans: List[Tuple[int, int]] = []

    def overlaps_existing(s: int, e: int) -> bool:
        return any(not (e <= us or s >= ue) for us, ue in used_spans)

    # ------------------------------------------------------------------
    # 1. Project Type & Objective
    # ------------------------------------------------------------------
    proj_re = re.compile(
        r"\b(?:build|make|create|need|design|develop|want)\s+(?:a|an)?\s*[^.!?\n]{2,70}?\b(?:restaurant\s+website|online\s+store|e-commerce\s+(?:site|website|store)|website|web\s+app|mobile\s+app|app|application|logo|instagram\s+posts?|social\s+media\s+posts?|landing\s+page|portfolio|platform|dashboard)\b",
        re.IGNORECASE,
    )
    proj_match = proj_re.search(original_text)
    if proj_match:
        span = _evidence_lock_span(original_text, proj_match.start(), proj_match.end())
        used_spans.append((span.start, span.end))
        findings.append(
            Finding(
                id=next_fid(),
                category="Project Type & Objective",
                label=FindingLabel.CONFIRMED,
                polarity=FindingPolarity.REQUIRED,
                title="Project deliverable identified",
                detail=span.quote,
                evidence=span,
                source=FindingSource.RULES,
            )
        )
    else:
        findings.append(
            Finding(
                id=next_fid(),
                category="Project Type & Objective",
                label=FindingLabel.MISSING,
                polarity=FindingPolarity.UNKNOWN,
                title="Project type or core deliverable not stated",
                detail="To be confirmed",
            )
        )
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.HIGH,
                category="Project Type & Objective",
                question="What exact product or deliverable do you want built (e.g., website, mobile app, logo)?",
                why_it_matters="Defines the core scope, architecture, and estimate.",
                blocks=["scope", "cost"],
            )
        )

    # ------------------------------------------------------------------
    # 2. Features, Platforms & Exclusions (EvidenceLock: negation, uncertainty, conflicts)
    # ------------------------------------------------------------------
    feature_specs = [
        (r"\bonline\s+booking\b|\btable\s+booking\b|\bappointment\s+booking\b", "Online booking"),
        (r"\bonline\s+payments?\b", "Online payments"),
        (r"\bpayments?\b", "Payments"),
        (r"\blogin\b|\buser\s+accounts?\b|\bsign\s*up\b", "User accounts / login"),
        (r"\bshopping\s+cart\b|\bcheckout\b", "Cart & checkout"),
        (r"\badmin\s+panel\b|\badmin\s+dashboard\b", "Admin panel"),
        (r"\b\d+\s+instagram\s+posts?\b|\binstagram\s+posts?\b", "Instagram posts"),
        (r"\b(?:a\s+)?logo\b", "Logo design"),
        (r"\b\d+\s+pages?\b", "Page count"),
        (r"\b(?:android|ios|web)\b", "Target platform"),
        (r"\blike\s+(?:uber|airbnb|amazon|swiggy|zomato|netflix)\b", "Vague product comparison"),
    ]

    for pat, feat_title in feature_specs:
        matches = list(re.finditer(pat, original_text, re.IGNORECASE))
        if not matches:
            continue

        # Evaluate polarity of every occurrence for conflict detection
        states: List[Tuple[re.Match, str]] = []
        for m in matches:
            # Skip if already captured inside a larger span of the exact same feature (e.g., 'online payments' vs 'payments')
            if overlaps_existing(m.start(), m.end()) and feat_title == "Payments":
                continue
            clause = _clause_window(original_text, m.start(), m.end())
            if NEGATION_RE.search(clause):
                states.append((m, "excluded"))
            elif UNCERTAINTY_RE.search(clause) or feat_title == "Vague product comparison":
                states.append((m, "unclear"))
            else:
                states.append((m, "required"))

        if not states:
            continue

        unique_states = {st for _, st in states}
        first_m, first_state = states[0]
        span = _evidence_lock_span(original_text, first_m.start(), first_m.end())

        if len(unique_states) > 1:
            # Conflict detected -> Unclear
            used_spans.append((span.start, span.end))
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Features & Scope",
                    label=FindingLabel.UNCLEAR,
                    polarity=FindingPolarity.UNKNOWN,
                    title=f"Conflicting statements for {feat_title}",
                    detail=f"Conflicting instructions around '{span.quote}'",
                    evidence=span,
                    needs_review=True,
                    reason="Both inclusion and exclusion/uncertainty detected in the request.",
                )
            )
            questions.append(
                ClientQuestion(
                    id=next_qid(),
                    priority=QuestionPriority.HIGH,
                    category="Features & Scope",
                    question=f"Should {feat_title.lower()} be included or excluded?",
                    why_it_matters="The request contains conflicting instructions on this feature.",
                    blocks=["scope", "cost"],
                )
            )
        elif first_state == "excluded":
            neg_clause = re.search(
                rf"(?:do\s+not|don't|without|no)\s+{pat}|{pat}\s+(?:are|is)?\s*(?:not\s+required|not\s+needed|excluded)",
                original_text,
                re.IGNORECASE,
            )
            if neg_clause:
                span = _evidence_lock_span(original_text, neg_clause.start(), neg_clause.end())
            used_spans.append((span.start, span.end))
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Exclusions & Constraints",
                    label=FindingLabel.CONFIRMED,
                    polarity=FindingPolarity.EXCLUDED,
                    title=f"{feat_title} excluded",
                    detail=span.quote,
                    evidence=span,
                )
            )
        elif first_state == "unclear":
            used_spans.append((span.start, span.end))
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Features & Scope",
                    label=FindingLabel.UNCLEAR,
                    polarity=FindingPolarity.UNKNOWN,
                    title=f"Unclear scope: '{span.quote}'",
                    detail=f"'{span.quote}' is vague or conditional",
                    evidence=span,
                    needs_review=True,
                )
            )
            q_text = (
                f"Which specific features do you actually need from '{span.quote}'?"
                if feat_title == "Vague product comparison"
                else f"Please confirm whether {feat_title.lower()} is definitely required."
            )
            questions.append(
                ClientQuestion(
                    id=next_qid(),
                    priority=QuestionPriority.HIGH,
                    category="Features & Scope",
                    question=q_text,
                    why_it_matters="Vague or conditional scope can multiply effort and cost.",
                    blocks=["scope", "cost", "timing"],
                )
            )
        else:
            used_spans.append((span.start, span.end))
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Features & Scope",
                    label=FindingLabel.CONFIRMED,
                    polarity=FindingPolarity.REQUIRED,
                    title=feat_title,
                    detail=span.quote,
                    evidence=span,
                )
            )

    # Flag missing platform if request is for an app and no platform was mentioned
    if re.search(r"\bapp\b|\bapplication\b", original_text, re.IGNORECASE) and not re.search(
        r"\b(?:android|ios|web|cross[- ]platform|flutter|react\s+native)\b",
        original_text,
        re.IGNORECASE,
    ):
        findings.append(
            Finding(
                id=next_fid(),
                category="Features & Scope",
                label=FindingLabel.MISSING,
                polarity=FindingPolarity.UNKNOWN,
                title="Target platform (Android, iOS, or Web) not stated",
                detail="To be confirmed",
            )
        )
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.HIGH,
                category="Features & Scope",
                question="Which platform(s) do you need: Android, iOS, Web, or all of them?",
                why_it_matters="Platform choice directly determines tech stack, timeline, and cost.",
                blocks=["scope", "cost", "timing"],
            )
        )

    # Flag missing page/feature breakdown for websites when no pages are specified
    if re.search(r"\bwebsite\b|\bsite\b", original_text, re.IGNORECASE) and not re.search(
        r"\b\d+\s+pages?\b|\bhome\b|\babout\b|\bcontact\b|\bmenu\b",
        original_text,
        re.IGNORECASE,
    ):
        findings.append(
            Finding(
                id=next_fid(),
                category="Features & Scope",
                label=FindingLabel.MISSING,
                polarity=FindingPolarity.UNKNOWN,
                title="Required pages and site structure not stated",
                detail="To be confirmed",
            )
        )
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.HIGH,
                category="Features & Scope",
                question="Which specific pages do you need (e.g., Home, Menu/Services, About, Contact)?",
                why_it_matters="Page count and structure are required before estimating.",
                blocks=["scope", "cost"],
            )
        )

    # ------------------------------------------------------------------
    # 3. Design & References + Design Exclusions
    # ------------------------------------------------------------------
    design_excl = re.search(
        r"\b(?:do\s+not|don't|never|no)\s+(?:use\s+)?(?:red|blue|green|yellow|black|white|dark\s+mode|animations?)\b",
        original_text,
        re.IGNORECASE,
    )
    if design_excl:
        span = _evidence_lock_span(original_text, design_excl.start(), design_excl.end())
        findings.append(
            Finding(
                id=next_fid(),
                category="Exclusions & Constraints",
                label=FindingLabel.CONFIRMED,
                polarity=FindingPolarity.EXCLUDED,
                title="Design exclusion",
                detail=span.quote,
                evidence=span,
            )
        )

    vague_design_matches = list(
        re.finditer(
            r"\b(modern|simple|fast|clean|minimal|minimalist|sleek|professional|attractive)\b",
            original_text,
            re.IGNORECASE,
        )
    )
    if vague_design_matches:
        for vm in vague_design_matches[:3]:
            span = _evidence_lock_span(original_text, vm.start(), vm.end())
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Design & References",
                    label=FindingLabel.UNCLEAR,
                    polarity=FindingPolarity.UNKNOWN,
                    title=f"Subjective term: '{span.quote}'",
                    detail=f"'{span.quote}' needs concrete examples or metrics",
                    evidence=span,
                    needs_review=True,
                )
            )
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.MEDIUM,
                category="Design & References",
                question="Can you share 2-3 reference links or examples showing the style you want?",
                why_it_matters="Turns subjective words like 'modern' or 'simple' into clear visual targets.",
                blocks=["acceptance"],
            )
        )
    else:
        findings.append(
            Finding(
                id=next_fid(),
                category="Design & References",
                label=FindingLabel.MISSING,
                polarity=FindingPolarity.UNKNOWN,
                title="Visual style or design references not stated",
                detail="To be confirmed",
            )
        )
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.MEDIUM,
                category="Design & References",
                question="Do you have brand colors, a style guide, or reference examples to follow?",
                why_it_matters="Prevents design rework and mismatched expectations.",
                blocks=["acceptance"],
            )
        )

    # ------------------------------------------------------------------
    # 4. Budget
    # ------------------------------------------------------------------
    if signals.amounts:
        amt_text, s, e = signals.amounts[0]
        span = _evidence_lock_span(original_text, s, e)
        clause = _clause_window(original_text, s, e)
        if UNCERTAINTY_RE.search(clause):
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Budget",
                    label=FindingLabel.UNCLEAR,
                    polarity=FindingPolarity.CONSTRAINT,
                    title="Tentative budget stated",
                    detail=span.quote,
                    evidence=span,
                    needs_review=True,
                )
            )
            questions.append(
                ClientQuestion(
                    id=next_qid(),
                    priority=QuestionPriority.HIGH,
                    category="Budget",
                    question="Can you confirm your firm budget range?",
                    why_it_matters="Scope and options depend on a confirmed budget.",
                    blocks=["cost", "scope"],
                )
            )
        else:
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Budget",
                    label=FindingLabel.CONFIRMED,
                    polarity=FindingPolarity.CONSTRAINT,
                    title="Budget constraint",
                    detail=span.quote,
                    evidence=span,
                )
            )
    else:
        flex_budget = re.search(
            r"\bbudget\s+(?:is\s+)?(?:flexible|open|tbd|negotiable)\b",
            original_text,
            re.IGNORECASE,
        )
        if flex_budget:
            span = _evidence_lock_span(original_text, flex_budget.start(), flex_budget.end())
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Budget",
                    label=FindingLabel.UNCLEAR,
                    polarity=FindingPolarity.UNKNOWN,
                    title="Unclear budget (no amount given)",
                    detail=span.quote,
                    evidence=span,
                    needs_review=True,
                )
            )
        else:
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Budget",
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
                category="Budget",
                question="What is your budget range for this project?",
                why_it_matters="A builder cannot price or propose scope trade-offs without a budget.",
                blocks=["cost", "scope"],
            )
        )

    # ------------------------------------------------------------------
    # 5. Timeline
    # ------------------------------------------------------------------
    if signals.dates:
        dt_text, s, e = signals.dates[0]
        span = _evidence_lock_span(original_text, s, e)
        vague_time = bool(
            re.search(
                r"\b(asap|soon|quickly|urgent|immediately|friday|monday|tuesday|wednesday|thursday|saturday|sunday)\b",
                dt_text,
                re.IGNORECASE,
            )
            and not re.search(r"\d", dt_text)
        )
        if vague_time or UNCERTAINTY_RE.search(_clause_window(original_text, s, e)):
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Timeline",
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
                    category="Timeline",
                    question="What is the exact calendar due date?",
                    why_it_matters=f"'{span.quote}' is ambiguous and can cause missed expectations.",
                    blocks=["timing"],
                )
            )
        else:
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Timeline",
                    label=FindingLabel.CONFIRMED,
                    polarity=FindingPolarity.CONSTRAINT,
                    title="Target timeline",
                    detail=span.quote,
                    evidence=span,
                )
            )
    else:
        findings.append(
            Finding(
                id=next_fid(),
                category="Timeline",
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
                category="Timeline",
                question="What is your target delivery or launch date?",
                why_it_matters="Needed to plan milestones and availability.",
                blocks=["timing"],
            )
        )

    # ------------------------------------------------------------------
    # 6. Content & Responsibilities
    # ------------------------------------------------------------------
    content_match = re.search(
        r"\b(?:we\s+will\s+(?:provide|supply)|client\s+(?:will\s+)?(?:provide|supply)|photos?\s+and\s+text\s+(?:are\s+)?included|i\s+will\s+send\s+(?:photos|text|content))\b",
        original_text,
        re.IGNORECASE,
    )
    if content_match:
        span = _evidence_lock_span(original_text, content_match.start(), content_match.end())
        findings.append(
            Finding(
                id=next_fid(),
                category="Content & Responsibilities",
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
                category="Content & Responsibilities",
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
                category="Content & Responsibilities",
                question="Who will supply the copy, photos, menu/product data, and brand assets?",
                why_it_matters="Unclear content ownership is a leading cause of project delays.",
                blocks=["scope", "timing"],
            )
        )

    # ------------------------------------------------------------------
    # 7. Acceptance Criteria
    # ------------------------------------------------------------------
    accept_match = re.search(
        r"\b(?:\d+\s+revisions?\b|counts?\s+as\s+done|acceptance\s+criteria|sign[- ]off)\b",
        original_text,
        re.IGNORECASE,
    )
    if accept_match:
        span = _evidence_lock_span(original_text, accept_match.start(), accept_match.end())
        findings.append(
            Finding(
                id=next_fid(),
                category="Acceptance Criteria",
                label=FindingLabel.CONFIRMED,
                polarity=FindingPolarity.REQUIRED,
                title="Acceptance / revision terms stated",
                detail=span.quote,
                evidence=span,
            )
        )
    else:
        findings.append(
            Finding(
                id=next_fid(),
                category="Acceptance Criteria",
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
                category="Acceptance Criteria",
                question="What counts as done (hosting, file formats, number of revisions) before final sign-off?",
                why_it_matters="Prevents scope creep and disputes at handover.",
                blocks=["acceptance"],
            )
        )

    # ------------------------------------------------------------------
    # 8. ScopeRadar 8-Category Completeness Report
    # ------------------------------------------------------------------
    cat_scores: List[CategoryScore] = []
    critical_gaps: List[str] = []

    for cat in SCOPERADAR_CATEGORIES:
        cat_f = [f for f in findings if f.category == cat]
        conf = sum(1 for f in cat_f if f.label == FindingLabel.CONFIRMED)
        uncl = sum(1 for f in cat_f if f.label == FindingLabel.UNCLEAR)
        miss = sum(1 for f in cat_f if f.label == FindingLabel.MISSING)

        if conf > 0 and uncl == 0 and miss == 0:
            status = CategoryStatus.COMPLETE
            score = 100
        elif conf > 0 or uncl > 0:
            status = CategoryStatus.PARTIAL
            score = 60 if conf > 0 and miss == 0 else (40 if conf > 0 else 25)
        else:
            status = CategoryStatus.MISSING
            score = 0

        if status != CategoryStatus.COMPLETE and cat in (
            "Project Type & Objective",
            "Features & Scope",
            "Budget",
            "Timeline",
            "Content & Responsibilities",
        ):
            critical_gaps.append(cat)

        cat_scores.append(
            CategoryScore(
                category=cat,
                status=status,
                score=score,
                confirmed_count=conf,
                unclear_count=uncl,
                missing_count=miss,
            )
        )

    overall = round(sum(c.score for c in cat_scores) / len(cat_scores))
    scope_radar = ScopeRadarReport(
        overall_score=overall,
        categories=cat_scores,
        critical_gaps=critical_gaps,
    )
    return findings, questions, scope_radar
