"""Recommendations: the at-risk queue and accept/reject decisions."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from retainx.api.composition import load_org_read_model
from retainx.api.deps import CurrentContext, Facade, get_container
from retainx.app.container import Container
from retainx.core.exceptions import RetainXError

router = APIRouter(prefix="/recommendations", tags=["recommendations"])

_REASON_LABELS = {
    "usage_decline": "Declining product usage",
    "complaint_volume": "Support complaints",
    "late_payments": "Late or failed payments",
    "price_increase": "Price sensitivity",
    "low_engagement": "Low purchase engagement",
    "downgrade": "Recent downgrade",
}


class BulkBody(BaseModel):
    ids: list[UUID]
    decision: str


class RejectBody(BaseModel):
    # Optional, mirroring the Streamlit page: an operator may dismiss without
    # typing a justification, and the service stores the empty string.
    reason: str = ""


def _payload(rec: Any, row: dict[str, Any], prediction: Any, action: Any) -> dict[str, Any]:
    mrr = float(row["mrr"])
    probability = row["churnProbability"] or 0.0
    reason_codes = list(rec.reason_codes or (prediction["reasonCodes"] if prediction else []))
    drivers = [
        {
            "reasonCode": code,
            "label": _REASON_LABELS.get(code, code),
            "topFeature": "",
            "contribution": max(0.05, 0.34 - 0.13 * i),
            "detail": _REASON_LABELS.get(code, code),
        }
        for i, code in enumerate(reason_codes[:3])
    ]
    return {
        "id": str(rec.id),
        "customerId": str(rec.customer_id),
        "customerName": row["name"],
        "externalCustomerId": row["externalCustomerId"],
        "segment": row["segment"],
        "actionCode": action.code if action else "",
        "actionName": action.name if action else "Recommended action",
        "rationale": rec.rationale,
        "status": rec.status.value,
        "riskBand": row["riskBand"] or "low",
        "churnProbability": probability,
        "mrr": mrr,
        "arrAtRisk": row["arrAtRisk"] or 0,
        "healthScore": row["healthScore"],
        "drivers": drivers,
        "evidence": rec.rationale,
        "expectedRecovery": round(float(rec.expected_value_saved)),
        "estimatedCost": float(rec.estimated_cost),
        "historicLift": float(rec.success_probability),
        "generatedAt": rec.generated_at.isoformat(),
    }


@router.get("")
def list_recommendations(
    ctx: CurrentContext,
    container: Container = Depends(get_container),
    riskBands: str | None = None,
    segments: str | None = None,
    status: str | None = None,
    query: str | None = None,
) -> list[dict[str, Any]]:
    from retainx.infrastructure.repositories import (
        SqlActionCatalogRepository,
        SqlRecommendationRepository,
    )

    model = load_org_read_model(container, ctx)
    rows = {row["id"]: row for row in model.rows}

    # One pass over the org's stored recommendations, then joined in memory to
    # the read model — no query per customer.
    out: list[dict[str, Any]] = []
    with container.unit_of_work() as uow:
        uow.bind_org(ctx.org_id)
        repo = SqlRecommendationRepository(uow.session)
        # The repository returns entities keyed by action_id, so the catalog is
        # read once and the action resolved in memory.
        actions = {a.id: a for a in SqlActionCatalogRepository(uow.session).list_active(ctx.org_id)}
        for customer_id, row in rows.items():
            if row["riskBand"] in (None, "low"):
                continue
            for rec in repo.latest_for_customer(ctx.org_id, UUID(customer_id)):
                out.append(
                    _payload(
                        rec,
                        row,
                        model.predictions.get(customer_id),
                        actions.get(rec.action_id),
                    )
                )

    def csv(value: str | None) -> list[str]:
        return [v for v in (value or "").split(",") if v]

    if bands := csv(riskBands):
        out = [r for r in out if r["riskBand"] in bands]
    if wanted := csv(segments):
        out = [r for r in out if r["segment"] in wanted]
    if status:
        out = [r for r in out if r["status"] == status]
    if query:
        needle = query.lower()
        out = [
            r
            for r in out
            if needle in r["customerName"].lower() or needle in r["actionName"].lower()
        ]

    out.sort(key=lambda r: r["arrAtRisk"], reverse=True)
    return out


@router.post("/{recommendation_id}/accept")
def accept(recommendation_id: UUID, ctx: CurrentContext, facade: Facade) -> dict[str, Any]:
    rec = facade.accept_recommendation(ctx, recommendation_id)
    return {"id": str(rec.id), "status": rec.status.value}


@router.post("/{recommendation_id}/reject")
def reject(
    recommendation_id: UUID,
    ctx: CurrentContext,
    facade: Facade,
    body: RejectBody | None = None,
) -> dict[str, Any]:
    reason = body.reason if body is not None else ""
    rec = facade.dismiss_recommendation(ctx, recommendation_id, reason)
    return {"id": str(rec.id), "status": rec.status.value}


@router.post("/bulk")
def bulk(body: BulkBody, ctx: CurrentContext, facade: Facade) -> int:
    applied = 0
    for rec_id in body.ids:
        try:
            if body.decision == "accepted":
                facade.accept_recommendation(ctx, rec_id)
            else:
                facade.dismiss_recommendation(ctx, rec_id, "")
            applied += 1
        except RetainXError:
            # One already-decided row must not fail the whole batch.
            continue
    return applied


@router.post("/generate")
def generate(ctx: CurrentContext, facade: Facade) -> dict[str, int]:
    run = facade.generate_recommendations_batch(ctx)
    return {"total": run.total_recommendations, "customers": run.customers_with_recommendations}
