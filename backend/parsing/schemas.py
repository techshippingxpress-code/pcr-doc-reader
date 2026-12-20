from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints

Cell = Annotated[str, StringConstraints(max_length=2000)]


class Block(BaseModel):
    page: int = Field(default=1, ge=1)
    type: str = Field(default="text", max_length=32)
    text: str = Field(default="", max_length=100_000)
    rows: list[list[Cell]] | None = Field(default=None, max_length=2000)
    box: list[float] | None = Field(default=None, min_length=4, max_length=4)  # fractions of the page


class DocumentOut(BaseModel):
    id: int
    original_filename: str
    content_type: str
    has_file: bool
    page_count: int
    ocr_engine: str = ""
    blocks: list[Block]
    insights: list[dict[str, Any]]
    needs_review: bool
    created_at: str


class DocumentSummary(BaseModel):
    id: int
    original_filename: str
    page_count: int
    snippet: str
    needs_review: bool
    created_at: str


class DocumentUpdate(BaseModel):
    """Manual corrections from the frontend; the server recomputes insights."""

    blocks: list[Block] = Field(max_length=2000)


class LlmRequest(BaseModel):
    """One local-LLM action over a document's extracted text."""

    action: Literal["clean", "summarize", "ask"]
    question: str | None = Field(default=None, max_length=1000)
    model: str | None = Field(default=None, max_length=120)


class LlmOut(BaseModel):
    action: str
    model: str
    text: str
    truncated: bool = False
    guardrail: str = "llm"  # "llm" | "deterministic-fallback" (clean only)


class ExtractOut(BaseModel):
    """Response from the stateless extract endpoint."""
    text: str
    blocks: list[Block]
    engine: str
    page_count: int
    warnings: list[str] = []


class TextProcessIn(BaseModel):
    """Input for stateless text processing (clean/summarize)."""
    text: str = Field(max_length=200_000)
    model: str | None = Field(default=None, max_length=120)


class TextProcessOut(BaseModel):
    """Output from stateless text processing."""
    text: str
    model: str
    truncated: bool = False
    guardrail: str = "llm"
