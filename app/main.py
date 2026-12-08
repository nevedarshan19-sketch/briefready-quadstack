"""BriefReady FastAPI Application (Complete Team Quadstack Build).

Integrates:
- Darshan Neve: FastAPI/Pydantic API contract, request validation, output builder,
  spaCy/fallback light NLP, optional AI with EvidenceLock & fallback, static hosting
- Darshan Bhoge: EvidenceLock & ScopeRadar analysis engine (app/analysis_engine.py)
- Aditya Deshmukh: Side-by-side interactive frontend (static/)
"""

import os
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.ai_step import run_optional_ai_step
from app.analysis_bridge import register_analysis_engine, run_analysis
from app.analysis_engine import analyze_request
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


class ClarifyRequest(BaseModel):
    """ClarifyLoop Lite: statelessly apply a client's answer while keeping original evidence."""

    original_text: str = Field(..., min_length=1)
    question_category: str
    question_text: str
    client_answer: str = Field(..., min_length=1)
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
    """ClarifyLoop Lite: apply a client answer without altering original_text or storing state."""
    answer = payload.client_answer.strip()
    if not answer:
        raise HTTPException(
            status_code=400,
            detail=ErrorResponse(
                error_code="EMPTY_ANSWER",
                message="Client answer cannot be empty.",
            ).dict(),
        )
    if len(answer) > 2000:
        raise HTTPException(
            status_code=413,
            detail=ErrorResponse(
                error_code="ANSWER_TOO_LARGE",
                message="Client answer exceeds the 2,000-character limit.",
            ).dict(),
        )
    return {
        "category": payload.question_category,
        "resolved_value": answer,
        "source": FindingSource.USER_PROVIDED.value,
        "original_text_unchanged": True,
        "note": f"Clarified from client answer to: '{payload.question_text}'",
    }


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
