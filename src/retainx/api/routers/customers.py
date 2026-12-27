"""Customer list, facets, and the Customer 360 aggregate."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from retainx.api.composition import load_org_read_model
from retainx.api.deps import CurrentContext, Facade, get_container
from retainx.api.serialization import camelize
from retainx.app.container import Container
from retainx.core.auth_context import AuthContext
from retainx.core.exceptions import NotFoundError

router = APIRouter(prefix="/customers", tags=["customers"])

_PILLAR_ORDER = [
    "product_usage",
    "engagement",
    "rfm",
    "purchase_behavior",
    "nps",
    "support_interactions",
    "tenure",
    "payment_history",
    "refunds",
]
_PILLAR_WEIGHTS = {
    "product_usage": 1.5,
    "engagement": 1.5,
    "rfm": 1.0,
    "purchase_behavior": 1.0,
    "nps": 1.0,
    "support_interactions": 1.0,
    "payment_history": 1.0,
    "refunds": 0.5,
    "tenure": 0.5,
}


@router.get("")
def list_customers(
    ctx: CurrentContext,
    container: Container = Depends(get_container),
    query: str | None = None,
    riskBands: str | None = None,
    regions: str | None = None,
    products: str | None = None,
    segments: str | None = None,
    status: str | None = None,
    page: int = 1,
    pageSize: int = Query(default=25, le=500),
    sortBy: str | None = None,
    sortDir: str = "desc",
) -> dict[str, Any]:
    model = load_org_read_model(container, ctx)
    rows = list(model.rows)

    def csv(value: str | None) -> list[str]:
        return [v for v in (value or "").split(",") if v]

    if query:
        needle = query.lower()
        rows = [
            r
            for r in rows
            if needle in r["name"].lower()
            or needle in r["externalCustomerId"].lower()
            or needle in (r["email"] or "").lower()
        ]
    for field, raw in (
        ("riskBand", riskBands),
        ("region", regions),
        ("product", products),
        ("segment", segments),
    ):
        wanted = csv(raw)
        if wanted:
            rows = [r for r in rows if r[field] in wanted]
    if status:
        rows = [r for r in rows if r["status"] == status]

    if sortBy:
        rows.sort(
            key=lambda r: (r.get(sortBy) is None, r.get(sortBy)),
            reverse=sortDir != "asc",
        )

    total = len(rows)
    start = (page - 1) * pageSize
    return {
        "items": rows[start : start + pageSize],
        "total": total,
        "page": page,
        "pageSize": pageSize,
    }


@router.get("/facets")
def facets(
    ctx: CurrentContext,
    container: Container = Depends(get_container),
) -> dict[str, list[str]]:
    model = load_org_read_model(container, ctx)
    return {
        "regions": sorted({r["region"] for r in model.rows if r["region"]}),
        "products": sorted({r["product"] for r in model.rows if r["product"]}),
        "segments": sorted({r["segment"] for r in model.rows if r["segment"]}),
    }


@router.get("/{customer_id}")
def customer_360(
    customer_id: UUID,
    ctx: CurrentContext,
    facade: Facade,
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """The Customer 360 aggregate the detail screen renders in one call."""
    view = container.customer_service.get_customer_360(ctx, customer_id)
    profile = view.profile

    # A customer scored for churn may still have no health score yet; that is a
    # normal state, not an error, so it renders as "—" rather than a 404.
    try:
        health = container.health_service.get_customer_health(ctx, customer_id)
    except NotFoundError:
        health = None
    segments = _segment_names(container, ctx, customer_id)

    prediction = view.latest_prediction
    probability = float(prediction.probability) if prediction else None
    mrr = float(profile.mrr)

    return {
        "profile": {
            **camelize(profile),
            "mrr": mrr,
            "segment": segments.get("rfm"),
            "healthScore": round(float(health.score)) if health else None,
            "churnProbability": probability,
            "riskBand": prediction.risk_band.value if prediction else None,
            "arrAtRisk": round(mrr * 12 * probability) if probability is not None else None,
            "clv": (
                round(float(view.latest_clv.expected_revenue_12m)) if view.latest_clv else None
            ),
            "lastActivityAt": (view.timeline[0].occurred_at.isoformat() if view.timeline else None),
            "recommendedAction": (
                view.recommendations[0].action_name if view.recommendations else None
            ),
        },
        "healthScore": round(float(health.score)) if health else None,
        "healthBand": health.band.value if health else None,
        "healthTrend": camelize(view.health_trend),
        "pillars": _pillars(health.pillar_breakdown if health else {}),
        "latestPrediction": camelize(prediction) if prediction else None,
        "rootCauses": _root_causes(view.root_cause),
        "latestClv": camelize(view.latest_clv) if view.latest_clv else None,
        "timeline": [_timeline_entry(e) for e in view.timeline],
        "recommendations": [
            _recommendation(r, profile, prediction, health) for r in view.recommendations
        ],
        "campaignHistory": [
            {
                **camelize(entry),
                "action": entry.campaign_name,
            }
            for entry in view.campaign_history
        ],
    }


def _segment_names(container: Container, ctx: AuthContext, customer_id: UUID) -> dict[str, str]:
    """One segment name per scheme, keyed by scheme value."""
    try:
        dto = container.segmentation_service.get_customer_segments(ctx, customer_id)
    except NotFoundError:
        return {}
    return {segment.scheme.value: segment.name for segment in dto.segments}


def _pillars(breakdown: dict[str, float]) -> list[dict[str, Any]]:
    return [
        {
            "pillar": key,
            "label": key,
            "score": round(float(breakdown.get(key, 0.0))),
            "weight": _PILLAR_WEIGHTS.get(key, 1.0),
        }
        for key in _PILLAR_ORDER
        if key in breakdown
    ]


def _root_causes(root_cause: Any) -> list[dict[str, Any]]:
    if root_cause is None:
        return []
    drivers = {d.feature: d for d in root_cause.drivers}
    out = []
    for cause in root_cause.causes:
        driver = drivers.get(cause.top_feature)
        detail = (
            f"{cause.top_feature} contributed {cause.contribution:+.2f} to this customer's score."
            if driver is None
            else f"{cause.top_feature} = {driver.value:,.1f}, contributing "
            f"{driver.contribution:+.2f} toward churn."
        )
        out.append(
            {
                "reasonCode": cause.reason_code,
                "label": cause.label,
                "topFeature": cause.top_feature,
                "contribution": float(cause.contribution),
                "detail": detail,
            }
        )
    return out


def _timeline_entry(entry: Any) -> dict[str, Any]:
    detail = entry.detail
    if isinstance(detail, dict):
        detail = " · ".join(f"{k.replace('_', ' ')}: {v}" for k, v in detail.items()) or "—"
    return {
        "kind": entry.kind,
        "occurredAt": entry.occurred_at.isoformat(),
        "summary": entry.summary,
        "detail": detail,
    }


def _recommendation(rec: Any, profile: Any, prediction: Any, health: Any) -> dict[str, Any]:
    mrr = float(profile.mrr)
    probability = float(prediction.probability) if prediction else 0.0
    return {
        "id": str(rec.id),
        "customerId": str(rec.customer_id),
        "customerName": profile.name,
        "externalCustomerId": profile.external_customer_id,
        "segment": None,
        "actionCode": rec.action_code,
        "actionName": rec.action_name,
        "rationale": rec.rationale,
        "status": rec.status.value,
        "riskBand": prediction.risk_band.value if prediction else "low",
        "churnProbability": probability,
        "mrr": mrr,
        "arrAtRisk": round(mrr * 12 * probability),
        "healthScore": round(float(health.score)) if health else None,
        "drivers": [],
        "evidence": rec.rationale,
        "expectedRecovery": round(float(rec.expected_value_saved)),
        "estimatedCost": float(rec.estimated_cost),
        "historicLift": float(rec.success_probability),
        "generatedAt": rec.generated_at.isoformat(),
    }
