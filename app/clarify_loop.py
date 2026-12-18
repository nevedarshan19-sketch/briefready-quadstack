"""ClarifyLoop (server-side re-evaluation) for BriefReady Sigma.

Implements the complete clarification cycle without mutating the original text:

1. generate      -> questions already produced by /api/review
2. prioritize    -> questions are sorted High > Medium > Low
3. edit          -> the client types an answer in the UI
4. client reply  -> answer arrives here
5. save          -> clarification is echoed with source=user_provided
6. link          -> answer is linked to the question id, field, and findings
7. re-evaluate   -> unresolved findings are removed and the category is re-scored
8. update brief  -> the matching brief field is updated
9. show changes  -> a before/after change log is returned
10. preserve history -> an append-only version is returned and kept client-side

The server remains stateless: it never stores requests, answers, or history.
"""

from copy import deepcopy
import re
from typing import Any, Dict, List, Set, Tuple

from app.analysis_bridge import run_analysis
from app.categories import (
    CATEGORY_RATIONALE,
    CATEGORY_TO_BRIEF_FIELD,
    category_coverage_explanation,
    normalize_category,
    score_category,
)
from app.nlp_helper import nlp_helper
from app.output_builder import build_outputs
from app.schemas import CategoryScore, CategoryStatus, ScopeRadarReport


_TO_CONFIRM = {"", "to be confirmed", "none stated"}
_YES_NO_RE = re.compile(
    r"^(?:yes|no|yeah|nope|sure|ok|okay|confirmed|approved|required|not required|"
    r"not needed|no need|none|nothing|maybe|tbd)[.! ]*$",
    re.IGNORECASE,
)
_CURRENCY_RE = re.compile(r"(?:₹|rs\.?|inr|\$|€|£)\s*\d", re.IGNORECASE)
_BARE_AMOUNT_RE = re.compile(
    r"\b\d{2,}(?:[.,]\d+)?\s*(?:k|m|lakh|lac|crore|thousand|hundred)?\b",
    re.IGNORECASE,
)
_DATE_RE = re.compile(
    r"\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|"
    r"dec(?:ember)?|week|month|day|year|quarter|q[1-4]|asap|soon|next|"
    r"before|after|by\s+\w+|\d{1,2}[/-]\d{1,2})\b",
    re.IGNORECASE,
)
_ROLE_WORDS_RE = re.compile(
    r"\b(?:admin(?:istrator)?s?|manager|staff|employees?|customers?|clients?|"
    r"trainers?|coaches?|doctors?|nurses?|patients?|students?|teachers?|"
    r"owners?|members?|users?|guests?|clinics?|hospitals?|gyms?|salons?|"
    r"restaurants?|schools?|business(?:es)?|teams?|organi[sz]ations?)\b",
    re.IGNORECASE,
)
_PLATFORM_WORDS_RE = re.compile(
    r"\b(?:ios|android|web|mobile|desktop|tablet|cross[- ]platform|all\s+of\s+them)\b",
    re.IGNORECASE,
)
_NOTIFICATION_WORDS_RE = re.compile(
    r"\b(?:notifications?|reminders?|alerts?|push|sms|email|whatsapp|messages?)\b",
    re.IGNORECASE,
)
_SECURITY_WORDS_RE = re.compile(
    r"\b(?:encrypt(?:ed|ion)?|gdpr|hipaa|pci|soc\s*2|secure|security|privacy|"
    r"authenticat(?:e|ion)|authori[sz](?:e|ation)|access\s+control|backup|"
    r"retention|compliance|password|2fa|mfa|login)\b",
    re.IGNORECASE,
)
_TECH_WORDS_RE = re.compile(
    r"\b(?:react|angular|vue|flutter|node(?:\.js)?|python|django|flask|fastapi|"
    r"stripe|razorpay|paypal|whatsapp|twilio|sendgrid|firebase|supabase|aws|"
    r"azure|gcp|render|vercel|postgres(?:ql)?|mysql|mongodb|api|sdk|webhook|"
    r"database|backend|frontend|analytics|integration)\b",
    re.IGNORECASE,
)
_DESIGN_WORDS_RE = re.compile(
    r"\b(?:colou?rs?|blue|green|red|black|white|dark|light|font|typeface|logo|"
    r"brand|style|modern|minimal|clean|accessible|contrast|layout|design)\b",
    re.IGNORECASE,
)
_CONTENT_WORDS_RE = re.compile(
    r"\b(?:content|copy|photos?|images?|assets?|brand|text|videos?|logo|"
    r"provide|supply|client|customer)\b",
    re.IGNORECASE,
)
_STOPWORDS = {
    "what", "when", "which", "should", "would", "could", "your", "with",
    "this", "that", "from", "have", "need", "will", "please", "about",
    "their", "there", "these", "those", "does", "include", "excluded",
    "final", "confirm", "exact", "range", "target", "delivery", "date",
    "project", "deliverable", "want", "built", "before", "after", "many",
    "much", "also", "they", "them", "then", "than",
}


