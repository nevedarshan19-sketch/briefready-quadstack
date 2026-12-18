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
    CATEGORY_RATIONALE,
    CATEGORY_WEIGHTS,
    CRITICAL_CATEGORIES,
    SCOPERADAR_CATEGORIES,
    category_coverage_explanation,
    score_category,
)
from app.nlp_helper import NlpSignals
from app.scope_language import (
    CLAUSE_VERB_RE,
    NEGATION_CUE_RE,
    exclusion_cue,
    first_positive_match,
    is_negated_mention,
)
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


_EXCLUSION_QUALIFIER_RE = re.compile(
    r"\s+(?:yet|for\s+now|at\s+this\s+stage|currently|at\s+all|right\s+now|"
    r"required|needed)\b",
    re.IGNORECASE,
)


def _trim_span(text: str, start: int, end: int) -> Tuple[int, int]:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def _exclusion_span(
    original_text: str, start: int, end: int, cue: Tuple[int, int, str]
) -> EvidenceSpan:
    """Build a readable exclusion quotation that still passes EvidenceLock."""
    cue_start, cue_end, side = cue
    if side == "leading":
        span_start = cue_start
        between = original_text[cue_end:start]
        last_sep = None
        for sep in re.finditer(r"\b(?:or|and)\b|,", between, re.IGNORECASE):
            last_sep = sep
        if last_sep is not None and CLAUSE_VERB_RE.search(between):
            span_start = cue_end + last_sep.end()
            # Drop a leading verb so the quote reads as the excluded object
            # ("handle billing yet" -> "billing yet"). Only when the quote
            # starts after a separator, never when it starts at the cue.
            verb = re.match(
                r"\s*(?:build|create|make|handle|support|include|add|offer|"
                r"provide|need|want|do|use|have|process|implement)\s+",
                original_text[span_start:start],
                re.IGNORECASE,
            )
            if verb:
                span_start += verb.end()
        span_end = end
    else:
        span_start = start
        span_end = max(end, cue_end)

    qualifier = _EXCLUSION_QUALIFIER_RE.match(original_text[span_end:])
    if qualifier:
        span_end += qualifier.end()

    span_start, span_end = _trim_span(original_text, span_start, span_end)
    return _evidence_lock_span(original_text, span_start, span_end)


DETAIL_GAP_FEATURES = {"Workout logging", "In-app chat"}

_DETAIL_PATTERNS = {
    "Workout logging": (
        r"\b(?:exercises?|sets?|reps?|repetitions?|weights?|duration|notes?|"
        r"distance|calories|rounds?)\b"
    ),
    "In-app chat": (
        r"\b(?:one[- ]to[- ]one|1:1|group\s+chat|attachments?|images?|files?|"
        r"voice\s+notes?|messages?)\b"
    ),
}


def _feature_detail_present(text: str, title: str) -> bool:
    """True when the request already names concrete detail for a feature."""
    pattern = _DETAIL_PATTERNS.get(title)
    if not pattern:
        return False
    return first_positive_match(text, pattern) is not None

_MOBILE_RE = r"\b(?:app|application|mobile|ios|android|smartphone)\b"


def _has_confirmed_feature(findings: List[Finding], title: str) -> bool:
    return any(
        f.title == title and f.label == FindingLabel.CONFIRMED for f in findings
    )


