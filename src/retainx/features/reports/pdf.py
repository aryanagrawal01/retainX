"""PDF rendering for the four v1.0 report types (FR-REP-01/02).

Pure functions over already-fetched DTOs — no I/O, no service calls — so
every report's content is fully unit-testable without a database. Every
number rendered here was fetched from another service's own read method by
``ReportService``; nothing is computed in this module.
"""

from __future__ import annotations

from datetime import datetime

from fpdf import FPDF

from retainx.features.campaigns.schemas import CampaignDTO, CampaignPerformanceDTO
from retainx.features.customers.schemas import Customer360DTO
from retainx.features.health.schemas import HealthDistributionDTO
from retainx.features.revenue_risk.schemas import RevenueRiskDTO
from retainx.features.root_cause.schemas import DriverAggregateDTO

_TITLE_SIZE = 16
_HEADING_SIZE = 12
_BODY_SIZE = 10


def _new_pdf(title: str, generated_at: datetime, data_as_of: datetime) -> FPDF:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", _TITLE_SIZE)
    pdf.cell(0, 10, title, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", _BODY_SIZE)
    pdf.cell(
        0,
        6,
        f"Generated {generated_at:%Y-%m-%d %H:%M UTC} | Data as of {data_as_of:%Y-%m-%d %H:%M UTC}",
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(4)
    return pdf


def _heading(pdf: FPDF, text: str) -> None:
    pdf.set_font("Helvetica", "B", _HEADING_SIZE)
    pdf.cell(0, 8, text, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", _BODY_SIZE)


def _line(pdf: FPDF, text: str) -> None:
    # fpdf2 quirk: a multi_cell(w=0, ...) call after another multi_cell can
    # miscompute "remaining width to the right margin" unless x is put back
    # at the left margin first — otherwise it raises
    # "Not enough horizontal space to render a single character".
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(0, 6, text)


def _revenue_risk_section(pdf: FPDF, revenue_risk: RevenueRiskDTO | None) -> None:
    _heading(pdf, "Revenue at Risk")
    if revenue_risk is None:
        _line(pdf, "No revenue-at-risk snapshot computed yet.")
        return
    _line(pdf, f"MRR at risk: ${revenue_risk.mrr_at_risk:,.2f}")
    _line(pdf, f"ARR at risk: ${revenue_risk.arr_at_risk:,.2f}")
    _line(pdf, f"Snapshot computed at: {revenue_risk.computed_at:%Y-%m-%d %H:%M UTC}")
    pdf.ln(2)


def _health_section(pdf: FPDF, distribution: HealthDistributionDTO) -> None:
    _heading(pdf, "Customer Health Distribution")
    if distribution.total == 0:
        _line(pdf, "No health scores computed yet.")
        return
    for band, count in sorted(distribution.by_band.items()):
        _line(pdf, f"{band}: {count} ({count / distribution.total:.0%})")
    pdf.ln(2)


def _drivers_section(pdf: FPDF, drivers: list[DriverAggregateDTO]) -> None:
    _heading(pdf, "Top Churn Drivers")
    if not drivers:
        _line(pdf, "No churn drivers identified yet.")
        return
    for driver in drivers[:10]:
        _line(pdf, f"{driver.label}: {driver.customer_count} customers ({driver.share:.0%})")
    pdf.ln(2)


def _campaign_summary_section(
    pdf: FPDF, campaigns: list[tuple[CampaignDTO, CampaignPerformanceDTO]]
) -> None:
    _heading(pdf, "Campaign Performance")
    if not campaigns:
        _line(pdf, "No campaigns to report.")
        return
    for campaign, perf in campaigns:
        roi = f"{perf.realized_roi:.0%}" if perf.realized_roi is not None else "n/a"
        _line(
            pdf,
            f"{campaign.name} ({campaign.status.value}): {perf.retained_count} retained, "
            f"{perf.churned_count} churned, ${perf.realized_revenue_saved:,.2f} saved, ROI {roi}",
        )
    pdf.ln(2)


def build_executive_report(
    *,
    org_name: str,
    generated_at: datetime,
    data_as_of: datetime,
    revenue_risk: RevenueRiskDTO | None,
    health_distribution: HealthDistributionDTO,
    drivers: list[DriverAggregateDTO],
    campaigns: list[tuple[CampaignDTO, CampaignPerformanceDTO]],
) -> bytes:
    pdf = _new_pdf(f"{org_name} - Executive Summary", generated_at, data_as_of)
    _revenue_risk_section(pdf, revenue_risk)
    _health_section(pdf, health_distribution)
    _drivers_section(pdf, drivers)
    _campaign_summary_section(pdf, campaigns)
    return bytes(pdf.output())


def build_board_report(
    *,
    org_name: str,
    generated_at: datetime,
    data_as_of: datetime,
    revenue_risk: RevenueRiskDTO | None,
    revenue_trend: list[RevenueRiskDTO],
    health_distribution: HealthDistributionDTO,
    drivers: list[DriverAggregateDTO],
    campaigns: list[tuple[CampaignDTO, CampaignPerformanceDTO]],
) -> bytes:
    pdf = _new_pdf(f"{org_name} - Board Report", generated_at, data_as_of)
    _revenue_risk_section(pdf, revenue_risk)
    _heading(pdf, "Revenue-at-Risk Trend")
    if revenue_trend:
        for point in revenue_trend:
            _line(pdf, f"{point.computed_at:%Y-%m-%d}: ${point.mrr_at_risk:,.2f} MRR at risk")
    else:
        _line(pdf, "Not enough history yet.")
    pdf.ln(2)
    _health_section(pdf, health_distribution)
    _drivers_section(pdf, drivers)
    _campaign_summary_section(pdf, campaigns)
    return bytes(pdf.output())


def build_campaign_report(
    *,
    generated_at: datetime,
    data_as_of: datetime,
    campaign: CampaignDTO,
    performance: CampaignPerformanceDTO,
) -> bytes:
    pdf = _new_pdf(f"Campaign Report - {campaign.name}", generated_at, data_as_of)
    _heading(pdf, "Campaign")
    _line(pdf, f"Status: {campaign.status.value}")
    _line(pdf, f"Action: {campaign.action_name}")
    _line(pdf, f"Budget: ${campaign.budget:,.2f} (${campaign.cost_per_customer:,.2f}/customer)")
    _line(pdf, f"Members: {campaign.member_count}")
    pdf.ln(2)
    _heading(pdf, "Realized Performance")
    _line(pdf, f"Contacted: {performance.contacted_count}")
    _line(pdf, f"Retained: {performance.retained_count}")
    _line(pdf, f"Churned: {performance.churned_count}")
    _line(pdf, f"Pending: {performance.pending_count}")
    if performance.retention_lift is not None:
        _line(pdf, f"Retention lift: {performance.retention_lift:+.1%}")
    _line(pdf, f"Revenue saved: ${performance.realized_revenue_saved:,.2f}")
    _line(pdf, f"Realized cost: ${performance.realized_cost:,.2f}")
    if performance.realized_roi is not None:
        _line(pdf, f"Realized ROI: {performance.realized_roi:+.1%}")
    return bytes(pdf.output())


def build_customer_report(
    *,
    generated_at: datetime,
    data_as_of: datetime,
    view: Customer360DTO,
) -> bytes:
    pdf = _new_pdf(f"Customer Report - {view.profile.name}", generated_at, data_as_of)
    _heading(pdf, "Profile")
    _line(pdf, f"External ID: {view.profile.external_customer_id}")
    _line(pdf, f"Status: {view.profile.status.value}")
    _line(pdf, f"MRR: ${view.profile.mrr:,.2f}")
    _line(pdf, f"Region / Product: {view.profile.region or '-'} / {view.profile.product or '-'}")
    pdf.ln(2)

    _heading(pdf, "Churn Risk")
    if view.latest_prediction is not None:
        _line(pdf, f"Probability: {view.latest_prediction.probability:.0%}")
        _line(pdf, f"Risk band: {view.latest_prediction.risk_band.value}")
        if view.root_cause is not None and view.root_cause.causes:
            _line(pdf, "Top drivers: " + ", ".join(c.label for c in view.root_cause.causes))
    else:
        _line(pdf, "No churn prediction yet.")
    pdf.ln(2)

    _heading(pdf, "Lifetime Value")
    if view.latest_clv is not None:
        _line(pdf, f"12-month revenue: ${view.latest_clv.expected_revenue_12m:,.2f}")
        _line(pdf, f"Retention value: ${view.latest_clv.retention_value:,.2f}")
    else:
        _line(pdf, "No CLV estimate yet.")
    pdf.ln(2)

    _heading(pdf, "Recommendations")
    if view.recommendations:
        for rec in view.recommendations:
            _line(pdf, f"#{rec.rank} {rec.action_name} ({rec.status.value})")
    else:
        _line(pdf, "No recommendations yet.")
    pdf.ln(2)

    _heading(pdf, "Campaign History")
    if view.campaign_history:
        for entry in view.campaign_history:
            _line(
                pdf, f"{entry.campaign_name} ({entry.campaign_status.value}): {entry.outcome.value}"
            )
    else:
        _line(pdf, "Never enrolled in a campaign.")
    return bytes(pdf.output())
