# ADR-0013: Milestone 12 ROI simulator decisions

**Status:** Accepted
**Date:** 2026-07-25

## Context

Milestone 12 delivers the ROI Simulator (FR-ROI, ARCHITECTURE.md section
3.15): a what-if tool that estimates a retention campaign's cost, revenue
saved, and ROI — in three bands — *before* the campaign is built, and lets
that estimate become the seed for an actual draft campaign. It sits between
Recommendations/Campaigns (M10/M11, which act on individual customers) and
the campaign itself (which commits budget and enrolls a cohort).

## Decisions

1. **`simulate()` is a pure function (`roi/simulation.py`) over resolved
   `(mrr, churn_probability)` pairs — no repository access, no Decimal
   rounding surprises hidden inside a service.** Each cohort member's
   expected contribution to "customers retained" is `churn_probability ×
   uplift` — the same per-customer expectation convention
   `expected_net_value` already uses for a single recommendation candidate
   (`recommendations/scoring.py`), just summed across a whole cohort instead
   of scored for one customer. This kept the exit criterion ("ROI math
   verified against hand-computed fixtures, including break-even uplift")
   satisfiable with plain arithmetic fixtures
   (`tests/unit/test_roi_simulation.py`), no service or DB needed.

2. **Three bands are fixed multipliers on the base uplift — pessimistic
   0.5×, expected 1.0×, optimistic 1.5×, each capped at 1.0** — not a
   statistically derived confidence interval on the historical success
   rate. A confidence interval would need per-bucket variance tracking
   `action_effectiveness` doesn't store (only `attempts`/`successes`); adding
   it would be a second, uncertain estimation layer on top of a tool whose
   own premise is "explore what-if," not "forecast with a stated interval."
   Fixed multipliers are transparent, deterministic, and match the level of
   rigor the rest of the simulator uses (see decision 3).

3. **The default uplift (FR-ROI-01) aggregates across *every*
   segment/risk-band bucket recorded for the chosen action** — new
   `ActionEffectivenessRepository.list_for_action`, summed into one
   `bayesian_success_rate(total_attempts, total_successes, catalog_default)`
   call. The simulator asks "what if we ran this action against this
   cohort," a coarser question than a single recommendation candidate's
   segment-specific score (M10 keys effectiveness by exact
   `(value_tier, risk_band)` because it scores one real customer); one
   aggregate number is the right grain for a cohort that may span many
   segments. With zero attempts anywhere, this returns exactly the catalog's
   `default_success_prob` — the same "regress to the prior" behavior used
   everywhere else in the codebase.

4. **`to_campaign` builds the `Campaign` entity directly rather than calling
   `CampaignService.create_campaign`.** Every service in this codebase opens
   exactly one unit of work per use case (ADR-0011 decision 1); a
   service-to-service call would open a second, unrelated transaction
   mid-flight. `campaigns/service.py::create_campaign` was refactored to
   extract its entity-construction and DTO-building logic into two module-
   level pure functions — `build_campaign` and `campaign_to_dto` (renamed
   from the private `_to_dto`) — that both `CampaignService.create_campaign`
   and `RoiSimulatorService.to_campaign` call, each inside its own
   transaction. The converted campaign's `budget` is set to the scenario's
   *expected*-band `campaign_cost` (fixed cost + cost-per-customer × cohort
   size) — a reasonable starting number the campaign owner can still edit
   before submitting for approval; it always starts in `DRAFT`.

5. **`campaigns.simulation_id` (deferred at M11, ADR-0012) is added now as
   migration 0019** — the incremental-column pattern (ADR-0006): the column
   couldn't exist before `roi_scenarios` (migration 0018) did.
   `CreateCampaignRequest` gained an optional `simulation_id` field threaded
   through `build_campaign`, so both the plain-UI path (`None`) and the
   scenario-conversion path (the scenario's id) share the same constructor.

6. **A scenario is a frozen point-in-time snapshot, not a live query.**
   `RoiScenario.inputs`/`results` store the *serialized* `ScenarioRequest`/
   `ScenarioResultDTO` (via `model_dump(mode="json")`), reconstructed with
   `model_validate` on read. Saved scenarios stay comparable even if the
   underlying action catalog or effectiveness data changes later — the same
   reasoning ADR-0010 applied to CLV/revenue-risk snapshots.

7. **`ROI_SIMULATE` is one permission covering every simulator method**
   (simulate/save/list/compare/convert), granted to
   `{Admin, Executive, Analyst, Campaign Manager}` — everyone except
   Read-only. ARCHITECTURE.md section 17.3 lists "ROI simulator" as a single
   matrix row with no sub-action split, unlike Campaigns (which splits
   manage vs. approve); the simulator's own actions are all exploratory or
   scenario-authoring, not the kind of approval gate campaigns need.

8. **`resolve_cohort` (M11's private `CampaignService._resolve_cohort`) was
   promoted to a shared module, `features/customers/cohort.py`.** Both
   `CampaignService.activate` and `RoiSimulatorService.simulate` need to
   turn a `CustomerFilter` into a concrete customer list, paginating at
   `MAX_PAGE_SIZE`; this is the same "extract a private static method into a
   shared pure-ish helper module" move `segmentation/lookup.py` made for
   `customer_value_tier` in M11.

## Consequences

- M13 (Dashboards & Customer 360) can surface saved ROI scenarios and their
  outcomes as one more read-only view; no new write path is needed there.
- Any future change to how uplift bands are derived (e.g. a real confidence
  interval once `action_effectiveness` tracks variance) only touches
  `roi/simulation.py`'s `BAND_MULTIPLIERS` and the aggregation in
  `RoiSimulatorService._default_uplift` — the DTO shape
  (`bands: tuple[BandResultDTO, ...]`) does not need to change.
- `build_campaign`/`campaign_to_dto` being public, shared functions means
  any future feature that also needs to spin up a draft campaign (e.g. a
  bulk "convert all high-value scenarios" tool) reuses them the same way,
  without a new service-to-service call.
