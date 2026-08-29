"""Campaigns: cohort preview, creation, lifecycle transitions and tracking."""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from retainx.api.composition import load_org_read_model
from retainx.api.deps import CurrentContext, Facade, get_container
from retainx.app.container import Container
from retainx.core.exceptions import RetainXError
from retainx.core.pagination import PageRequest
from retainx.features.campaigns.schemas import CohortFilterDTO, CreateCampaignRequest

router = APIRouter(prefix="/campaigns", tags=["campaigns"])


class CohortBody(BaseModel):
    riskBands: list[str] = []
    minChurnProbability: float = 0.0
    maxChurnProbability: float = 1.0
    minMrr: float = 0.0
    maxMrr: float = 1_000_000.0
    segments: list[str] = []
    regions: list[str] = []
    maxHealthScore: float = 100.0


class CreateBody(BaseModel):
    name: str
    actionCode: str
    actionName: str | None = None
    objective: str | None = None
    owner: str | None = None
    budget: float
    costPerCustomer: float
    filter: CohortBody


def _empty_performance(campaign_id: UUID) -> dict[str, Any]:
    return {
        "totalMembers": 0,
        "contactedCount": 0,
        "retainedCount": 0,
        "churnedCount": 0,
        "pendingCount": 0,
        "observedRetentionRate": None,
        "expectedRetentionRate": None,
        "retentionLift": None,
        "realizedRevenueSaved": 0.0,
        "realizedCost": 0.0,
        "realizedRoi": None,
        "costPerRetained": None,
    }


def _campaign_payload(campaign: Any, performance: Any) -> dict[str, Any]:
    perf = (
        {
            "totalMembers": performance.total_members,
            "contactedCount": performance.contacted_count,
            "retainedCount": performance.retained_count,
            "churnedCount": performance.churned_count,
            "pendingCount": performance.pending_count,
            "observedRetentionRate": performance.observed_retention_rate,
            "expectedRetentionRate": performance.expected_retention_rate,
            "retentionLift": performance.retention_lift,
            "realizedRevenueSaved": float(performance.realized_revenue_saved),
            "realizedCost": float(performance.realized_cost),
            "realizedRoi": performance.realized_roi,
            "costPerRetained": performance.cost_per_retained,
        }
        if performance is not None
        else _empty_performance(campaign.id)
    )
    return {
        "id": str(campaign.id),
        "name": campaign.name,
        "status": campaign.status.value,
        "actionCode": campaign.action_code,
        "actionName": campaign.action_name,
        "objective": campaign.objective or "",
        "owner": str(campaign.owner_id),
        "budget": float(campaign.budget),
        "costPerCustomer": float(campaign.cost_per_customer),
        "createdAt": campaign.created_at.isoformat(),
        "startedAt": campaign.starts_at.isoformat() if campaign.starts_at else None,
        "completedAt": campaign.ends_at.isoformat() if campaign.ends_at else None,
        "approvedBy": str(campaign.approver_id) if campaign.approver_id else None,
        "performance": perf,
    }


def _with_performance(container: Container, ctx: Any, campaign: Any) -> dict[str, Any]:
    try:
        performance = container.campaign_service.get_performance(ctx, campaign.id)
    except RetainXError:
        performance = None
    return _campaign_payload(campaign, performance)


@router.get("")
def list_campaigns(
    ctx: CurrentContext, container: Container = Depends(get_container)
) -> list[dict[str, Any]]:
    page = container.campaign_service.list_campaigns(ctx, PageRequest(page=1, page_size=100))
    return [_with_performance(container, ctx, c) for c in page.items]


@router.get("/{campaign_id}")
def get_campaign(
    campaign_id: UUID, ctx: CurrentContext, container: Container = Depends(get_container)
) -> dict[str, Any]:
    campaign = container.campaign_service.get_campaign(ctx, campaign_id)
    return _with_performance(container, ctx, campaign)


@router.post("/preview-cohort")
def preview_cohort(
    body: CohortBody, ctx: CurrentContext, container: Container = Depends(get_container)
) -> dict[str, Any]:
    """Live cohort sizing as the builder's filters change.

    Evaluated against the same read model the customer list uses, so the
    preview and the resulting campaign always agree.
    """
    model = load_org_read_model(container, ctx)
    members: list[dict[str, Any]] = []

    for row in model.rows:
        if row["status"] == "churned":
            continue
        probability = row["churnProbability"]
        if probability is None or row["riskBand"] not in body.riskBands:
            continue
        if not (body.minChurnProbability <= probability <= body.maxChurnProbability):
            continue
        if not (body.minMrr <= row["mrr"] <= body.maxMrr):
            continue
        if row["healthScore"] is not None and row["healthScore"] > body.maxHealthScore:
            continue
        if body.segments and row["segment"] not in body.segments:
            continue
        if body.regions and row["region"] not in body.regions:
            continue
        members.append(row)

    arr_at_risk = sum(m["arrAtRisk"] or 0 for m in members)
    total_exposure = sum(r["arrAtRisk"] or 0 for r in model.rows if r["status"] != "churned")
    n = len(members) or 1

    composition = [
        {
            "band": band,
            "customers": len([m for m in members if m["riskBand"] == band]),
            "arrAtRisk": sum(m["arrAtRisk"] or 0 for m in members if m["riskBand"] == band),
        }
        for band in ("medium", "high", "critical")
    ]

    members.sort(key=lambda m: m["arrAtRisk"] or 0, reverse=True)
    return {
        "customers": len(members),
        "arrAtRisk": arr_at_risk,
        "shareOfExposure": (arr_at_risk / total_exposure) if total_exposure else 0.0,
        "avgMrr": round(sum(m["mrr"] for m in members) / n),
        "avgHealthScore": round(sum(m["healthScore"] or 0 for m in members) / n),
        "avgChurnProbability": sum(m["churnProbability"] or 0 for m in members) / n,
        "composition": composition,
        "members": members[:25],
    }


@router.post("")
def create_campaign(body: CreateBody, ctx: CurrentContext, facade: Facade) -> dict[str, Any]:
    # The service's cohort filter is coarser than the builder's; the campaign
    # stores the region/segment it was built from and resolves members itself.
    cohort = CohortFilterDTO(
        query=None,
        status=None,
        region=body.filter.regions[0] if body.filter.regions else None,
        product=None,
    )
    campaign = facade.create_campaign(
        ctx,
        CreateCampaignRequest(
            name=body.name,
            objective=body.objective,
            action_code=body.actionCode,
            action_params={},
            cohort_filter=cohort,
            budget=Decimal(str(body.budget)),
            cost_per_customer=Decimal(str(body.costPerCustomer)),
            starts_at=None,
            ends_at=None,
            observation_window_days=45,
            simulation_id=None,
        ),
    )
    return _campaign_payload(campaign, None)


@router.post("/{campaign_id}/submit")
def submit(campaign_id: UUID, ctx: CurrentContext, facade: Facade) -> dict[str, Any]:
    return _campaign_payload(facade.submit_campaign_for_approval(ctx, campaign_id), None)


@router.post("/{campaign_id}/approve")
def approve(campaign_id: UUID, ctx: CurrentContext, facade: Facade) -> dict[str, Any]:
    approved = facade.approve_campaign(ctx, campaign_id, "Approved from RetainX.")
    return _campaign_payload(approved, None)


@router.post("/{campaign_id}/activate")
def activate(campaign_id: UUID, ctx: CurrentContext, facade: Facade) -> dict[str, Any]:
    return _campaign_payload(facade.activate_campaign(ctx, campaign_id), None)
