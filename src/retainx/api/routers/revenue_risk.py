"""Revenue at risk: snapshot, recompute, and the money → cohort drill."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from retainx.api.composition import load_org_read_model, revenue_risk_payload
from retainx.api.deps import CurrentContext, get_container
from retainx.app.container import Container
from retainx.core.exceptions import RetainXError

router = APIRouter(prefix="/revenue-at-risk", tags=["revenue-at-risk"])


def _with_model(container: Container, ctx: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """Attach the model that produced these predictions, for the page header."""
    from retainx.domain.enums import ModelType

    try:
        models = container.churn_service.list_models(ctx, ModelType.CHURN)
        production = next((m for m in models if m.is_production), None)
    except RetainXError:
        production = None
    payload["modelVersion"] = production.version if production else None
    payload["horizonDays"] = (production.horizon_days or 90) if production else 90
    return payload


def _with_history(container: Container, ctx: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """Attach the stored snapshot history as trend and month-over-month change.

    Both stay empty/zero when the org has only ever computed one snapshot —
    an honest "no history yet" rather than a fabricated series.
    """
    try:
        trend = container.revenue_risk_service.get_trend(ctx, window_days=365)
    except RetainXError:
        trend = []

    points = [
        {
            "period": point.computed_at.strftime("%b"),
            "arrAtRisk": round(float(point.arr_at_risk)),
            "arrProtected": 0,
        }
        for point in reversed(list(trend))
    ]
    payload["trend"] = points

    if len(points) >= 2:
        previous = points[-2]["arrAtRisk"]
        current = payload["arrAtRisk"]
        if previous:
            payload["changeVsPrevious"] = (current - previous) / previous
            payload["waterfall"] = [
                {"label": "Previous snapshot", "amount": previous, "kind": "opening"},
                {
                    "label": "Net movement",
                    "amount": current - previous,
                    "kind": "increase" if current >= previous else "decrease",
                },
                {"label": "Current", "amount": current, "kind": "closing"},
            ]
    return payload


@router.get("/latest")
def latest(ctx: CurrentContext, container: Container = Depends(get_container)) -> dict[str, Any]:
    model = load_org_read_model(container, ctx)
    stored = container.revenue_risk_service.get_latest(ctx)
    payload = revenue_risk_payload(model, stored.computed_at if stored else None)
    return _with_model(container, ctx, _with_history(container, ctx, payload))


@router.post("/compute")
def compute(ctx: CurrentContext, container: Container = Depends(get_container)) -> dict[str, Any]:
    snapshot = container.revenue_risk_service.compute_snapshot(ctx)
    model = load_org_read_model(container, ctx)
    payload = revenue_risk_payload(model, snapshot.computed_at)
    return _with_model(container, ctx, _with_history(container, ctx, payload))


@router.get("/drill")
def drill(
    ctx: CurrentContext,
    dimension: str,
    key: str,
    secondary: str | None = None,
    container: Container = Depends(get_container),
) -> list[dict[str, Any]]:
    model = load_org_read_model(container, ctx)
    out: list[dict[str, Any]] = []

    for row in model.rows:
        if row["status"] == "churned":
            continue
        if (row["churnProbability"] or 0) < 0.25:
            continue

        if dimension == "region":
            matches = row["region"] == key
        elif dimension == "product":
            matches = row["product"] == key
        elif dimension == "segment":
            matches = row["segment"] == key
        else:
            matches = row["riskBand"] == key
        if not matches:
            continue
        if secondary and row["product"] != secondary:
            continue

        out.append(row)

    out.sort(key=lambda r: r["arrAtRisk"] or 0, reverse=True)
    return out
