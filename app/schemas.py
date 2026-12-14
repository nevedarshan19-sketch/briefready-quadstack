"""API Contract & Pydantic Models for BriefReady.

Owned by: Darshan Neve (Backend / Output)
Shared across:
  - Aditya Deshmukh (Frontend display & editing)
  - Darshan Bhoge (Analysis engine: EvidenceLock & ScopeRadar)
  - Danish Shaikh (QA & labelled test suite)
"""

from enum import Enum
from typing import Dict, List, Optional
from pydantic import BaseModel, Field, root_validator, validator


class FindingLabel(str, Enum):
    CONFIRMED = "Confirmed"
    UNCLEAR = "Unclear"
    MISSING = "Missing"


class FindingPolarity(str, Enum):
    REQUIRED = "required"
    EXCLUDED = "excluded"
    CONSTRAINT = "constraint"
    UNKNOWN = "unknown"


class FindingSource(str, Enum):
    RULES = "rules"
    AI_SUGGESTION = "ai_suggestion"
    USER_PROVIDED = "user_provided"


class QuestionPriority(str, Enum):
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"


class CategoryStatus(str, Enum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    UNCLEAR = "unclear"
    MISSING = "missing"


class EvidenceSpan(BaseModel):
    """Exact substring reference in the untouched original_text."""

    quote: str = Field(..., min_length=1, description="Exact substring from original_text")
    start: int = Field(..., ge=0, description="0-based start character offset")
    end: int = Field(..., gt=0, description="0-based exclusive end character offset")

    @root_validator
    def check_offsets(cls, values):
        start = values.get("start")
        end = values.get("end")
        quote = values.get("quote")
        if start is not None and end is not None:
            if end <= start:
                raise ValueError("EvidenceSpan 'end' must be greater than 'start'")
            if quote is not None and (end - start) != len(quote):
                raise ValueError("EvidenceSpan length (end - start) must equal len(quote)")
        return values


class Finding(BaseModel):
    """A single EvidenceLock-validated finding from the pasted request."""

    id: str
    category: str = Field(..., description="One of the 8 ScopeRadar decision categories")
    label: FindingLabel
    polarity: FindingPolarity = FindingPolarity.UNKNOWN
    title: str
    detail: str
    evidence: Optional[EvidenceSpan] = None
    additional_evidence: List[EvidenceSpan] = Field(
        default_factory=list,
        description="Additional exact source spans (e.g., contrasting quotes in a conflict)",
    )
    source: FindingSource = FindingSource.RULES
    needs_review: bool = False
    reason: Optional[str] = None

    @root_validator
    def require_evidence_for_confirmed_or_unclear(cls, values):
        label = values.get("label")
        evidence = values.get("evidence")
        if label in (FindingLabel.CONFIRMED, FindingLabel.UNCLEAR) and evidence is None:
            raise ValueError(
                f"Finding with label '{label.value}' must include an exact EvidenceSpan"
            )
        if label == FindingLabel.MISSING and evidence is not None:
            raise ValueError("Finding with label 'Missing' must not invent an EvidenceSpan")
        return values


class CategoryScore(BaseModel):
    category: str
    status: CategoryStatus
    score: int = Field(..., ge=0, le=100)
    weight: int = Field(default=0, ge=0, le=100, description="Contribution weight; weights sum to 100")
    confirmed_count: int = 0
    unclear_count: int = 0
    missing_count: int = 0
    excluded_count: int = Field(
        default=0,
        description="Explicit exclusions recorded for this category; they never count as missing requirements",
    )
    user_provided_count: int = Field(
        default=0,
        description="Answered clarification decisions for this category; kept separate from original evidence",
    )
    why_it_matters: str = Field(
        default="",
        description="Product rationale for why this decision category affects scope, risk, or cost",
    )
    coverage_explanation: str = Field(
        default="",
        description="Deterministic explanation of why coverage is complete or incomplete",
    )


class ScopeRadarReport(BaseModel):
    """Completeness across the 8 decision categories."""

    overall_score: int = Field(..., ge=0, le=100)
    categories: List[CategoryScore]
    critical_gaps: List[str] = Field(default_factory=list)
    project_type: str = Field(
        default="unknown",
        description="website | application | logo_design | mixed | unknown",
    )
    project_type_label: str = Field(
        default="Unspecified",
        description="Human-readable project type label",
    )
    project_type_reason: str = Field(
        default="",
        description="Exact client wording that supports the detected project type",
    )


class BriefField(BaseModel):
    value: str
    source: FindingSource = FindingSource.RULES
    evidence: Optional[EvidenceSpan] = None


class StructuredBrief(BaseModel):
    """Editable project brief built strictly from validated findings."""

    objective: str = "To be confirmed"
    target_users: str = "To be confirmed"
    deliverables: List[str] = Field(default_factory=list)
    functional_requirements: List[str] = Field(default_factory=list)
    exclusions: List[str] = Field(default_factory=list)
    constraints: List[str] = Field(default_factory=list)
    budget: str = "To be confirmed"
    timeline: str = "To be confirmed"
    ui_ux: str = "To be confirmed"
    technical_requirements: str = "To be confirmed"
    data_security: str = "To be confirmed"
    content_and_responsibilities: str = "To be confirmed"
    acceptance_criteria: str = "To be confirmed"
    open_items: List[str] = Field(default_factory=list)


class ChecklistItem(BaseModel):
    """Only confirmed positive deliverables enter the checklist."""

    id: str
    task: str
    category: str
    evidence: EvidenceSpan
    source: FindingSource = FindingSource.RULES


class ClientQuestion(BaseModel):
    id: str
    priority: QuestionPriority
    category: str
    question: str
    why_it_matters: str
    blocks: List[str] = Field(
        default_factory=list,
        description="What this blocks: scope, cost, timing, or acceptance",
    )


class ReviewMetadata(BaseModel):
    spacy_active: bool
    nlp_engine: str
    ai_used: bool = False
    ai_status: str = Field(
        default="disabled",
        description="disabled | active | fallback_to_rules",
    )
    ai_notice: Optional[str] = None
    limits_notice: str = (
        "Automated extraction checks exact quotes and rules, but may miss unusual wording. "
        "Review findings and edit the brief before sending to a client."
    )


class ReviewRequest(BaseModel):
    text: str = Field(..., description="Raw project request pasted by the user")
    use_ai: bool = Field(
        default=False,
        description="Optional AI suggestion mode (never overrides rule results)",
    )

    @validator("text")
    def validate_non_empty_text(cls, v: str) -> str:
        if not isinstance(v, str) or not v.strip():
            raise ValueError("Project request text cannot be empty.")
        return v


class ReviewResponse(BaseModel):
    original_text: str
    findings: List[Finding]
    brief: StructuredBrief
    checklist: List[ChecklistItem]
    questions: List[ClientQuestion]
    scope_radar: ScopeRadarReport
    ai_suggestions: List[Finding] = Field(
        default_factory=list,
        description="Optional AI suggestions awaiting human review; never overrides rules.",
    )
    metadata: ReviewMetadata


class ErrorResponse(BaseModel):
    error_code: str
    message: str
    detail: Optional[str] = None
