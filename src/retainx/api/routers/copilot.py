"""Copilot: grounded Q&A with citations."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from retainx.api.deps import CurrentContext, Facade
from retainx.core.exceptions import CopilotCannotAnswerError

router = APIRouter(prefix="/copilot", tags=["copilot"])

# Which stored metric each supported intent reads from, shown as the source
# chip beside a suggested question.
_SOURCES = {
    "revenue_at_risk": "revenue_risk_snapshot",
    "top_at_risk_customers": "revenue_at_risk_queue",
    "churn_drivers": "root_cause_drivers",
    "segment_stats": "segment_stats",
    "campaign_performance": "campaign_performance",
    "health_distribution": "health_distribution",
    "clv_rankings": "clv_rankings",
}


class AskBody(BaseModel):
    question: str


@router.post("/ask")
def ask(body: AskBody, ctx: CurrentContext, facade: Facade) -> dict[str, Any]:
    try:
        answer = facade.ask_copilot(ctx, body.question)
    except CopilotCannotAnswerError as exc:
        # A refusal is a normal answer shape for this screen, not an error.
        return {
            "question": body.question,
            "intent": "unsupported",
            "answer": "",
            "paragraphs": [],
            "blocks": [],
            "citations": [],
            "cannotAnswer": {"needed": getattr(exc, "needed", str(exc))},
        }

    return {
        "question": answer.question,
        "intent": answer.intent,
        "answer": answer.answer,
        # The service returns one grounded prose answer; the client renders a
        # list of paragraphs, so it arrives as a single-element list.
        "paragraphs": [answer.answer] if answer.answer else [],
        "blocks": [],
        "citations": [
            {
                "metric": c.metric,
                "asOf": c.as_of.isoformat() if c.as_of else None,
                "modelVersion": c.model_version,
            }
            for c in answer.citations
        ],
    }


@router.get("/supported-questions")
def supported_questions(ctx: CurrentContext, facade: Facade) -> list[dict[str, Any]]:
    return [
        {
            "intent": q.intent,
            "example": q.example,
            "description": q.description,
            "source": _SOURCES.get(q.intent, q.intent),
        }
        for q in facade.list_supported_copilot_questions(ctx)
    ]
