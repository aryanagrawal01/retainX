"""Copilot DTOs (FR-COP-01/02)."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class CitationDTO(BaseModel):
    """Where an answer's numbers came from (FR-COP-02). ``as_of`` is the
    computation timestamp when the underlying metric carries one — some
    live-computed metrics (e.g. campaign performance) genuinely have none,
    and this is left ``None`` rather than a fabricated value."""

    model_config = ConfigDict(frozen=True)

    metric: str
    as_of: datetime | None
    model_version: int | None = None


class CopilotAnswerDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    question: str
    intent: str
    answer: str
    citations: tuple[CitationDTO, ...]


class SupportedQuestionDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    intent: str
    example: str
    description: str
