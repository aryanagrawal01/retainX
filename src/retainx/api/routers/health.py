"""Health distribution and per-customer history."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends

from retainx.api.composition import load_org_read_model
from retainx.api.deps import CurrentContext, Facade, get_container
from retainx.api.serialization import camelize_list
from retainx.app.container import Container

router = APIRouter(tags=["health"])


@router.get("/health/distribution")
def distribution(
    ctx: CurrentContext, facade: Facade, container: Container = Depends(get_container)
) -> dict[str, Any]:
    dto = facade.get_health_distribution(ctx)
    model = load_org_read_model(container, ctx)
    scores = [r["healthScore"] for r in model.rows if r["healthScore"] is not None]

    by_band = {"healthy": 0, "warning": 0, "high_risk": 0, "critical": 0}
    by_band.update({k: int(v) for k, v in dto.by_band.items()})

    return {
        "total": dto.total,
        "computedAt": dto.computed_at.isoformat() if dto.computed_at else None,
        "averageScore": round(sum(scores) / len(scores)) if scores else 0,
        "byBand": by_band,
        "decliningCount": sum(1 for s in scores if s < 50),
    }


@router.get("/customers/{customer_id}/health-history")
def history(customer_id: UUID, ctx: CurrentContext, facade: Facade) -> list[dict[str, Any]]:
    return camelize_list(facade.get_health_history(ctx, customer_id))


@router.post("/health/run")
def run_scoring(ctx: CurrentContext, facade: Facade) -> dict[str, int]:
    result = facade.run_health_scoring(ctx)
    return {"customersScored": result.customers_scored}
