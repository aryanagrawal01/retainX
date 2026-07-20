# ADR-0005: Milestone 4 feature registry decisions

**Status:** Accepted
**Date:** 2026-07-20

## Context

Milestone 4 in the plan is "Data Profiling & Feature Registry". Data profiling
was delivered early in M3 (ADR-0004), so M4 focuses on the feature registry,
feature-snapshot storage, and the as-of leakage guard. These decisions refine
ARCHITECTURE.md sections 9.4, 15.2, and 15.3.

## Decisions

1. **The registry is a tuple of `FeatureDefinition`s with pure compute
   functions — the single source of truth (FR-FE-03).** Each function has the
   signature `(FeatureInputs, as_of: datetime) -> float | None` and reads only
   the source rows the repository supplies. Training (M7) will import the same
   registry; there is no second implementation. `compute_all` maps the
   registry over one customer's inputs.

2. **fs_v1 is 27 features** across RFM, tenure/contract, usage, support,
   payments, commercial events, and voice (NPS). Two features (`last_nps`,
   `nps_trend`) return `None`/JSON null when the signal is absent, since a
   missing NPS is genuinely unknown rather than zero; models impute these in
   M7. "Days since" features return a large finite sentinel (`NEVER = 9999`)
   when the event never occurred, which reads as "very stale".

3. **The leakage guard is enforced in two layers.** The repository's
   `load_inputs(org_id, as_of)` filters every source table to strictly before
   the cutoff in SQL (`< as_of` for datetime columns, `< as_of.date()` for date
   columns). The feature functions additionally use half-open windows
   `[as_of - Nd, as_of)`, so an event exactly at the cutoff never counts. Both
   are unit-tested; the SQL filter is integration-tested.

4. **Feature sourcing is one repository, six queries, no N+1.**
   `SqlFeatureSourceRepository.load_inputs` runs one query per source table for
   the whole org, groups events by customer in Python, and returns one
   `FeatureInputs` per customer. Rows are lightweight value objects (not ORM
   entities), so computation is pure and free of detached-instance hazards.

5. **Snapshots are immutable and versioned.** A run inserts one
   `feature_snapshots` row per customer with a single `computed_at` and
   `feature_set_version`; it never updates prior rows, preserving history for
   reproducibility (FR-FE-02). `feature_snapshots` gets the same RLS treatment
   as every other business table (migration 0004).

6. **Permissions.** `FEATURE_COMPUTE` = {admin, analyst} (matches §17.3 "Run
   scoring / health / segmentation"); `FEATURE_VIEW` = all roles (feature
   values feed the customer 360 that every role can see).

7. **`usage_slope_90d` uses a least-squares fit over daily counts.** The pure
   `linear_slope` helper is exhaustively unit-tested with hand-computed values;
   the feature is tested for the empty case and trend direction, since the
   90-point series makes an exact hand value impractical.

## Consequences

- M7's churn/CLV training assembles its as-of training set by calling the same
  registry with historical cutoffs — no feature logic is duplicated.
- Adding or changing a feature is a single edit in `registry.py` plus its
  hand-computed test; `feature_set_version` is bumped when the set changes so
  old snapshots and models remain interpretable.
