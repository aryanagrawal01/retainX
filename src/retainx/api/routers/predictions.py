"""Scored-customer list and the batch scoring run."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends

from retainx.api.composition import load_org_read_model
from retainx.api.deps import CurrentContext, Facade, get_container
from retainx.api.serialization import camelize
from retainx.app.container import Container

router = APIRouter(tags=["predictions"])

_REASON_LABELS = {
    "usage_decline": "Declining product usage",
    "complaint_volume": "Support complaints",
    "late_payments": "Late or failed payments",
    "price_increase": "Price sensitivity",
    "low_engagement": "Low purchase engagement",
    "downgrade": "Recent downgrade",
}


@router.get("/predictions")
def list_predictions(
    ctx: CurrentContext,
    container: Container = Depends(get_container),
    riskBands: str | None = None,
    query: str | None = None,
) -> list[dict[str, Any]]:
    model = load_org_read_model(container, ctx)
    rows: list[dict[str, Any]] = []

    for row in model.rows:
        if row["status"] == "churned":
            continue
        raw = model.predictions.get(row["id"])
        if raw is None:
            continue
        reason_codes = raw["reasonCodes"]
        reason = reason_codes[0] if reason_codes else None
        rows.append(
            {
                "customerId": row["id"],
                "customerName": row["name"],
                "externalCustomerId": row["externalCustomerId"],
                "churnProbability": raw["probability"],
                "riskBand": raw["riskBand"],
                "healthScore": row["healthScore"],
                "mrr": row["mrr"],
                "arrAtRisk": row["arrAtRisk"] or 0,
                "topReason": _REASON_LABELS.get(reason or "", None),
                "predictedAt": raw["predictedAt"],
            }
        )

    bands = [b for b in (riskBands or "").split(",") if b]
    if bands:
        rows = [r for r in rows if r["riskBand"] in bands]
    if query:
        needle = query.lower()
        rows = [r for r in rows if needle in r["customerName"].lower()]

    rows.sort(key=lambda r: r["arrAtRisk"], reverse=True)
    return rows


@router.get("/customers/{customer_id}/prediction")
def for_customer(customer_id: UUID, ctx: CurrentContext, facade: Facade) -> Any:
    prediction = facade.get_latest_prediction(ctx, customer_id)
    return camelize(prediction) if prediction else None


@router.post("/predictions/score-all")
def score_all(ctx: CurrentContext, facade: Facade) -> dict[str, Any]:
    run = facade.score_all_customers(ctx)
    return {
        "scoringRunId": str(run.scoring_run_id),
        "modelVersion": run.model_version,
        "totalCustomers": run.total_customers,
        "customersScored": run.customers_scored,
        "predictedAt": run.predicted_at.isoformat(),
    }
