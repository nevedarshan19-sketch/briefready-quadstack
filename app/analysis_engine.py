"""BriefReady Analysis Engine — EvidenceLock & ScopeRadar (Darshan Bhoge).

Implements:
1. Rule-based + light-NLP extraction across 8 ScopeRadar decision categories
2. EvidenceLock: exact substring verification + clause-scoped negation, uncertainty,
   condition, and conflict detection (never confirms unstated assumptions)
3. ScopeRadar: 8-category completeness scoring, critical gaps, and High/Medium question ranking
"""

import re
from typing import Dict, List, Optional, Tuple

from app.categories import (
    CATEGORY_WEIGHTS,
    CRITICAL_CATEGORIES,
    SCOPERADAR_CATEGORIES,
)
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

NEGATION_RE = re.compile(
    r"\b(not required|no need|do not|don't|dont|without|exclude|excluding|never|not needed|remove|skip|drop|shouldn'?t|must\s+not|no longer|nahi|nahin)\b",
    re.IGNORECASE,
)
UNCERTAINTY_RE = re.compile(
    r"\b(maybe|perhaps|possibly|might|could|probably|flexible|tbd|not sure|if possible|depending on|tentative)\b",
    re.IGNORECASE,
)


def _clause_bounds(text: str, start: int, end: int, left: int = 50, right: int = 50) -> Tuple[int, int]:
    """Return (c_start, c_end) clipped at sentence boundaries around [start:end]."""
    c_start = max(0, start - left)
    c_end = min(len(text), end + right)
    left_slice = text[c_start:start]
    right_slice = text[end:c_end]
    for sep in (".", "!", "?", ";", "\n"):
        idx_l = left_slice.rfind(sep)
        if idx_l != -1:
            c_start = max(c_start, start - (len(left_slice) - idx_l - 1))
        idx_r = right_slice.find(sep)
        if idx_r != -1:
            c_end = min(c_end, end + idx_r)
    return c_start, c_end


def _clause_window(text: str, start: int, end: int, left: int = 40, right: int = 40) -> str:
    c_start, c_end = _clause_bounds(text, start, end, left, right)
    return text[c_start:c_end].lower()


