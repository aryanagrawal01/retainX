"""The Executive/Analyst dashboard aggregate and pipeline freshness."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from retainx.api.composition import load_org_read_model, revenue_risk_payload
from retainx.api.deps import CurrentContext, Facade, get_container
from retainx.app.container import Container
from retainx.core.exceptions import RetainXError
from retainx.features.feature_engineering.service import (
    DEFAULT_HORIZON_DAYS,
    DEFAULT_LOOKBACK_DAYS,
    DEFAULT_STRIDE_DAYS,
)

router = APIRouter(tags=["dashboard"])

_REASON_LABELS = {
    "usage_decline": "Declining product usage",
    "complaint_volume": "Support complaints",
    "late_payments": "Late or failed payments",
    "price_increase": "Price sensitivity",
    "low_engagement": "Low purchase engagement",
    "downgrade": "Recent downgrade",
}


def _freshness(container: Container, ctx: Any) -> dict[str, Any]:
    features_at = container.feature_service.latest_run_at(ctx)
    with container.unit_of_work() as uow:
        uow.bind_org(ctx.org_id)
        from retainx.infrastructure.repositories import SqlChurnPredictionRepository

        predicted_at = SqlChurnPredictionRepository(uow.session).latest_predicted_at(ctx.org_id)

    production = None
    try:
        from retainx.domain.enums import ModelType

        models = container.churn_service.list_models(ctx, ModelType.CHURN)
        production = next((m for m in models if m.is_production), None)
    except RetainXError:
        production = None

    return {
        "dataImportedAt": features_at.isoformat() if features_at else None,
        "featuresComputedAt": features_at.isoformat() if features_at else None,
        "predictionsGeneratedAt": predicted_at.isoformat() if predicted_at else None,
        "modelVersion": production.version if production else 0,
        "featureSetVersion": production.feature_set_version if production else "fs_v1",
    }


@router.get("/pipeline/freshness")
def freshness(ctx: CurrentContext, container: Container = Depends(get_container)) -> dict[str, Any]:
    return _freshness(container, ctx)


@router.post("/features/compute")
def compute_features(ctx: CurrentContext, facade: Facade) -> dict[str, Any]:
    result = facade.compute_features(ctx)
    return {"customersProcessed": result.customers_processed}


class BackfillBody(BaseModel):
    """All optional; defaults are the churn trainer's 90-day horizon and a
    30-day stride so consecutive label windows overlap."""

    horizonDays: int = DEFAULT_HORIZON_DAYS
    strideDays: int = DEFAULT_STRIDE_DAYS
    lookbackDays: int = DEFAULT_LOOKBACK_DAYS


@router.post("/features/backfill")
def backfill_features(body: BackfillBody, ctx: CurrentContext, facade: Facade) -> dict[str, Any]:
    """Populate historical feature snapshots so churn training has labelled
    rows. Deliberately separate from /features/compute."""
    result = facade.backfill_training_snapshots(
        ctx,
        horizon_days=body.horizonDays,
        stride_days=body.strideDays,
        lookback_days=body.lookbackDays,
    )
    return {
        "featureSetVersion": result.feature_set_version,
        "horizonDays": result.horizon_days,
        "strideDays": result.stride_days,
        "cutoffCount": result.cutoff_count,
        "snapshotsWritten": result.snapshots_written,
        "snapshotsSkipped": result.snapshots_skipped,
        "oldestCutoff": result.cutoffs[0].cutoff.isoformat() if result.cutoffs else None,
        "newestCutoff": result.cutoffs[-1].cutoff.isoformat() if result.cutoffs else None,
    }


@router.get("/dashboard/executive")
def executive(ctx: CurrentContext, container: Container = Depends(get_container)) -> dict[str, Any]:
    model = load_org_read_model(container, ctx)

    snapshot_at = None
    try:
        stored = container.revenue_risk_service.get_latest(ctx)
        snapshot_at = stored.computed_at if stored else None
    except RetainXError:
        snapshot_at = None

    revenue_risk = revenue_risk_payload(model, snapshot_at)
    # Headline exposure counts every scored customer, matching the stored
    # snapshot; the customer-count KPIs still split active from churned.
    scored = [r for r in model.rows if r["churnProbability"] is not None]
    active = [r for r in model.rows if r["status"] != "churned"]
    churned = len(model.rows) - len(active)

    high_critical = sum(
        b["customers"] for b in revenue_risk["bands"] if b["band"] in ("high", "critical")
    )

    # The reason-code -> action affinity map is a pure function, so the
    # recommended action can be labelled without a query per customer.
    action_names = _action_names(container, ctx)

    # Top opportunities: ranked by money recoverable, not probability alone.
    opportunities = []
    for row in scored:
        probability = row["churnProbability"]
        if probability is None or probability < 0.25:
            continue
        reason_codes = model.predictions.get(row["id"], {}).get("reasonCodes", [])
        reason_code = reason_codes[0] if reason_codes else None
        opportunities.append(
            {
                "customerId": row["id"],
                "customerName": row["name"],
                "externalCustomerId": row["externalCustomerId"],
                "segment": row["segment"],
                "mrr": row["mrr"],
                "churnProbability": probability,
                "riskBand": row["riskBand"],
                "primaryDriver": _REASON_LABELS.get(reason_code or "", "Not attributed"),
                "recommendedAction": _suggested_action(reason_codes, action_names),
                "arrAtStake": row["arrAtRisk"] or 0,
            }
        )
    opportunities.sort(key=lambda r: r["arrAtStake"], reverse=True)

    # Driver mix across at-risk accounts.
    driver_counts: dict[str, int] = {}
    for row in scored:
        if (row["churnProbability"] or 0) < 0.25:
            continue
        for code in model.predictions.get(row["id"], {}).get("reasonCodes", [])[:1]:
            driver_counts[code] = driver_counts.get(code, 0) + 1
    total_drivers = sum(driver_counts.values()) or 1
    driver_rows: list[dict[str, Any]] = [
        {
            "reasonCode": code,
            "label": _REASON_LABELS.get(code, code),
            "customerCount": n,
            "share": n / total_drivers,
        }
        for code, n in driver_counts.items()
    ]
    drivers = sorted(driver_rows, key=lambda d: int(d["customerCount"]), reverse=True)

    impact = _campaign_impact(container, ctx)

    return {
        "freshness": _freshness(container, ctx),
        "kpis": {
            "totalCustomers": len(model.rows),
            "activeCustomers": len(active),
            "churnedCustomers": churned,
            "customersAtRisk": revenue_risk["customersAtRisk"],
            "highAndCritical": high_critical,
            "arrAtRisk": revenue_risk["arrAtRisk"],
            "shareOfArr": revenue_risk["shareOfArr"],
            "arrAtRiskChange": revenue_risk["changeVsPrevious"],
            "revenueProtected": impact["revenueProtected"],
            "revenueProtectedChange": 0.0,
        },
        "revenueRisk": revenue_risk,
        "opportunities": opportunities[:8],
        "impact": impact,
        "drivers": drivers,
    }


def _action_names(container: Container, ctx: Any) -> dict[str, str]:
    """action_code -> display name, read once from the org's action catalog."""
    from retainx.infrastructure.repositories import SqlActionCatalogRepository

    with container.unit_of_work() as uow:
        uow.bind_org(ctx.org_id)
        actions = SqlActionCatalogRepository(uow.session).list_active(ctx.org_id)
        return {a.code: a.name for a in actions}


