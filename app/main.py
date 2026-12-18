"""BriefReady FastAPI Application (Complete Team Quadstack Build).

Integrates:
- Darshan Neve: FastAPI/Pydantic API contract, request validation, output builder,
  spaCy/fallback light NLP, optional AI with EvidenceLock & fallback, static hosting
- Darshan Bhoge: EvidenceLock & ScopeRadar analysis engine (app/analysis_engine.py)
- Aditya Deshmukh: Side-by-side interactive frontend (static/)
"""

import logging
import os
from typing import List, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.ai_step import run_optional_ai_step
from app.analysis_bridge import register_analysis_engine, run_analysis
from app.analysis_engine import analyze_request
from app.clarify_loop import apply_clarifications
from app.config import settings
from app.nlp_helper import nlp_helper
from app.output_builder import build_outputs
from app.schemas import (
    ErrorResponse,
    Finding,
    FindingLabel,
    FindingPolarity,
    FindingSource,
    ReviewMetadata,
    ReviewRequest,
    ReviewResponse,
)

# Wire Darshan Bhoge's full EvidenceLock + ScopeRadar engine into the backend
register_analysis_engine(analyze_request)

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="BriefReady: Turn vague project requests into evidence-backed briefs, checklists, and client questions.",
)

logger = logging.getLogger("briefready")


class ClarificationItem(BaseModel):
    """A single client answer linked to a generated clarification question."""

    question_id: Optional[str] = None
    question_category: str
    question_text: str = ""
    client_answer: str = Field(..., min_length=1)