def _expand_conflict_span(original_text: str, m: re.Match) -> EvidenceSpan:
    """Expand a conflicting match to include its immediate directive verb in the same clause."""
    c_start, _ = _clause_bounds(original_text, m.start(), m.end(), left=35, right=20)
    prefix = original_text[c_start : m.start()]
    verb_match = re.search(
        r"\b(?:include|add|enable|with|support|require|need|want|remove|exclude|skip|without|no|don't|do\s+not|not)\b(?:\s+[a-z']+){0,2}\s+$",
        prefix,
        re.IGNORECASE,
    )
    span_start = c_start + verb_match.start() if verb_match else m.start()
    return _evidence_lock_span(original_text, span_start, m.end())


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
    # 1. Objective & Business Goals
    # ------------------------------------------------------------------
    proj_re = re.compile(
        r"\b(?:build|make|create|need|design|develop|want)\s+(?:a|an)?\s*[^.!?\n]{2,70}?\b(?:restaurant\s+website|online\s+store|e-commerce\s+(?:site|website|store)|website|web\s+app|mobile\s+app|app|application|logo|instagram\s+posts?|social\s+media\s+posts?|landing\s+page|portfolio|platform|dashboard)\b",
        re.IGNORECASE,
    )
    proj_match = proj_re.search(original_text)
    if proj_match is None:
        # Light Hinglish support: "website chahiye", "app banao", "logo banana hai".
        proj_match = re.search(
            r"\b(?:website|web\s+site|app|application|logo|platform|dashboard)\b"
            r"[^.!?\n]{0,30}?\b(?:chahiye|chahiye|banao|banana|banwana)\b",
            original_text,
            re.IGNORECASE,
        )
    if proj_match:
        span = _evidence_lock_span(original_text, proj_match.start(), proj_match.end())
        used_spans.append((span.start, span.end))
        findings.append(
            Finding(
                id=next_fid(),
                category="Objective & Business Goals",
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
                category="Objective & Business Goals",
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
                category="Objective & Business Goals",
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
            # Conflict detected -> Unclear, preserving exact spans for contrasting statements
            spans_by_state: Dict[str, EvidenceSpan] = {}
            for m, st in states:
                if st not in spans_by_state:
                    spans_by_state[st] = _expand_conflict_span(original_text, m)
            ordered_spans = list(spans_by_state.values())
            primary_span = ordered_spans[0]
            extra_spans = ordered_spans[1:]
            for sp in ordered_spans:
                used_spans.append((sp.start, sp.end))
            quoted_list = " vs. ".join(f'"{sp.quote}"' for sp in ordered_spans)
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Functional Requirements",
                    label=FindingLabel.UNCLEAR,
                    polarity=FindingPolarity.UNKNOWN,
                    title=f"Conflicting statements for {feat_title}",
                    detail=f"Conflicting instructions detected: {quoted_list}",
                    evidence=primary_span,
                    additional_evidence=extra_spans,
                    needs_review=True,
                    reason="Both inclusion and exclusion/uncertainty detected in the request.",
                )
            )
            questions.append(
                ClientQuestion(
                    id=next_qid(),
                    priority=QuestionPriority.HIGH,
                    category="Functional Requirements",
                    question=f"Should {feat_title.lower()} be included or excluded?",
                    why_it_matters=f"The request contains conflicting statements ({quoted_list}).",
                    blocks=["scope", "cost"],
                )
            )
        elif first_state == "excluded":
            c_start, c_end = _clause_bounds(original_text, first_m.start(), first_m.end(), left=40, right=40)
            local_clause = original_text[c_start:c_end]
            neg_clause = re.search(
                rf"(?:do\s+not|don't|dont|without|no|never|exclude|excluding|remove|skip)\s+(?:need\s+|include\s+)?{pat}|{pat}\s+(?:are|is)?\s*(?:not\s+required|not\s+needed|excluded|removed)",
                local_clause,
                re.IGNORECASE,
            )
            if neg_clause:
                span = _evidence_lock_span(
                    original_text,
                    c_start + neg_clause.start(),
                    c_start + neg_clause.end(),
                )
            used_spans.append((span.start, span.end))
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Timeline, Budget & Constraints",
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
                    category="Functional Requirements",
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
                    category="Functional Requirements",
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
                    category="Functional Requirements",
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
                category="Functional Requirements",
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
                category="Functional Requirements",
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
                category="Functional Requirements",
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
                category="Functional Requirements",
                question="Which specific pages do you need (e.g., Home, Menu/Services, About, Contact)?",
                why_it_matters="Page count and structure are required before estimating.",
                blocks=["scope", "cost"],
            )
        )

    # Flag missing authentication/user roles only for interactive/transactional software
    if re.search(
        r"\b(?:app|application|platform|dashboard|portal|online\s+store|e-commerce|booking)\b",
        original_text,
        re.IGNORECASE,
    ) and not re.search(
        r"\b(?:login|accounts?|sign\s*up|auth(?:entication)?|roles?|admin|guest\s+checkout)\b",
        original_text,
        re.IGNORECASE,
    ):
        findings.append(
            Finding(
                id=next_fid(),
                category="Functional Requirements",
                label=FindingLabel.MISSING,
                polarity=FindingPolarity.UNKNOWN,
                title="User accounts, login, and permission roles not stated",
                detail="To be confirmed",
            )
        )
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.MEDIUM,
                category="Functional Requirements",
                question="Will users need login/accounts or distinct roles (e.g., customer vs. admin)?",
                why_it_matters="Authentication and user roles affect architecture, security, and effort.",
                blocks=["scope", "cost"],
            )
        )

    # ------------------------------------------------------------------
    # 2b. Generalized contradiction detection (beyond the fixed feature list)
    # ------------------------------------------------------------------
    # Compares requirement keywords that appear in a positive clause against the
    # same keyword in a negative clause anywhere in a long request. This catches
    # contradictions that are not in the fixed feature vocabulary while leaving
    # already-detected feature conflicts untouched.
    CONTRADICTION_STOPWORDS = {
        "online", "required", "needed", "needs", "include", "includes",
        "including", "remove", "removed", "build", "built", "make", "makes",
        "create", "creates", "design", "designs", "develop", "website",
        "websites", "project", "projects", "client", "clients", "please",
        "should", "would", "could", "their", "there", "these", "those",
        "which", "while", "about", "after", "before", "using", "with",
        "from", "that", "this", "have", "will", "want", "also", "some",
        "more", "less", "very", "into", "over", "under", "page", "pages",
        "application", "mobile", "content", "deliver", "delivery", "budget",
        "simple", "modern", "clean", "fast", "quickly", "soon", "today",
    }
    NEG_CLAUSE_RE = re.compile(
        r"\b(?:not|no|never|without|exclude|excluding|remove|skip|drop|"
        r"shouldn'?t|must\s+not|do\s+not|don'?t|nahi|nahin|mat)\b",
        re.IGNORECASE,
    )
    positive_hits: Dict[str, Tuple[int, int, str]] = {}
    negative_hits: Dict[str, Tuple[int, int, str]] = {}
    for cm in re.finditer(r"[^.!?;\n]+", original_text):
        clause = cm.group(0)
        clause_base = cm.start()
        neg_match = NEG_CLAUSE_RE.search(clause)
        tokens: List[Tuple[str, int, int]] = []
        for tm in re.finditer(r"[A-Za-z][A-Za-z'-]{3,}", clause):
            token = tm.group(0).lower().strip("'-")
            if len(token) < 5 or token in CONTRADICTION_STOPWORDS:
                continue
            key = token[:-1] if token.endswith("s") and len(token) > 5 else token
            if len(key) < 5 or key in CONTRADICTION_STOPWORDS:
                continue
            tokens.append((key, clause_base + tm.start(), clause_base + tm.end()))

        if neg_match:
            # Bind the negation to the object that follows the cue. If the cue
            # ends the clause ("payments are not required"), fall back to the
            # last content word before it.
            cut = clause_base + neg_match.end()
            after = [t for t in tokens if t[1] >= cut]
            chosen = after[:2] if after else tokens[-1:]
            for key, start, end in chosen:
                negative_hits.setdefault(key, (start, end, clause.strip()))
        else:
            for key, start, end in tokens:
                positive_hits.setdefault(key, (start, end, clause.strip()))

    generalized_conflicts = 0
    for key, (ps, pe, p_clause) in positive_hits.items():
        if generalized_conflicts >= 3:
            break
        if key not in negative_hits:
            continue
        ns, ne, n_clause = negative_hits[key]
        if p_clause == n_clause:
            continue
        if overlaps_existing(ps, pe) or overlaps_existing(ns, ne):
            continue
        cs, ce = _clause_bounds(original_text, ps, pe, left=50, right=50)
        while cs < ps and original_text[cs].isspace():
            cs += 1
        while ce > pe and original_text[ce - 1].isspace():
            ce -= 1
        pos_span = _evidence_lock_span(original_text, cs, ce)
        ns2, ne2 = _clause_bounds(original_text, ns, ne, left=50, right=50)
        while ns2 < ns and original_text[ns2].isspace():
            ns2 += 1
        while ne2 > ne and original_text[ne2 - 1].isspace():
            ne2 -= 1
        neg_span = _evidence_lock_span(original_text, ns2, ne2)
        if pos_span.quote == neg_span.quote:
            continue
        used_spans.append((pos_span.start, pos_span.end))
        used_spans.append((neg_span.start, neg_span.end))
        findings.append(
            Finding(
                id=next_fid(),
                category="Functional Requirements",
                label=FindingLabel.UNCLEAR,
                polarity=FindingPolarity.UNKNOWN,
                title=f"Possible contradiction about '{key}'",
                detail=f'Conflicting statements detected: "{pos_span.quote}" vs. "{neg_span.quote}"',
                evidence=pos_span,
                additional_evidence=[neg_span],
                needs_review=True,
                reason="The same requirement keyword appears in both a positive and a negative statement.",
            )
        )
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.HIGH,
                category="Functional Requirements",
                question=f"Please confirm the final decision about '{key}': include it or exclude it?",
                why_it_matters=f'The request says both "{pos_span.quote}" and "{neg_span.quote}".',
                blocks=["scope", "cost"],
            )
        )
        generalized_conflicts += 1

    # ------------------------------------------------------------------
    # 3. UI/UX + Design Exclusions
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
                category="Timeline, Budget & Constraints",
                label=FindingLabel.CONFIRMED,
                polarity=FindingPolarity.EXCLUDED,
                title="Design exclusion",
                detail=span.quote,
                evidence=span,
            )
        )

    vague_design_matches = list(
        re.finditer(
            r"\b(modern|simple|fast|clean|minimal|minimalist|sleek|professional|attractive|user[- ]friendly|intuitive|scalable|best[- ]in[- ]class|world[- ]class)\b",
            original_text,
            re.IGNORECASE,
        )
    )
    if vague_design_matches:
        seen_vague = set()
        added_vague = 0
        for vm in vague_design_matches:
            span = _evidence_lock_span(original_text, vm.start(), vm.end())
            if span.quote.lower() in seen_vague:
                continue
            seen_vague.add(span.quote.lower())
            findings.append(
                Finding(
                    id=next_fid(),
                    category="UI/UX",
                    label=FindingLabel.UNCLEAR,
                    polarity=FindingPolarity.UNKNOWN,
                    title=f"Subjective term: '{span.quote}'",
                    detail=f"'{span.quote}' cannot be verified objectively without concrete examples, references, or target metrics.",
                    evidence=span,
                    needs_review=True,
                    reason="Subjective wording requires client examples or measurable criteria.",
                )
            )
            added_vague += 1
            if added_vague >= 4:
                break
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.MEDIUM,
                category="UI/UX",
                question="Can you share 2-3 reference links or examples showing the style you want?",
                why_it_matters="Turns subjective words like 'modern' or 'simple' into clear visual targets.",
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
                title="Visual style or design references not stated",
                detail="To be confirmed",
            )
        )
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.MEDIUM,
                category="UI/UX",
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
                    category="Timeline, Budget & Constraints",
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
                    category="Timeline, Budget & Constraints",
                    question="Can you confirm your firm budget range?",
                    why_it_matters="Scope and options depend on a confirmed budget.",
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
                    title="Budget constraint",
                    detail=span.quote,
                    evidence=span,
                )
            )
    else:
        flex_budget = re.search(
            r"\bbudget\s+(?:is\s+)?(?:flexible|open|tbd|negotiable)\b|\b(?:affordable|budget[- ]friendly|cheap|cost[- ]effective|low[- ]cost)\b",
            original_text,
            re.IGNORECASE,
        )
        if flex_budget:
            span = _evidence_lock_span(original_text, flex_budget.start(), flex_budget.end())
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Timeline, Budget & Constraints",
                    label=FindingLabel.UNCLEAR,
                    polarity=FindingPolarity.UNKNOWN,
                    title=f"Unclear budget wording: '{span.quote}'",
                    detail=f"'{span.quote}' does not specify a concrete currency amount or range.",
                    evidence=span,
                    needs_review=True,
                    reason="Subjective budget wording requires a numeric range to scope deliverables.",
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
                    question="What is the exact calendar due date?",
                    why_it_matters=f"'{span.quote}' is ambiguous and can cause missed expectations.",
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
                    title="Target timeline",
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
                category="Deliverables & Acceptance",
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
                priority=QuestionPriority.LOW,
                category="Deliverables & Acceptance",
                question="What counts as done (hosting, file formats, number of revisions) before final sign-off?",
                why_it_matters="Prevents scope creep and disputes at handover.",
                blocks=["acceptance"],
            )
        )

    # ------------------------------------------------------------------
    # 7b. Target Users
    # ------------------------------------------------------------------
    audience_patterns = (
        r"\bfor\s+(?:my|our)\s+[A-Za-z][\w-]*",
        r"\btarget(?:ed)?\s+(?:at|audience|users|customers)\b",
        r"\bfor\s+(?:customers|clients|students|patients|users|tourists|professionals|kids|children|adults|women|men|seniors)\b",
        r"\b(?:b2b|b2c|enterprise|small\s+business)\b",
        r"\b(?:end\s+users?|target\s+audience)\b",
    )
    audience_match = None
    for pat in audience_patterns:
        audience_match = re.search(pat, original_text, re.IGNORECASE)
        if audience_match:
            break
    if audience_match and audience_match.group(0).lower() in (
        "for my project", "for our project", "for my website", "for our website",
        "for my site", "for our site",
    ):
        audience_match = None
    if audience_match:
        span = _evidence_lock_span(original_text, audience_match.start(), audience_match.end())
        findings.append(
            Finding(
                id=next_fid(),
                category="Target Users",
                label=FindingLabel.CONFIRMED,
                polarity=FindingPolarity.REQUIRED,
                title="Target audience stated",
                detail=span.quote,
                evidence=span,
            )
        )
    else:
        findings.append(
            Finding(
                id=next_fid(),
                category="Target Users",
                label=FindingLabel.MISSING,
                polarity=FindingPolarity.UNKNOWN,
                title="Target users or audience not stated",
                detail="To be confirmed",
            )
        )
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.MEDIUM,
                category="Target Users",
                question="Who are the primary users or customers for this project?",
                why_it_matters="Audience expectations drive features, tone, and acceptance criteria.",
                blocks=["scope", "acceptance"],
            )
        )

    # ------------------------------------------------------------------
    # 7c. Technical Requirements & Integrations
    # ------------------------------------------------------------------
    tech_patterns = (
        r"\b(?:integration|integrations|integrate|integrated|api|apis|webhook|webhooks|"
        r"payment\s+gateway|razorpay|stripe|paypal|zapier|crm|erp|"
        r"react|react\s+native|angular|vue|flutter|node(?:\.js)?|django|flask|fastapi|"
        r"wordpress|shopify|firebase|aws|azure|gcp|render|vercel|heroku|"
        r"mysql|postgres(?:ql)?|mongodb)\b",
        r"\b(?:tech\s+stack|backend|frontend|database|hosting|cloud)\b",
    )
    tech_match = None
    for pat in tech_patterns:
        tech_match = re.search(pat, original_text, re.IGNORECASE)
        if tech_match:
            break
    if tech_match:
        span = _evidence_lock_span(original_text, tech_match.start(), tech_match.end())
        findings.append(
            Finding(
                id=next_fid(),
                category="Technical & Integrations",
                label=FindingLabel.CONFIRMED,
                polarity=FindingPolarity.REQUIRED,
                title="Technical requirement or integration stated",
                detail=span.quote,
                evidence=span,
            )
        )
    else:
        findings.append(
            Finding(
                id=next_fid(),
                category="Technical & Integrations",
                label=FindingLabel.MISSING,
                polarity=FindingPolarity.UNKNOWN,
                title="Required integrations or preferred tech stack not stated",
                detail="To be confirmed",
            )
        )
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.MEDIUM,
                category="Technical & Integrations",
                question="Are there required integrations (payments, CRM, WhatsApp, analytics) or a preferred tech stack?",
                why_it_matters="Integrations and stack choices change effort, cost, and hosting.",
                blocks=["scope", "cost", "timing"],
            )
        )

    # ------------------------------------------------------------------
    # 7d. Data, Security & Privacy
    # ------------------------------------------------------------------
    data_re = re.compile(
        r"\b(?:privacy|gdpr|hipaa|compliance|compliant|encrypt(?:ed|ion)?|secure|secured|"
        r"security|pii|personal\s+(?:data|information)|data\s+(?:retention|storage|protection|backup)|"
        r"cookies?|terms\s+of\s+service|two[- ]factor|2fa|confidential)\b",
        re.IGNORECASE,
    )
    data_matches = list(data_re.finditer(original_text))
    if data_matches:
        seen_data: set = set()
        for dm in data_matches:
            key = dm.group(0).lower()
            if key in seen_data:
                continue
            seen_data.add(key)
            span = _evidence_lock_span(original_text, dm.start(), dm.end())
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Data, Security & Privacy",
                    label=FindingLabel.CONFIRMED,
                    polarity=FindingPolarity.CONSTRAINT,
                    title="Data, security, or privacy requirement stated",
                    detail=span.quote,
                    evidence=span,
                )
            )
            if len(seen_data) >= 3:
                break
    else:
        findings.append(
            Finding(
                id=next_fid(),
                category="Data, Security & Privacy",
                label=FindingLabel.MISSING,
                polarity=FindingPolarity.UNKNOWN,
                title="Data handling, security, and privacy requirements not stated",
                detail="To be confirmed",
            )
        )
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.HIGH,
                category="Data, Security & Privacy",
                question="How should user data be stored and protected, and are there privacy or compliance requirements?",
                why_it_matters="Data handling and compliance affect architecture, liability, and cost.",
                blocks=["scope", "cost", "acceptance"],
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

        # Explainable scoring: a partially covered category loses 25 points per
        # unresolved gap, floored at 25. Resolving a gap therefore improves the
        # score immediately instead of only when the whole category is complete.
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
    overall = round(
        sum(c.score * c.weight for c in cat_scores) / total_weight
    )
    scope_radar = ScopeRadarReport(
        overall_score=overall,
        categories=cat_scores,
        critical_gaps=critical_gaps,
    )
    return findings, questions, scope_radar