def _field_for(category: str, question_text: str) -> str:
    """Resolve merged categories to a precise brief field."""
    text = (question_text or "").lower()
    if category == "Timeline, Budget & Constraints":
        if any(word in text for word in ("budget", "price", "cost", "rs", "inr", "rupee", "$")):
            return "budget"
        if any(word in text for word in ("timeline", "date", "deadline", "deliver", "launch", "when")):
            return "timeline"
        return "constraints"
    if category == "Deliverables & Acceptance":
        if any(word in text for word in ("content", "asset", "copy", "photo", "image", "provide")):
            return "content_and_responsibilities"
        return "acceptance_criteria"
    if category == "Functional Requirements":
        return "functional_requirements"
    return CATEGORY_TO_BRIEF_FIELD.get(category, "constraints")


def _keywords(text: str) -> Set[str]:
    stemmed: Set[str] = set()
    for word in re.findall(r"[a-z]{4,}", (text or "").lower()):
        if word in _STOPWORDS:
            continue
        stemmed.add(word)
        if len(word) > 4 and word.endswith("s"):
            stemmed.add(word[:-1])
    return stemmed


def _answer_is_relevant(
    answer: str,
    question_text: str,
    category: str,
    field: str,
    findings: List,
) -> bool:
    """Reject answers that cannot reasonably resolve the tracked gap.

    Coverage must reflect evidence, not merely the presence of any text in the
    answer box. A relevant answer either shares meaningful vocabulary with the
    question/findings or uses a domain signal the question explicitly asks for
    (money, dates, roles, platforms, security, technology, design, content).
    """
    text = (answer or "").strip().lower()
    if len(text) < 2:
        return False
    if _YES_NO_RE.match(text):
        return True

    question_lower = (question_text or "").lower()
    context = " ".join(
        [question_lower]
        + [
            f"{f.title} {f.detail}"
            for f in findings
            if f.category == category
            and f.label.value in ("Unclear", "Missing")
        ]
    )
    if _keywords(answer) & _keywords(context):
        return True

    if field == "budget" and (
        _CURRENCY_RE.search(text) or _BARE_AMOUNT_RE.search(text)
    ):
        return True
    if field == "timeline" and _DATE_RE.search(text):
        return True

    if category == "Target Users" and _ROLE_WORDS_RE.search(text):
        return True

    if category == "Functional Requirements":
        if any(
            word in question_lower
            for word in ("platform", "android", "ios", "web", "mobile")
        ) and _PLATFORM_WORDS_RE.search(text):
            return True
        if any(
            word in question_lower
            for word in ("role", "permission", "account", "login", "user")
        ) and _ROLE_WORDS_RE.search(text):
            return True
        if any(
            word in question_lower
            for word in ("notification", "reminder", "alert")
        ) and _NOTIFICATION_WORDS_RE.search(text):
            return True

    if category == "Technical & Integrations" and _TECH_WORDS_RE.search(text):
        return True
    if category == "Data, Security & Privacy" and _SECURITY_WORDS_RE.search(text):
        return True
    if category == "UI/UX" and _DESIGN_WORDS_RE.search(text):
        return True
    if field == "content_and_responsibilities" and _CONTENT_WORDS_RE.search(text):
        return True

    return False