class ClarifyRequest(BaseModel):
    """ClarifyLoop: apply client answers, re-evaluate, and return a change log.

    Supports both the full batch (`clarifications`) and the Round 2 single-answer
    shape (`question_category` + `client_answer`) for backward compatibility.
    """

    original_text: str = Field(..., min_length=1)
    clarifications: List[ClarificationItem] = Field(default_factory=list)
    question_category: Optional[str] = None
    question_text: Optional[str] = None
    client_answer: Optional[str] = None
    use_ai: bool = False


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    first_err = exc.errors()[0] if exc.errors() else {}
    msg = first_err.get("msg", "Invalid request payload.")
    err = ErrorResponse(
        error_code="VALIDATION_ERROR",
        message="Request validation failed.",
        detail=msg,
    )
    return JSONResponse(status_code=422, content=err.dict())


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    if isinstance(exc.detail, dict) and "error_code" in exc.detail:
        return JSONResponse(status_code=exc.status_code, content=exc.detail)
    err = ErrorResponse(
        error_code="HTTP_ERROR",
        message=str(exc.detail),
    )
    return JSONResponse(status_code=exc.status_code, content=err.dict())


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Return the same JSON error shape for unexpected failures.

    Request text is never logged or echoed: only the route and exception type
    are recorded so operators can debug without retaining client content.
    """
    logger.exception(
        "Unhandled error on %s (%s)", request.url.path, type(exc).__name__
    )
    err = ErrorResponse(
        error_code="INTERNAL_ERROR",
        message="An unexpected server error occurred.",
        detail="Please retry. No request content was stored.",
    )
    return JSONResponse(status_code=500, content=err.dict())


@app.get("/api/health")
async def health_check() -> dict:
    return {
        "status": "ok",
        "service": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "spacy_active": nlp_helper.spacy_active,
        "nlp_engine": nlp_helper.nlp_engine,
        "ai_configured": bool(settings.AI_API_KEY),
        "ai_provider": settings.AI_PROVIDER,
        "ai_model": settings.AI_MODEL,
        "max_request_chars": settings.MAX_REQUEST_CHARS,
        "stores_requests": settings.STORE_REQUESTS,
    }


@app.get("/api/samples")
async def get_sample_requests() -> dict:
    return {
        "samples": [
            {
                "id": "restaurant_website",
                "title": "Restaurant Website (Worked Example)",
                "text": "Build a modern restaurant website with online booking. Budget is Rs 15,000. Deliver it ASAP. Online payments are not required.",
            },
            {
                "id": "clinic_demo",
                "title": "Clinic Booking Platform (Full Demo)",
                "text": (
                    "Build a clinic booking platform for patients and therapists. "
                    "Patients can book appointments, view therapist profiles, and receive SMS reminders. "
                    "Therapists need a login to manage availability. "
                    "Use React and Razorpay for prepaid sessions. "
                    "Store medical data securely and comply with privacy rules. "
                    "Budget is maybe \u20b980,000. Launch by 15 March 2026. "
                    "Include online payments for deposits. Online payments are not required."
                ),
            },
            {
                "id": "gym_app",
                "title": "Gym App (Example A)",
                "text": "Make an app for my gym like Uber. It should be simple and fast. Launch soon.",
            },
            {
                "id": "bakery_branding",
                "title": "Bakery Logo & Posts (Example B)",
                "text": "Need a logo and 5 Instagram posts for my bakery by Friday. Budget is flexible. Do not use red.",
            },
            {
                "id": "conflict_store",
                "title": "Conflicting Request Test",
                "text": "Build an online store with shopping cart. Include payments. Remove payments.",
            },
            {
                "id": "tech_and_privacy",
                "title": "Tech, Users & Privacy (Round 3)",
                "text": "Build a React booking platform for students with Razorpay payments and WhatsApp reminders. Budget is \u20b980,000. Deliver in 6 weeks. Store personal data securely.",
            },
            {
                "id": "long_contradiction",
                "title": "Long-Request Contradiction Test",
                "text": "We need a customer portal for patients. The portal must support user profiles and appointment booking. Patients should not have profiles. Do not include online payments. Include online payments for deposits.",
            },
        ]
    }


@app.post(
    "/api/review",
    response_model=ReviewResponse,
    responses={
        400: {"model": ErrorResponse},
        413: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
async def review_request(payload: ReviewRequest) -> ReviewResponse:
    original_text = payload.text
    stripped_len = len(original_text.strip())

    if stripped_len < settings.MIN_REQUEST_CHARS:
        raise HTTPException(
            status_code=400,
            detail=ErrorResponse(
                error_code="INPUT_TOO_SHORT",
                message=f"Project request must be at least {settings.MIN_REQUEST_CHARS} characters.",
                detail="Please paste a complete project request message.",
            ).dict(),
        )

    if len(original_text) > settings.MAX_REQUEST_CHARS:
        raise HTTPException(
            status_code=413,
            detail=ErrorResponse(
                error_code="INPUT_TOO_LARGE",
                message=f"Project request exceeds the {settings.MAX_REQUEST_CHARS}-character limit.",
                detail=f"Received {len(original_text)} characters. Please shorten the request.",
            ).dict(),
        )

    signals = nlp_helper.analyze(original_text)
    findings, raw_questions, scope_radar = run_analysis(original_text, signals)

    ai_suggestions, ai_used, ai_status, ai_notice = run_optional_ai_step(
        original_text=original_text,
        rule_findings=findings,
        use_ai=payload.use_ai,
        signals=signals,
    )

    brief, checklist, sorted_questions = build_outputs(findings, raw_questions)

    metadata = ReviewMetadata(
        spacy_active=signals.spacy_active,
        nlp_engine=signals.nlp_engine,
        ai_used=ai_used,
        ai_status=ai_status,
        ai_notice=ai_notice,
    )

    return ReviewResponse(
        original_text=original_text,
        findings=findings,
        brief=brief,
        checklist=checklist,
        questions=sorted_questions,
        scope_radar=scope_radar,
        ai_suggestions=ai_suggestions,
        metadata=metadata,
    )


@app.post("/api/clarify")
async def clarify_question(payload: ClarifyRequest) -> dict:
    """ClarifyLoop: save answers, re-evaluate, update the brief, and show changes.

    The original request is never modified and nothing is stored server-side.
    """
    original_text = payload.original_text

    if len(original_text.strip()) < settings.MIN_REQUEST_CHARS:
        raise HTTPException(
            status_code=400,
            detail=ErrorResponse(
                error_code="INPUT_TOO_SHORT",
                message=f"Original request must be at least {settings.MIN_REQUEST_CHARS} characters.",
                detail="Send the same project request that was reviewed.",
            ).dict(),
        )

    if len(original_text) > settings.MAX_REQUEST_CHARS:
        raise HTTPException(
            status_code=413,
            detail=ErrorResponse(
                error_code="INPUT_TOO_LARGE",
                message=f"Original request exceeds the {settings.MAX_REQUEST_CHARS}-character limit.",
                detail=f"Received {len(original_text)} characters.",
            ).dict(),
        )

    items: List[dict] = [
        {
            "question_id": c.question_id,
            "question_category": c.question_category,
            "question_text": c.question_text,
            "client_answer": c.client_answer,
        }
        for c in payload.clarifications
    ]

    # Backward-compatible single-answer shape.
    if not items and payload.question_category and payload.client_answer is not None:
        items.append(
            {
                "question_id": None,
                "question_category": payload.question_category,
                "question_text": payload.question_text or "",
                "client_answer": payload.client_answer,
            }
        )

    if not items:
        raise HTTPException(
            status_code=400,
            detail=ErrorResponse(
                error_code="NO_CLARIFICATIONS",
                message="Provide at least one clarification answer.",
            ).dict(),
        )

    if len(items) > settings.MAX_CLARIFICATIONS:
        raise HTTPException(
            status_code=413,
            detail=ErrorResponse(
                error_code="TOO_MANY_CLARIFICATIONS",
                message=f"A maximum of {settings.MAX_CLARIFICATIONS} clarifications can be applied at once.",
            ).dict(),
        )

    total_chars = len(original_text)
    for item in items:
        answer = str(item.get("client_answer") or "").strip()
        question_text = str(item.get("question_text") or "").strip()
        category = str(item.get("question_category") or "").strip()

        if not answer:
            raise HTTPException(
                status_code=400,
                detail=ErrorResponse(
                    error_code="EMPTY_ANSWER",
                    message="Client answer cannot be empty.",
                ).dict(),
            )
        if len(answer) > settings.MAX_ANSWER_CHARS:
            raise HTTPException(
                status_code=413,
                detail=ErrorResponse(
                    error_code="ANSWER_TOO_LARGE",
                    message=f"Client answer exceeds the {settings.MAX_ANSWER_CHARS:,}-character limit.",
                ).dict(),
            )
        if len(question_text) > settings.MAX_QUESTION_TEXT_CHARS:
            raise HTTPException(
                status_code=413,
                detail=ErrorResponse(
                    error_code="QUESTION_TEXT_TOO_LARGE",
                    message=f"Question text exceeds the {settings.MAX_QUESTION_TEXT_CHARS}-character limit.",
                ).dict(),
            )
        if len(category) > 100:
            raise HTTPException(
                status_code=413,
                detail=ErrorResponse(
                    error_code="CATEGORY_TOO_LARGE",
                    message="Question category exceeds the 100-character limit.",
                ).dict(),
            )
        item["client_answer"] = answer
        item["question_text"] = question_text
        item["question_category"] = category
        total_chars += len(answer) + len(question_text) + len(category)

    if total_chars > settings.MAX_CLARIFY_PAYLOAD_CHARS:
        raise HTTPException(
            status_code=413,
            detail=ErrorResponse(
                error_code="PAYLOAD_TOO_LARGE",
                message="The clarification payload is too large.",
                detail=f"Received {total_chars} characters across the request and answers.",
            ).dict(),
        )

    return apply_clarifications(original_text, items)


if os.path.isdir(settings.STATIC_DIR):
    app.mount("/static", StaticFiles(directory=settings.STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
async def serve_frontend():
    index_path = os.path.join(settings.STATIC_DIR, "index.html")
    if os.path.isfile(index_path):
        return FileResponse(index_path)
    return JSONResponse(
        {
            "message": "BriefReady API is running.",
            "docs_url": "/docs",
        }
    )
