"""Stateless Groq answering with authenticated retrieval and source verification.

No evidence returns an explicit abstention; provider failures return a sanitized
503. Unsupported claims are omitted with a warning only when the remaining
answer passes verification again; otherwise the answer is withheld.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import CurrentUser
from chat.rag import dual_path_enabled
from chat.routes import SourceOut
from generation.providers import provider_status
from generation.service import persist_generation, run_generation
from generation.types import AnswerFormat, GenerationUnavailableError
from storage.database import get_db

router = APIRouter(prefix="/api/generation", tags=["generation"])

MAX_QUESTION_CHARS = 2000


class GenerateRequest(BaseModel):
    question: str
    topK: int = Field(default=5, ge=1, le=20)
    answerFormat: str = Field(default="10", description="Academic answer format: 5, 10 or 15 marks.")


class GenerationVerification(BaseModel):
    claimCount: int
    supportedClaims: int
    unsupportedClaims: list[str]
    uncitedClaims: int
    citationAccuracy: float
    verified: bool
    #: Answer-level state: SUPPORTED | PARTIALLY_SUPPORTED | UNSUPPORTED |
    #: INSUFFICIENT_EVIDENCE.  ``verified`` means the first of those only.
    status: str = "UNSUPPORTED"
    #: Claims whose numeric value belongs to a different entity than the
    #: question asks about (the measured wrong-entity failure).
    wrongEntityClaims: list[str] = []


class GenerateResponse(BaseModel):
    answer: str
    engine: str = "groq"
    model: str
    answerFormat: str
    marks: int
    latencyMs: int
    abstained: bool
    insufficientContext: bool
    question: str
    sources: list[SourceOut]
    verification: GenerationVerification
    warnings: list[str]
    pipelineVersion: str


@router.post("/answer", response_model=GenerateResponse)
async def generate_answer(
    body: GenerateRequest,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
):
    """Retired unrestricted generation endpoint; use the source answer contract."""
    raise HTTPException(status_code=410, detail={
        "error": "This generation endpoint has been retired by the source-preserving redesign.",
        "replacement": "/api/chat/ask",
        "answerMode": "Use original for source excerpts or simple for constrained simplification.",
    })
