from typing import Annotated, Any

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