def _suggested_action(reason_codes: list[str], action_names: dict[str, str]) -> str | None:
    """The catalog action the engine most often pairs with these reasons."""
    from retainx.features.recommendations.affinity import candidate_action_codes

    for code in candidate_action_codes(reason_codes):
        if code in action_names:
            return action_names[code]
    return None


def _campaign_impact(container: Container, ctx: Any) -> dict[str, Any]:
    """Closed-loop outcomes across completed and active campaigns."""
    from retainx.core.pagination import PageRequest

    try:
        page = container.campaign_service.list_campaigns(ctx, PageRequest(page=1, page_size=200))
    except RetainXError:
        return _empty_impact()

    completed = 0
    contacted = retained = churned = 0
    saved = cost = 0.0
    for campaign in page.items:
        try:
            perf = container.campaign_service.get_performance(ctx, campaign.id)
        except RetainXError:
            continue
        if campaign.status.value == "completed":
            completed += 1
        contacted += perf.contacted_count
        retained += perf.retained_count
        churned += perf.churned_count
        saved += float(perf.realized_revenue_saved)
        cost += float(perf.realized_cost)

    return {
        "campaignsCompleted": completed,
        "customersContacted": contacted,
        "customersRetained": retained,
        "customersChurned": churned,
        "revenueProtected": round(saved),
        "campaignCost": round(cost),
        "roi": ((saved - cost) / cost) if cost else 0.0,
    }


def _empty_impact() -> dict[str, Any]:
    return {
        "campaignsCompleted": 0,
        "customersContacted": 0,
        "customersRetained": 0,
        "customersChurned": 0,
        "revenueProtected": 0,
        "campaignCost": 0,
        "roi": 0.0,
    }