def _finding_matches_field(f, category: str, field: str, question_text: str) -> bool:
    """Decide whether a gap finding is answered by this clarification."""
    text = f"{f.title} {f.detail}".lower()
    if category == "Timeline, Budget & Constraints":
        if field == "budget":
            return "budget" in text or "price" in text or "cost" in text
        if field == "timeline":
            return "timeline" in text or "date" in text or "due" in text
        return "budget" not in text and "timeline" not in text and "date" not in text
    if category == "Deliverables & Acceptance":
        if field == "content_and_responsibilities":
            return "content" in text or "responsib" in text or "supplies" in text
        if field == "acceptance_criteria":
            return any(
                word in text for word in ("accept", "revision", "done", "sign")
            )
        return True
    if category == "Functional Requirements":
        return bool(_keywords(question_text) & _keywords(text))
    return True


def _append_value(current: Any, answer: str) -> Any:
    if isinstance(current, list):
        if any(str(item).strip().lower() == answer.lower() for item in current):
            return current
        return current + [answer]
    text = str(current or "").strip()
    if text.lower() in _TO_CONFIRM:
        return answer
    if answer.lower() in text.lower():
        return text
    return f"{text}; {answer}"


def _display(value: Any) -> str:
    if isinstance(value, list):
        return "; ".join(str(v) for v in value) if value else "To be confirmed"
    text = str(value or "").strip()
    return text or "To be confirmed"


def _rescore_radar(
    radar: ScopeRadarReport,
    findings: List,
    resolved_finding_ids: Set[str],
) -> Tuple[ScopeRadarReport, int, int]:
    """Recompute weighted coverage from the gaps that remain after clarification."""
    new_categories: List[CategoryScore] = []
    critical_gaps: List[str] = []

    for cat in radar.categories:
        cat_findings = [f for f in findings if f.category == cat.category]
        gap_findings = [
            f for f in cat_findings if f.label.value in ("Unclear", "Missing")
        ]
        remaining_gaps = [
            f for f in gap_findings if f.id not in resolved_finding_ids
        ]
        resolved_gaps = [
            f for f in gap_findings if f.id in resolved_finding_ids
        ]
        confirmed = sum(
            1
            for f in cat_findings
            if f.label.value == "Confirmed"
            and getattr(f, "polarity", None) is not None
            and f.polarity.value != "excluded"
        )
        excluded = sum(
            1
            for f in cat_findings
            if getattr(f, "polarity", None) is not None
            and f.polarity.value == "excluded"
        )
        unclear = sum(1 for f in remaining_gaps if f.label.value == "Unclear")
        missing = sum(1 for f in remaining_gaps if f.label.value == "Missing")
        answered = len(resolved_gaps)

        status, score = score_category(
            confirmed, unclear, missing, excluded, answered
        )

        if status != CategoryStatus.COMPLETE and cat.category in (
            "Objective & Business Goals",
            "Target Users",
            "Functional Requirements",
            "Deliverables & Acceptance",
            "Timeline, Budget & Constraints",
        ):
            critical_gaps.append(cat.category)

        new_categories.append(
            CategoryScore(
                category=cat.category,
                status=status,
                score=score,
                weight=cat.weight,
                confirmed_count=confirmed,
                unclear_count=unclear,
                missing_count=missing,
                excluded_count=excluded,
                user_provided_count=answered,
                why_it_matters=CATEGORY_RATIONALE.get(cat.category, ""),
                coverage_explanation=category_coverage_explanation(
                    status, confirmed, unclear, missing, excluded, answered
                ),
            )
        )

    total_weight = sum(c.weight for c in new_categories) or 1
    overall = round(sum(c.score * c.weight for c in new_categories) / total_weight)
    return (
        ScopeRadarReport(
            overall_score=overall,
            categories=new_categories,
            critical_gaps=critical_gaps,
            project_type=radar.project_type,
            project_type_label=radar.project_type_label,
            project_type_reason=radar.project_type_reason,
        ),
        radar.overall_score,
        overall,
    )


