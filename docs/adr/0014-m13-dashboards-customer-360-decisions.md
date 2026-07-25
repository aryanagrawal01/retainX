# ADR-0014: Milestone 13 dashboards and Customer 360 decisions

**Status:** Accepted
**Date:** 2026-07-25

## Context

Milestone 13 delivers the Executive Dashboard, Analyst Dashboard, and full
Customer 360 (FR-DASH-01..04, ARCHITECTURE.md section 3.17). Its own exit
criterion sets a hard constraint: "every displayed metric traceable to a
stored computation... no page shows unexplained numbers." That constraint
drove every decision below toward *composition over computation*.

## Decisions

1. **No new `DashboardService` exists, and none was needed.** Section 11.3's
   service method catalog lists `CustomerService.get_customer_360` explicitly
   but has no `ExecutiveDashboardService`/`AnalystDashboardService` entry —
   confirmed by grepping every `**...Service**` header in that section. The
   Executive and Analyst dashboards are pure UI compositions over methods
   milestones M5–M12 already built and gated (`get_latest_revenue_risk`,
   `get_revenue_risk_trend`, `get_prediction_summary`, `get_health_distribution`,
   `get_org_drivers`, `list_campaigns` + `get_campaign_performance`,
   `get_revenue_at_risk_queue`, `list_customers`, `get_segment_stats`,
   `list_models`, `get_data_profile`). This is what "traceable to a stored
   computation" means operationally: if a number can't be named as an
   existing facade method's return value, it doesn't belong on the
   dashboard in v1.0.

2. **`CustomerService.get_customer_360` assembles data via repositories
   directly, not by calling other services.** Every service in this
   codebase opens exactly one unit of work per use case (ADR-0011 decision
   1); calling `HealthService`/`ChurnScoringService`/`RecommendationService`
   etc. from inside `CustomerService` would each open a second, unrelated
   transaction. Instead `CustomerService` was given direct repository
   dependencies (health scores, churn predictions, CLV predictions, the new
   timeline repository, recommendations + action catalog, campaigns +
   campaign members) and reuses three now-public pure DTO-construction
   functions extracted from their owning services: `ChurnPredictionDTO.from_entity`
   and `ClvPredictionDTO.from_entity` (already public), plus two newly
   promoted ones — `root_cause_dto_from_prediction` (`root_cause/service.py`,
   was inlined in `get_customer_causes`) and `recommendation_to_dto`
   (`recommendations/service.py`, renamed from private `_to_dto`) — the same
   "promote a private DTO builder to a public pure function" move M12 made
   for `campaign_to_dto`/`build_campaign`.

3. **The event timeline is assembled at query time from the five existing
   event tables, not a new denormalized table.** `EventRepository` is
   deliberately insert-only (see its own docstring); a new
   `CustomerTimelineRepository.list_for_customer` queries all five tables
   filtered on their existing `(org_id, customer_id, time)` indexes, tags
   each row with a `kind` and a plain-language `summary`, merges, and sorts
   by `occurred_at` descending, truncated to `limit` (default 50). Cost is
   bounded by *that customer's* event count, not the org's total row count —
   verified directly by `test_customer_360_performance.py`, which seeds
   20,000 unrelated customers plus one customer with 500 events and stays
   well under the 3-second NFR-01 budget.

4. **Campaign history needed one new repository method,
   `CampaignMemberRepository.list_for_customer`** (M11 only had
   `list_for_campaign`, the inverse direction) — paired with
   `CampaignRepository.get` per member to attach the campaign's name/status,
   returned as a new `CampaignHistoryEntryDTO` rather than reusing
   `CampaignMemberDTO` (which has no campaign name/status field, since
   within a single campaign's member list that context is already implicit).

5. **Charts use Streamlit's built-in `st.line_chart`/`st.bar_chart`, not a
   new `plotly`/`altair` dependency.** ARCHITECTURE.md section 3.17 says
   "Plotly/Altair component library"; M5 and M9 already established the
   convention of using Streamlit's native chart primitives (themselves
   Vega-Lite-backed, the same rendering engine Altair wraps) for the health
   trend and revenue-risk trend charts. M13 continues that precedent for
   the Executive Dashboard's trend/distribution panels and the Customer
   360 health-trend chart rather than introducing a new charting dependency
   for marginal visual benefit — consistent with the project's general
   dependency minimalism (ADR-0008).

6. **The Analyst Dashboard's "drill-down tables with export" (FR-DASH-02)
   is a UI-layer CSV built from already-fetched rows via
   `st.download_button`, not a new export service/endpoint.** The cohort
   explorer already returns the full row set the table displays; serializing
   that same data to CSV client-side avoids a redundant service method whose
   only job would be reformatting data the UI already has in hand.

## Verification note

`ui/` is outside mypy's checked path (`pyproject.toml`'s `files = ["src"]`),
and this session has no browser-driving tool. Verification instead used
`streamlit.testing.v1.AppTest` headlessly against the real Postgres test
database: all three new/changed pages (`04_Customers.py`,
`17_ExecutiveDashboard.py`, `18_AnalystDashboard.py`) were run with a real
authenticated session and seeded data (customer, health score, churn
prediction, action catalog, revenue-risk snapshot), including actually
selecting a customer in the Customer 360 dropdown to exercise every panel
(health trend, churn risk, CLV, recommendations, campaign history, timeline)
render path — zero exceptions. This is not a substitute for a human
clicking through the app in a real browser, which the user should still do
before treating this milestone as UI-complete.

## Consequences

- M14 (AI Business Copilot) can cite the same facade methods this
  milestone's dashboards read from — its "grounded, no fabricated numbers"
  requirement is the same constraint decision 1 already enforces here, just
  phrased for a chat interface instead of a dashboard.
- Any future milestone needing a customer's campaign history or event
  timeline (e.g. a PDF Customer Report in M15) reuses
  `CampaignMemberRepository.list_for_customer` and
  `CustomerTimelineRepository.list_for_customer` directly — both are now
  general-purpose reads, not Customer-360-specific.
