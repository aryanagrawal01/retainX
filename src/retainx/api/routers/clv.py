"""Customer lifetime value: summary rankings and per-customer estimates."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends

from retainx.api.composition import load_org_read_model
from retainx.api.deps import CurrentContext, Facade, get_container
from retainx.api.serialization import camelize
from retainx.app.container import Container

router = APIRouter(prefix="/clv", tags=["clv"])


def _segment_of(model: Any, customer_id: str) -> str | None:
    row = model.by_id(customer_id)
    return row["segment"] if row else None


@router.get("/summary")
def summary(
    ctx: CurrentContext,
    facade: Facade,
    limit: int = 20,
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    rankings = facade.get_top_clv_customers(ctx, limit)
    model = load_org_read_model(container, ctx)
    values = [r["clv"] for r in model.rows if r["clv"] is not None]

    def probability_for(customer_id: UUID) -> float:
        raw = model.predictions.get(str(customer_id))
        return float(raw["probability"]) if raw else 0.0

    return {
        "averageClv": round(sum(values) / len(values)) if values else 0,
        "totalCustomerValue": round(sum(values)),
        "totalRetentionValue": round(sum(float(r.retention_value) for r in rankings)),
        "rankings": [
            {
                "customerId": str(r.customer_id),
                "customerName": r.name,
                "externalCustomerId": r.external_customer_id,
                "segment": _segment_of(model, str(r.customer_id)),
                "expectedRevenue12m": float(r.expected_revenue_12m),
                "retentionValue": float(r.retention_value),
                "churnProbability": probability_for(r.customer_id),
            }
            for r in rankings
        ],
    }


@router.get("/customers/{customer_id}")
def for_customer(customer_id: UUID, ctx: CurrentContext, facade: Facade) -> Any:
    clv = facade.get_clv(ctx, customer_id)
    return camelize(clv) if clv else None


@router.post("/predict-all")
def predict_all(ctx: CurrentContext, facade: Facade) -> dict[str, int]:
    run = facade.predict_all_clv(ctx)
    return {"customersScored": run.customers_scored}