def apply_clarifications(
    original_text: str,
    clarifications: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Re-run analysis and apply client answers as a non-destructive overlay."""
    signals = nlp_helper.analyze(original_text)
    findings, raw_questions, radar = run_analysis(original_text, signals)
    brief, checklist, sorted_questions = build_outputs(findings, raw_questions)

    # Ignore exact duplicate submissions (double-clicks, replayed sessions)
    # instead of silently applying the same answer twice.
    deduped: List[Dict[str, Any]] = []
    seen_keys: Set[Tuple[str, str, str, str]] = set()
    for item in clarifications:
        key = (
            str(item.get("question_id") or ""),
            normalize_category(item.get("question_category")) or "",
            str(item.get("question_text") or "").strip().lower(),
            str(item.get("client_answer") or "").strip().lower(),
        )
        if key in seen_keys:
            continue
        seen_keys.add(key)
        deduped.append(item)
    clarifications = deduped

    # Contradictory answers to the same question must be surfaced, not silently
    # merged into a single confident decision.
    answer_groups: Dict[str, List[str]] = {}
    question_texts: Dict[str, str] = {}
    for item in clarifications:
        answer = str(item.get("client_answer") or "").strip()
        if not answer:
            continue
        key = str(item.get("question_id") or item.get("question_text") or "")
        question_texts.setdefault(key, str(item.get("question_text") or ""))
        answers = answer_groups.setdefault(key, [])
        if answer.lower() not in {a.lower() for a in answers}:
            answers.append(answer)
    conflicting_answers = [
        {
            "question_id": key,
            "question_text": question_texts.get(key, ""),
            "answers": answers,
            "status": "contradictory",
        }
        for key, answers in answer_groups.items()
        if len(answers) > 1
    ]

    updated_brief = deepcopy(brief)
    applied: List[Dict[str, Any]] = []
    changes: List[Dict[str, Any]] = []
    resolved_finding_ids: Set[str] = set()
    resolved_question_ids: Set[str] = set()

    for item in clarifications:
        category = normalize_category(item.get("question_category"))
        answer = str(item.get("client_answer") or "").strip()
        if not answer:
            continue
        question_text = str(item.get("question_text") or "")
        question_id = item.get("question_id")
        field = _field_for(category, question_text)

        before_value = getattr(updated_brief, field, "")
        before_display = _display(before_value)
        relevant = _answer_is_relevant(
            answer, question_text, category, field, findings
        )

        linked_question_ids: List[str] = []
        linked_finding_ids: List[str] = []
        if relevant:
            after_value = _append_value(before_value, answer)
            setattr(updated_brief, field, after_value)
            after_display = _display(after_value)

            # Link the answer to its question(s) and open findings.
            for q in sorted_questions:
                if q.category != category:
                    continue
                if question_id and q.id == question_id:
                    linked_question_ids.append(q.id)
                elif not question_id and _field_for(q.category, q.question) == field:
                    linked_question_ids.append(q.id)
            for qid in linked_question_ids:
                resolved_question_ids.add(qid)

            for f in findings:
                if f.category != category or f.label.value not in ("Unclear", "Missing"):
                    continue
                if _finding_matches_field(f, category, field, question_text):
                    linked_finding_ids.append(f.id)
                    resolved_finding_ids.add(f.id)
            status = "answered"
            note = None
        else:
            # Keep the answer for audit and human review, but never let an
            # unrelated sentence resolve a gap or inflate coverage.
            after_display = before_display
            status = "needs_review"
            note = (
                f"Needs review: the answer did not address '{question_text or field}'. "
                "It was recorded but not treated as confirmed coverage."
            )

        applied.append(
            {
                "question_id": question_id,
                "question_category": category,
                "question_text": question_text,
                "client_answer": answer,
                "resolved_value": after_display,
                "brief_field": field,
                "source": "user_provided",
                "status": status,
                "applied_to_brief": bool(relevant),
                "needs_review_reason": note,
                "linked_question_ids": linked_question_ids,
                "linked_finding_ids": linked_finding_ids,
            }
        )
        changes.append(
            {
                "step": "re-evaluated",
                "category": category,
                "brief_field": field,
                "before": before_display,
                "after": after_display,
                "submitted_answer": answer,
                "question_id": question_id,
                "source": "user_provided",
                "accepted": bool(relevant),
                "status": status,
            }
        )

    conflict_ids = {
        str(c.get("question_id"))
        for c in conflicting_answers
        if c.get("question_id")
    }
    if conflict_ids:
        for entry in applied:
            if str(entry.get("question_id")) in conflict_ids:
                entry["status"] = "needs_review"
                entry["needs_review_reason"] = (
                    "Contradictory answers were submitted for this question; "
                    "both are retained for human review."
                )

    updated_radar, score_before, score_after = _rescore_radar(
        radar, findings, resolved_finding_ids
    )

    remaining_questions = [
        q for q in sorted_questions if q.id not in resolved_question_ids
    ]

    # Step 8 continued: rebuild open items from the gaps that remain.
    updated_brief.open_items = [
        f"{f.category}: {f.title}"
        for f in findings
        if f.label.value in ("Unclear", "Missing")
        and f.id not in resolved_finding_ids
    ]

    resolved_categories = sorted(
        {c for c in (item["question_category"] for item in applied)}
    )
    # "Resolved" above means "linked by an answer"; a category can still be
    # partial. Report completion separately so consumers cannot read an answered
    # but incomplete category as finished.
    completed_categories = sorted(
        c.category
        for c in updated_radar.categories
        if c.status == CategoryStatus.COMPLETE
    )
    score_delta = score_after - score_before

    # Keep original evidence, user-provided answers, unresolved decisions, and
    # recommendation-only suggestions visibly separate. Answers are never given
    # source offsets, so they can never masquerade as original quotations.
    original_requirements = [
        {
            "category": f.category,
            "title": f.title,
            "quote": f.evidence.quote,
            "start": f.evidence.start,
            "end": f.evidence.end,
            "source": "original_text",
        }
        for f in findings
        if f.label.value == "Confirmed"
        and f.polarity.value != "excluded"
        and f.evidence is not None
    ]
    unresolved_decisions = [
        {
            "category": f.category,
            "title": f.title,
            "label": f.label.value,
            "needs_review": bool(f.needs_review),
        }
        for f in findings
        if f.label.value in ("Unclear", "Missing")
        and f.id not in resolved_finding_ids
    ]
    recommendations = [
        {
            "category": f.category,
            "text": f"Confirm '{f.title}' with the client before estimating or signing off.",
            "status": "recommendation_only",
            "confirmed": False,
        }
        for f in findings
        if f.label.value in ("Unclear", "Missing")
        and f.id not in resolved_finding_ids
    ][:8]

    return {
        "original_text": original_text,
        "original_text_unchanged": True,
        "clarifications": applied,
        "changes": changes,
        "updated_brief": updated_brief.dict(),
        "updated_scope_radar": updated_radar.dict(),
        "remaining_questions": [q.dict() for q in remaining_questions],
        "resolved_categories": resolved_categories,
        "completed_categories": completed_categories,
        "resolved_finding_ids": sorted(resolved_finding_ids),
        "version": len(applied),
        "original_requirements": original_requirements,
        "clarification_answers": applied,
        "unresolved_decisions": unresolved_decisions,
        "recommendations": recommendations,
        "conflicting_answers": conflicting_answers,
        "summary": {
            "score_before": score_before,
            "score_after": score_after,
            "score_delta": score_delta,
            "categories_resolved": len(resolved_categories),
            "categories_completed": len(completed_categories),
            "questions_before": len(sorted_questions),
            "questions_after": len(remaining_questions),
            "questions_resolved": len(sorted_questions) - len(remaining_questions),
            "original_requirements": len(original_requirements),
            "user_provided_answers": len(applied),
            "unresolved_decisions": len(unresolved_decisions),
            "conflicting_answers": len(conflicting_answers),
        },
        "source": "user_provided",
        "note": (
            "Client answers were linked to their questions and open findings, then "
            "the brief and ScopeRadar were re-evaluated. The original request text is "
            "preserved unchanged and history is append-only. Original evidence, "
            "user-provided answers, unresolved decisions, and recommendations are "
            "reported separately."
        ),
    }
