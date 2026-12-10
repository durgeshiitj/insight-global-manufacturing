from typing import Literal

from pydantic import BaseModel, Field

Source = Literal["safety", "maintenance", "quality"]


class ChatRequest(BaseModel):
    thread_id: str | None = None
    user_id: str
    message: str = Field(min_length=1, max_length=2000)


class ResumeRequest(BaseModel):
    thread_id: str
    interrupt_id: str
    decision: Literal["approve", "reject"]
    edits: dict | None = None


class Citation(BaseModel):
    doc_id: str
    title: str
    section: str
    snippet: str
    score: float


class RouteDecision(BaseModel):
    sources: list[Source] = []
    confidence: float = 0.0
    needs_clarification: bool = False
    rationale: str = ""


class FinalAnswer(BaseModel):
    text: str
    citations: list[Citation] = []
    confidence: float = 0.0
    flags: list[str] = []


class ErrorBody(BaseModel):
    code: str
    message: str