def _is_excluded(findings: List[Finding], *needles: str) -> bool:
    """True when any explicit exclusion title contains one of the needles."""
    lowered = [n.lower() for n in needles]
    return any(
        f.polarity == FindingPolarity.EXCLUDED
        and any(n in f.title.lower() for n in lowered)
        for f in findings
    )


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

    is_mobile = (
        first_positive_match(original_text, _MOBILE_RE) is not None
    )

    # ------------------------------------------------------------------
    # 1. Objective & Business Goals
    # ------------------------------------------------------------------
    proj_re = re.compile(
        r"\b(?:build|make|create|need|design|develop|want)\s+(?:a|an)?\s*[^.!?\n]{2,70}?\b(?:restaurant\s+website|online\s+store|e-commerce\s+(?:site|website|store)|website|web\s+app|mobile\s+app|app|application|logo|instagram\s+posts?|social\s+media\s+posts?|landing\s+page|portfolio|platform|dashboard)\b",
        re.IGNORECASE,
    )
    proj_match = None
    for m in proj_re.finditer(original_text):
        if not is_negated_mention(original_text, m.start(), m.end()):
            proj_match = m
            break
    if proj_match is None:
        # Light Hinglish support: "website chahiye", "app banao", "logo banana hai".
        hinglish_proj_re = re.compile(
            r"\b(?:website|web\s+site|app|application|logo|platform|dashboard)\b"
            r"[^.!?\n]{0,30}?\b(?:chahiye|banao|banana|banwana)\b",
            re.IGNORECASE,
        )
        for m in hinglish_proj_re.finditer(original_text):
            if not is_negated_mention(original_text, m.start(), m.end()):
                proj_match = m
                break
    if proj_match is None:
        # Standalone positive deliverable phrases without a leading verb (e.g., "Company website...", "Logo design...").
        noun_proj_re = re.compile(
            r"\b(?:e-?commerce\s+(?:site|website|store)|company\s+website|restaurant\s+website|"
            r"business\s+website|portfolio\s+website|mobile\s+app|web\s+app|logo\s+design|"
            r"brand\s+identity|landing\s+page|online\s+store|website|web\s+site|"
            r"dashboard|portal|platform)\b",
            re.IGNORECASE,
        )
        for m in noun_proj_re.finditer(original_text):
            if not is_negated_mention(original_text, m.start(), m.end()):
                proj_match = m
                break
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
    # 2. Explicit exclusions (first-class) & confirmed platforms
    # ------------------------------------------------------------------
    # Exclusions are decisions, not gaps: keep their exact wording, and never
    # let an excluded technology define the project type or create a checklist
    # item. Conflicting mentions (include X / remove X) are left to the
    # conflict detector below instead of being flattened into an exclusion.
    exclusion_objects = [
        ("Website", r"\b(?:website|web\s+site|webpage|web\s+page|landing\s+page)\b"),
        ("Billing", r"\b(?:billing|invoic(?:e|es|ing)|subscription\s+billing)\b"),
        ("Online payments", r"\bonline\s+payments?\b"),
        ("Payments", r"\bpayments?\b"),
        ("Shopping cart", r"\bshopping\s+cart\b|\bcheckout\b"),
        ("Online booking", r"\bonline\s+booking\b|\bappointment\s+booking\b|\bappointments?\s+(?:booking|scheduling)\b|\bbook(?:ing)?\s+(?:an?\s+)?appointments?\b|\bschedule\s+(?:an?\s+)?appointments?\b|\bbook(?:ing)?\s+(?:a\s+)?table\b|\btable\s+(?:booking|reservations?)\b|\breservations?\b"),
        ("User accounts / login", r"\blogin\b|\buser\s+accounts?\b|\bsign\s*up\b"),
        ("In-app chat", r"\bchat\b|\bmessaging\b"),
        ("Workout logging", r"\bworkout\s+logs?\b|\bworkout\s+logging\b|\bworkout\s+tracking\b"),
        ("Notifications", r"\b(?:push\s+)?notifications?\b|\b(?:sms|email|whatsapp|push)\s+(?:reminders?|alerts?|messages?)\b|\breminders?\b|\balerts?\b"),
        ("Admin panel", r"\badmin\s+panel\b|\badmin\s+dashboard\b"),
        ("Logo design", r"\b(?:a\s+)?logo\b"),
    ]
    exclusion_spans: List[Tuple[int, int]] = []
    seen_exclusions: set = set()

    for excl_title, excl_pat in exclusion_objects:
        matches = list(re.finditer(excl_pat, original_text, re.IGNORECASE))
        if not matches:
            continue
        cues = [
            exclusion_cue(original_text, m.start(), m.end()) for m in matches
        ]
        if any(c is not None for c in cues) and any(c is None for c in cues):
            # Mixed positive/negative mentions -> conflict handling.
            continue

        for match, cue in zip(matches, cues):
            if cue is None:
                continue
            key = excl_title.lower()
            if key in seen_exclusions:
                break
            span = _exclusion_span(
                original_text, match.start(), match.end(), cue
            )
            if any(
                not (span.end <= s or span.start >= e)
                for s, e in exclusion_spans
            ):
                continue
            seen_exclusions.add(key)
            exclusion_spans.append((span.start, span.end))
            used_spans.append((span.start, span.end))
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Timeline, Budget & Constraints",
                    label=FindingLabel.CONFIRMED,
                    polarity=FindingPolarity.EXCLUDED,
                    title=f"{excl_title} excluded",
                    detail=span.quote,
                    evidence=span,
                    source=FindingSource.RULES,
                )
            )

    # Explicit platforms are first-class decisions: required, excluded, unclear,
    # or contradictory. When the same platform is both requested and excluded,
    # keep both exact statements and surface the contradiction instead of
    # silently choosing one.
    for platform_label, platform_pat in (
        ("iOS", r"\bios\b"),
        ("Android", r"\bandroid\b"),
    ):
        p_matches = list(re.finditer(platform_pat, original_text, re.IGNORECASE))
        if not p_matches:
            continue
        p_states: List[Tuple[re.Match, str, Optional[Tuple[int, int, str]]]] = []
        for pm in p_matches:
            cue = exclusion_cue(original_text, pm.start(), pm.end())
            clause = _clause_window(original_text, pm.start(), pm.end())
            if cue is not None:
                p_states.append((pm, "excluded", cue))
            elif UNCERTAINTY_RE.search(clause):
                p_states.append((pm, "unclear", None))
            else:
                p_states.append((pm, "required", None))

        unique_p_states = {st for _, st, _ in p_states}
        first_pm, first_pst, first_pcue = p_states[0]
        if len(unique_p_states) > 1:
            spans_by_state: Dict[str, EvidenceSpan] = {}
            for pm, st, _ in p_states:
                if st not in spans_by_state:
                    spans_by_state[st] = _expand_conflict_span(original_text, pm)
            ordered_spans = list(spans_by_state.values())
            for sp in ordered_spans:
                used_spans.append((sp.start, sp.end))
            quoted_list = " vs. ".join(f'"{sp.quote}"' for sp in ordered_spans)
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Functional Requirements",
                    label=FindingLabel.UNCLEAR,
                    polarity=FindingPolarity.UNKNOWN,
                    title=f"Conflicting statements for {platform_label} platform",
                    detail=f"Conflicting instructions detected: {quoted_list}",
                    evidence=ordered_spans[0],
                    additional_evidence=ordered_spans[1:],
                    needs_review=True,
                    reason="Both inclusion and exclusion/uncertainty detected for platform.",
                )
            )
            questions.append(
                ClientQuestion(
                    id=next_qid(),
                    priority=QuestionPriority.HIGH,
                    category="Functional Requirements",
                    question=f"Should {platform_label} platform be included or excluded?",
                    why_it_matters=f"The request contains conflicting platform statements ({quoted_list}).",
                    blocks=["scope", "cost", "timing"],
                )
            )
        elif first_pst == "excluded":
            span = _exclusion_span(original_text, first_pm.start(), first_pm.end(), first_pcue)
            used_spans.append((span.start, span.end))
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Timeline, Budget & Constraints",
                    label=FindingLabel.CONFIRMED,
                    polarity=FindingPolarity.EXCLUDED,
                    title=f"{platform_label} excluded",
                    detail=span.quote,
                    evidence=span,
                    source=FindingSource.RULES,
                )
            )
        elif first_pst == "unclear":
            span = _evidence_lock_span(original_text, first_pm.start(), first_pm.end())
            used_spans.append((span.start, span.end))
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Functional Requirements",
                    label=FindingLabel.UNCLEAR,
                    polarity=FindingPolarity.UNKNOWN,
                    title=f"Unclear platform scope: '{span.quote}'",
                    detail=f"'{span.quote}' is conditional or uncertain",
                    evidence=span,
                    needs_review=True,
                )
            )
            questions.append(
                ClientQuestion(
                    id=next_qid(),
                    priority=QuestionPriority.HIGH,
                    category="Functional Requirements",
                    question=f"Please confirm whether {platform_label} platform is required.",
                    why_it_matters="Platform choice directly determines tech stack, timeline, and cost.",
                    blocks=["scope", "cost", "timing"],
                )
            )
        else:
            span = _evidence_lock_span(original_text, first_pm.start(), first_pm.end())
            used_spans.append((span.start, span.end))
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Functional Requirements",
                    label=FindingLabel.CONFIRMED,
                    polarity=FindingPolarity.REQUIRED,
                    title=f"{platform_label} platform",
                    detail=f"{platform_label} platform",
                    evidence=span,
                    source=FindingSource.RULES,
                )
            )

    # ------------------------------------------------------------------
    # 2a. Features, platforms & exclusions (EvidenceLock: negation, uncertainty, conflicts)
    # ------------------------------------------------------------------
    claimed_feature_spans: List[Tuple[int, int]] = []
    feature_specs = [
        (r"\bonline\s+booking\b|\bappointment\s+booking\b|\bappointments?\s+(?:booking|scheduling)\b|\bbook(?:ing)?\s+(?:an?\s+)?appointments?\b|\bschedule\s+(?:an?\s+)?appointments?\b|\bbook(?:ing)?\s+(?:a\s+)?table\b|\btable\s+(?:booking|reservations?)\b|\breservations?\b", "Online booking"),
        (r"\bonline\s+payments?\b", "Online payments"),
        (r"\bpayments?\b", "Payments"),
        (r"\blogin\b|\buser\s+accounts?\b|\bsign\s*up\b", "User accounts / login"),
        (r"\bshopping\s+cart\b|\bcheckout\b", "Cart & checkout"),
        (r"\badmin\s+panel\b|\badmin\s+dashboard\b", "Admin panel"),
        (r"\b\d+\s+instagram\s+posts?\b|\binstagram\s+posts?\b", "Instagram posts"),
        (r"\b(?:a\s+)?logo\b", "Logo design"),
        (r"\b\d+\s+pages?\b", "Page count"),
        (r"\bworkout\s+logs?\b|\bworkout\s+logging\b|\bworkout\s+tracking\b|\bworkout\s+journal\b", "Workout logging"),
        (r"\bchat\b|\bin-app\s+messag(?:e|es|ing)\b|\bmessaging\b", "In-app chat"),
        (r"\bprogress\s+tracking\b|\bworkout\s+history\b|\bprogress\s+history\b", "Workout history & progress"),
        (r"\b(?:push\s+)?notifications?\b|\b(?:sms|email|whatsapp|push)\s+(?:reminders?|alerts?|messages?)\b|\breminders?\b|\balerts?\b", "Notifications"),
        (r"\broles?\b|\bpermissions?\b", "User roles & permissions"),
        (r"\bbilling\b|\bsubscriptions?\b|\binvoic(?:e|es|ing)\b", "Billing"),
        (r"\blike\s+(?:uber|airbnb|amazon|swiggy|zomato|netflix)\b", "Vague product comparison"),
    ]

    for pat, feat_title in feature_specs:
        matches = list(re.finditer(pat, original_text, re.IGNORECASE))
        if not matches:
            continue

        # Evaluate polarity of every occurrence for conflict detection
        states: List[Tuple[re.Match, str, Optional[Tuple[int, int, str]]]] = []
        for m in matches:
            # A broader feature (e.g. "Payments") must not double-count a span
            # already owned by a more specific feature (e.g. "Online payments").
            if any(
                m.start() >= s and m.end() <= e
                for s, e in claimed_feature_spans
            ):
                continue
            if any(
                not (m.end() <= s or m.start() >= e)
                for s, e in exclusion_spans
            ):
                # Already recorded as a first-class exclusion above.
                continue
            cue = exclusion_cue(original_text, m.start(), m.end())
            clause = _clause_window(original_text, m.start(), m.end())
            if cue is not None:
                states.append((m, "excluded", cue))
            elif UNCERTAINTY_RE.search(clause) or feat_title == "Vague product comparison":
                states.append((m, "unclear", None))
            else:
                states.append((m, "required", None))

        claimed_feature_spans.extend((m.start(), m.end()) for m in matches)

        if not states:
            continue

        unique_states = {st for _, st, _cue in states}
        first_m, first_state, first_cue = states[0]
        span = _evidence_lock_span(original_text, first_m.start(), first_m.end())

        if len(unique_states) > 1:
            # Conflict detected -> Unclear, preserving exact spans for contrasting statements
            spans_by_state: Dict[str, EvidenceSpan] = {}
            for m, st, _cue in states:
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
            span = _exclusion_span(
                original_text, first_m.start(), first_m.end(), first_cue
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
            if feat_title in DETAIL_GAP_FEATURES and not _feature_detail_present(
                original_text, feat_title
            ):
                findings.append(
                    Finding(
                        id=next_fid(),
                        category="Functional Requirements",
                        label=FindingLabel.UNCLEAR,
                        polarity=FindingPolarity.UNKNOWN,
                        title=f"{feat_title} details not specified",
                        detail=(
                            f"The high-level need is confirmed by '{span.quote}', "
                            "but the required data fields, flows, and acceptance "
                            "details are not stated."
                        ),
                        evidence=span,
                        needs_review=True,
                        reason=(
                            "High-level scope is confirmed; implementation detail "
                            "still needs client input."
                        ),
                    )
                )

    # Flag vague plural deliverables (e.g., "multiple deliverables")
    vague_deliv = first_positive_match(
        original_text,
        r"\b(?:multiple|various|several)\s+(?:deliverables?|features?|formats?|assets?)\b",
    )
    if vague_deliv:
        span = _evidence_lock_span(original_text, vague_deliv.start(), vague_deliv.end())
        findings.append(
            Finding(
                id=next_fid(),
                category="Functional Requirements",
                label=FindingLabel.UNCLEAR,
                polarity=FindingPolarity.UNKNOWN,
                title=f"Unclear deliverables scope: '{span.quote}'",
                detail=f"'{span.quote}' does not list the specific items required.",
                evidence=span,
                needs_review=True,
                reason="Exact deliverables must be enumerated before estimating.",
            )
        )
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.HIGH,
                category="Functional Requirements",
                question="Which specific deliverables or file formats should be included?",
                why_it_matters=f"'{span.quote}' leaves the exact list of deliverables open to interpretation.",
                blocks=["scope", "cost"],
            )
        )

    # Flag missing platform if request is for an app and no platform was mentioned
    app_mention = first_positive_match(original_text, r"\b(?:app|application)\b")
    platform_named = first_positive_match(
        original_text,
        r"\b(?:android|ios|web|cross[- ]platform|flutter|react\s+native)\b",
    )
    if app_mention is not None and platform_named is None:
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

    # Mobile-domain decisions: roles, permissions, notifications, and
    # history/progress. Questions are emitted only for decisions that are not
    # already answered, and the wording stays inside the app domain.
    if is_mobile:
        roles_match = first_positive_match(
            original_text,
            r"\b(?:user\s+roles?|roles?|user\s+accounts?|accounts?|login|sign\s*up)\b",
        )
        permissions_match = first_positive_match(
            original_text,
            r"\b(?:permissions?|access\s+rights?|privileges?)\b",
        )

        if roles_match is None and not _is_excluded(
            findings, "user accounts", "user roles"
        ):
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Functional Requirements",
                    label=FindingLabel.MISSING,
                    polarity=FindingPolarity.UNKNOWN,
                    title="User roles not stated",
                    detail="To be confirmed",
                )
            )
            questions.append(
                ClientQuestion(
                    id=next_qid(),
                    priority=QuestionPriority.HIGH,
                    category="Functional Requirements",
                    question="Which user roles should the app support (for example, personal trainer and client)?",
                    why_it_matters="Role separation changes the data model, permissions, and navigation.",
                    blocks=["scope", "cost"],
                )
            )

        if permissions_match is None and not _is_excluded(
            findings, "permissions", "user roles"
        ):
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Functional Requirements",
                    label=FindingLabel.MISSING,
                    polarity=FindingPolarity.UNKNOWN,
                    title="Account permissions for each role not stated",
                    detail="To be confirmed",
                )
            )
            questions.append(
                ClientQuestion(
                    id=next_qid(),
                    priority=QuestionPriority.MEDIUM,
                    category="Functional Requirements",
                    question="What can each role view or change (account permissions)?",
                    why_it_matters="Permissions determine data access, security, and admin controls.",
                    blocks=["scope", "acceptance"],
                )
            )

        if first_positive_match(
            original_text,
            r"\b(?:push\s+notifications?|notifications?)\b",
        ) is None and not _is_excluded(findings, "notification"):
            findings.append(
                Finding(
                    id=next_fid(),
                    category="Functional Requirements",
                    label=FindingLabel.MISSING,
                    polarity=FindingPolarity.UNKNOWN,
                    title="Notification requirements not stated",
                    detail="To be confirmed",
                )
            )
            questions.append(
                ClientQuestion(
                    id=next_qid(),
                    priority=QuestionPriority.MEDIUM,
                    category="Functional Requirements",
                    question="Should the app send push notifications (for example, workout reminders or new chat messages)?",
                    why_it_matters="Notifications add backend events, permission prompts, and testing scope.",
                    blocks=["scope", "timing"],
                )
            )

        if _has_confirmed_feature(findings, "Workout logging"):
            if first_positive_match(
                original_text,
                r"\b(?:workout\s+history|progress\s+tracking|progress\s+history|history|progress)\b",
            ) is None and not _is_excluded(
                findings, "workout history", "progress tracking"
            ):
                findings.append(
                    Finding(
                        id=next_fid(),
                        category="Functional Requirements",
                        label=FindingLabel.MISSING,
                        polarity=FindingPolarity.UNKNOWN,
                        title="Workout history and progress tracking not specified",
                        detail="To be confirmed",
                    )
                )
                questions.append(
                    ClientQuestion(
                        id=next_qid(),
                        priority=QuestionPriority.MEDIUM,
                        category="Functional Requirements",
                        question="What should workout history and progress tracking show (past sessions, charts, personal records)?",
                        why_it_matters="History and progress views change data storage and UI scope.",
                        blocks=["scope", "acceptance"],
                    )
                )

            if not _feature_detail_present(original_text, "Workout logging"):
                questions.append(
                    ClientQuestion(
                        id=next_qid(),
                        priority=QuestionPriority.HIGH,
                        category="Functional Requirements",
                        question="Which data should each workout log capture (exercises, sets, reps, weights, duration, notes)?",
                        why_it_matters="'workout logs' is confirmed, but the fields and flows are not specified.",
                        blocks=["scope", "cost"],
                    )
                )

        if _has_confirmed_feature(findings, "In-app chat") and not _feature_detail_present(
            original_text, "In-app chat"
        ):
            questions.append(
                ClientQuestion(
                    id=next_qid(),
                    priority=QuestionPriority.HIGH,
                    category="Functional Requirements",
                    question="What should chat support (one-to-one trainer-client messages, group chat, attachments)?",
                    why_it_matters="'chat' is confirmed, but participants, message types, and history are not specified.",
                    blocks=["scope", "cost"],
                )
            )

    # Flag missing page/feature breakdown only for a positive website request
    website_pattern = r"\b(?:website|web\s+site|webpage|web\s+page)\b"
    website_mention = first_positive_match(original_text, website_pattern)
    website_conflict = website_mention is not None and any(
        is_negated_mention(original_text, m.start(), m.end())
        for m in re.finditer(website_pattern, original_text, re.IGNORECASE)
    )
    if website_mention is not None and not website_conflict and not re.search(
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

    # Flag missing authentication/user roles only for interactive/transactional
    # software that is not already handled by the mobile-domain block above.
    if not is_mobile and first_positive_match(
        original_text,
        r"\b(?:app|application|platform|dashboard|portal|online\s+store|e-commerce|booking)\b",
    ) is not None and first_positive_match(
        original_text,
        r"\b(?:login|accounts?|sign\s*up|auth(?:entication)?|roles?|admin|guest\s+checkout)\b",
    ) is None and not _is_excluded(findings, "user accounts", "user roles"):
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
        admin_excluded = _is_excluded(findings, "admin panel")
        role_examples = "distinct roles" if admin_excluded else "distinct roles (e.g., customer vs. admin)"
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.MEDIUM,
                category="Functional Requirements",
                question=f"Will users need login/accounts or {role_examples}?",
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
        "create", "creates", "design", "designs", "develop",
        "project", "projects", "client", "clients", "please",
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
                question=(
                    "Can you share 2-3 reference apps or screens showing the style you want?"
                    if is_mobile
                    else "Can you share 2-3 reference links or examples showing the style you want?"
                ),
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
                title=(
                    "Who supplies app content and assets is not stated"
                    if is_mobile
                    else "Who supplies text, photos, and assets is not stated"
                ),
                detail="To be confirmed",
            )
        )
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.HIGH,
                category="Deliverables & Acceptance",
                question=(
                    "Who will supply the app content (exercise library, trainer profiles, images, copy)?"
                    if is_mobile
                    else "Who will supply the copy, photos, menu/product data, and brand assets?"
                ),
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
        required_platforms = [
            label
            for label in ("iOS", "Android")
            if _has_confirmed_feature(findings, f"{label} platform")
        ]
        if len(required_platforms) == 1:
            release_question = (
                f"What counts as done for the {required_platforms[0]} release "
                "(store submission, test build, sign-off)?"
            )
        elif len(required_platforms) == 2:
            release_question = (
                "What counts as done for the iOS and Android release "
                "(store submission, test build, sign-off)?"
            )
        else:
            release_question = (
                "What counts as done for the mobile release "
                "(store submission, test build, sign-off)?"
            )
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=(
                    QuestionPriority.MEDIUM if is_mobile else QuestionPriority.LOW
                ),
                category="Deliverables & Acceptance",
                question=(
                    release_question
                    if is_mobile
                    else "What counts as done (hosting, file formats, number of revisions) before final sign-off?"
                ),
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
        r"\bfor\s+(?:[A-Za-z]+\s+){0,2}(?:trainers?|coaches?|clients?|customers?|members?|users?|students?|patients?|professionals?|athletes?|players?|teams?|businesses?|owners?|managers?|staff|employees?)\b",
        r"\bfor\s+(?:customers|clients|students|patients|users|tourists|professionals|kids|children|adults|women|men|seniors)\b",
        r"\b(?:b2b|b2c|enterprise|small\s+business)\b",
        r"\b(?:end\s+users?|target\s+audience)\b",
        # "customers can book", "patients receive reminders" — the actor is the audience.
        r"\b(?:customers?|clients?|patients?|students?|members?|users?)(?=\s+(?:can|will|should|need|want|are|use|book|browse|pay|receive|view|manage)\b)",
    )
    audience_match = None
    for pat in audience_patterns:
        audience_match = first_positive_match(original_text, pat)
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
        tech_match = first_positive_match(original_text, pat)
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
        payments_excluded = any(
            f.polarity == FindingPolarity.EXCLUDED
            and ("billing" in f.title.lower() or "payment" in f.title.lower())
            for f in findings
        )
        if is_mobile:
            tech_question = (
                "Are there required integrations (backend sync, analytics, health data) "
                "or a preferred app tech stack?"
            )
            if payments_excluded:
                tech_question = (
                    "Are there required integrations (backend sync, analytics, health data) "
                    "or a preferred app tech stack? Billing is excluded from this phase."
                )
        else:
            tech_question = (
                "Are there required integrations (payments, CRM, WhatsApp, analytics) "
                "or a preferred tech stack?"
            )
            if payments_excluded:
                tech_question = (
                    "Are there required integrations (CRM, WhatsApp, analytics) or a "
                    "preferred tech stack? Billing is excluded from this phase."
                )
        questions.append(
            ClientQuestion(
                id=next_qid(),
                priority=QuestionPriority.MEDIUM,
                category="Technical & Integrations",
                question=tech_question,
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
    data_matches = [
        dm
        for dm in data_re.finditer(original_text)
        if not is_negated_mention(original_text, dm.start(), dm.end())
    ]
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
        # Excluded items are decisions, not coverage: they never count as
        # confirmed requirements and they are never reported as missing.
        excl = sum(
            1 for f in cat_f if f.polarity == FindingPolarity.EXCLUDED
        )
        conf = sum(
            1
            for f in cat_f
            if f.label == FindingLabel.CONFIRMED
            and f.polarity != FindingPolarity.EXCLUDED
        )
        uncl = sum(1 for f in cat_f if f.label == FindingLabel.UNCLEAR)
        miss = sum(1 for f in cat_f if f.label == FindingLabel.MISSING)

        # Explainable scoring: a partially covered category loses 25 points per
        # unresolved gap, floored at 25. Resolving a gap therefore improves the
        # score immediately instead of only when the whole category is complete.
        # The shared scorer also guarantees an empty category is never complete.
        status, score = score_category(conf, uncl, miss, excl)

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
                excluded_count=excl,
                user_provided_count=0,
                why_it_matters=CATEGORY_RATIONALE.get(cat, ""),
                coverage_explanation=category_coverage_explanation(
                    status, conf, uncl, miss, excl
                ),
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
