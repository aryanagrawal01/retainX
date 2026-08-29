"""Read-side composition for the browser client.

Screens need joins the service DTOs do not carry — a customer row with its
health, churn risk and CLV attached; a revenue-risk snapshot broken out by band
and dimension. Rather than issue one service call per row (which is ruinous
over a network), these helpers open a single unit of work and use the
repositories' existing bulk reads.

Everything is materialised into plain dicts *inside* the unit of work. ORM
entities are detached once the session closes, so letting them escape would
raise ``DetachedInstanceError`` on the first attribute access downstream.

No business rule lives here. Every read is scoped to ``ctx.org_id`` with the
tenant GUC bound, exactly as the services do it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from retainx.app.container import Container
from retainx.core.auth_context import AuthContext
from retainx.core.pagination import PageRequest
from retainx.domain.entities import Customer
from retainx.domain.enums import SegmentScheme
from retainx.domain.read_models import CustomerFilter
from retainx.infrastructure.repositories import (
    SqlChurnPredictionRepository,
    SqlClvPredictionRepository,
    SqlCustomerRepository,
    SqlHealthScoreRepository,
    SqlSegmentMembershipRepository,
)

# Reason code -> the label the product shows for it, mirroring the backend's
# root-cause taxonomy.
REASON_LABELS: dict[str, str] = {
    "usage_decline": "Declining product usage",
    "complaint_volume": "Support complaints",
    "late_payments": "Late or failed payments",
    "price_increase": "Price sensitivity",
    "low_engagement": "Low purchase engagement",
    "downgrade": "Recent downgrade",
}

# PageRequest caps page_size at 200, so the org-wide read model is assembled by
# walking pages rather than asking for one oversized page.
_PAGE_SIZE = 200


@dataclass(frozen=True)
class OrgReadModel:
    """Every customer as a client-shaped row, plus the raw signals behind it."""

    rows: list[dict[str, Any]]
    #: customer_id -> {probability, riskBand, reasonCodes, predictedAt}
    predictions: dict[str, dict[str, Any]]

    def by_id(self, customer_id: str) -> dict[str, Any] | None:
        return next((r for r in self.rows if r["id"] == customer_id), None)


def load_org_read_model(container: Container, ctx: AuthContext) -> OrgReadModel:
    with container.unit_of_work() as uow:
        uow.bind_org(ctx.org_id)
        session = uow.session
        org_id = ctx.org_id

        customer_repo = SqlCustomerRepository(session)
        customers: list[Customer] = []
        page = 1
        while True:
            result = customer_repo.search(
                org_id, CustomerFilter(), PageRequest(page=page, page_size=_PAGE_SIZE)
            )
            customers.extend(result.items)
            if len(customers) >= result.total or not result.items:
                break
            page += 1

        predictions = {
            p.customer_id: p
            for p in SqlChurnPredictionRepository(session).latest_per_customer(org_id)
        }
        health = {
            h.customer_id: h for h in SqlHealthScoreRepository(session).latest_per_customer(org_id)
        }
        clv = {
            c.customer_id: c
            for c in SqlClvPredictionRepository(session).latest_per_customer(org_id)
        }
        segments = dict(
            SqlSegmentMembershipRepository(session).customer_segment_map(org_id, SegmentScheme.RFM)
        )

        # Materialise while the session is still open.
        rows: list[dict[str, Any]] = []
        raw_predictions: dict[str, dict[str, Any]] = {}

        for customer in customers:
            prediction = predictions.get(customer.id)
            score = health.get(customer.id)
            value = clv.get(customer.id)
            mrr = float(customer.mrr)
            probability = float(prediction.probability) if prediction else None
            reason_codes = list(prediction.reason_codes or []) if prediction else []
            customer_id = str(customer.id)

            if prediction is not None:
                raw_predictions[customer_id] = {
                    "probability": probability,
                    "riskBand": prediction.risk_band.value,
                    "reasonCodes": reason_codes,
                    "predictedAt": prediction.predicted_at.isoformat(),
                }

            rows.append(
                {
                    "id": customer_id,
                    "externalCustomerId": customer.external_customer_id,
                    "name": customer.name,
                    "email": customer.email,
                    "region": customer.region,
                    "product": customer.product,
                    "plan": customer.plan,
                    "mrr": mrr,
                    "status": customer.status.value,
                    "segment": segments.get(customer.id),
                    "healthScore": round(float(score.score)) if score else None,
                    "churnProbability": probability,
                    "riskBand": prediction.risk_band.value if prediction else None,
                    "arrAtRisk": (
                        round(mrr * 12 * probability) if probability is not None else None
                    ),
                    "clv": round(float(value.expected_revenue_12m)) if value else None,
                    "lastActivityAt": (prediction.predicted_at.isoformat() if prediction else None),
                    "recommendedAction": (
                        REASON_LABELS.get(reason_codes[0], reason_codes[0])
                        if reason_codes
                        else None
                    ),
                }
            )

        return OrgReadModel(rows=rows, predictions=raw_predictions)


# --- Revenue at risk --------------------------------------------------------


def revenue_risk_payload(model: OrgReadModel, computed_at: datetime | None) -> dict[str, Any]:
    """Compose the snapshot the Revenue at Risk and dashboard screens read.

    Derived from the same per-customer predictions the stored snapshot is built
    from, so the breakdowns always reconcile with the customer table.
    """
    # Population matches RevenueRiskService._compute exactly: every customer
    # carrying a churn prediction, regardless of status. Narrowing this to
    # active customers only would make these breakdowns disagree with the
    # stored snapshot the Copilot quotes — one number, one definition.
    active = [r for r in model.rows if r["churnProbability"] is not None]

    def exposure(row: dict[str, Any]) -> float:
        probability = row["churnProbability"]
        return row["mrr"] * probability if probability is not None else 0.0

    mrr_at_risk = sum(exposure(r) for r in active)
    total_mrr = sum(r["mrr"] for r in active)

    bands = []
    for band in ("low", "medium", "high", "critical"):
        matching = [r for r in active if r["riskBand"] == band]
        band_mrr = sum(exposure(r) for r in matching)
        bands.append(
            {
                "band": band,
                "customers": len(matching),
                "mrrAtRisk": round(band_mrr),
                "arrAtRisk": round(band_mrr * 12),
                "shareOfExposure": (band_mrr / mrr_at_risk) if mrr_at_risk else 0.0,
            }
        )

    def by_dimension(field: str) -> list[dict[str, Any]]:
        groups: dict[str, list[dict[str, Any]]] = {}
        for row in active:
            key = row.get(field) or ("Unsegmented" if field == "segment" else "Unknown")
            groups.setdefault(str(key), []).append(row)

        out = []
        for key, rows in groups.items():
            arr = sum(exposure(r) for r in rows) * 12
            by_band = {"low": 0.0, "medium": 0.0, "high": 0.0, "critical": 0.0}
            at_risk = 0
            for row in rows:
                band = row["riskBand"]
                if band is None:
                    continue
                by_band[band] += exposure(row) * 12
                if (row["churnProbability"] or 0) >= 0.25:
                    at_risk += 1
            out.append(
                {
                    "key": key,
                    "label": key,
                    "customers": at_risk,
                    "arrAtRisk": round(arr),
                    "share": (arr / (mrr_at_risk * 12)) if mrr_at_risk else 0.0,
                    "byBand": by_band,
                }
            )
        return sorted(out, key=lambda d: d["arrAtRisk"], reverse=True)

    customers_at_risk = sum(1 for r in active if (r["churnProbability"] or 0) >= 0.25)

    return {
        "computedAt": (computed_at or datetime.now(UTC)).isoformat(),
        "mrrAtRisk": round(mrr_at_risk),
        "arrAtRisk": round(mrr_at_risk * 12),
        "totalArr": round(total_mrr * 12),
        "shareOfArr": (mrr_at_risk / total_mrr) if total_mrr else 0.0,
        # Month-over-month movement needs a prior snapshot; the trend endpoint
        # fills these in when history exists, rather than inventing a number.
        "changeVsPrevious": 0.0,
        "customersAtRisk": customers_at_risk,
        "bands": bands,
        "byRegion": by_dimension("region"),
        "byProduct": by_dimension("product"),
        "bySegment": by_dimension("segment"),
        "trend": [],
        "waterfall": [],
    }


__all__ = ["OrgReadModel", "load_org_read_model", "revenue_risk_payload", "REASON_LABELS", "UUID"]
