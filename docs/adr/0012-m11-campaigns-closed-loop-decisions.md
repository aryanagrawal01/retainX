# ADR-0012: Milestone 11 campaigns and closed-loop learning decisions

**Status:** Accepted
**Date:** 2026-07-25

## Context

Milestone 11 delivers the Campaign Planner and Closed-Loop Learning
(FR-CAM, FR-CLL, ARCHITECTURE.md sections 3.14/3.16). This is where RetainX
stops being a read-only recommendation engine and starts executing:
recommendations become campaigns, campaigns run through an approval
workflow, per-customer outcomes are tracked, and — the actual "loop" —
those outcomes feed back into both `action_effectiveness` (M10's
Bayesian success-rate prior, consumed on the next recommendation run) and
the customer's own churn label (consumed by the next model retraining run).

## Decisions

1. **Campaign lifecycle is a `StateMachine[CampaignStatus]`
   (`campaigns/lifecycle.py`), reusing the exact pattern `ImportJobStatus`
   established in M3** — a declarative transition table plus one shared
   `_transition` helper in the service, rather than bespoke if/else checks
   per action. `REJECTED` resubmits directly back to `PENDING_APPROVAL`, not
   through `DRAFT` — a rejected campaign's cohort/action/budget are still
   valid, only the approval decision needs to be redone.

2. **`CAMPAIGN_APPROVE` is granted to `{ADMIN, EXECUTIVE}`, deliberately a
   different role pair than `CAMPAIGN_MANAGE`'s `{ADMIN, CAMPAIGN_MANAGER}`.**
   Per FR-CAM-03 ("approval workflow honoring business rules, e.g. VIP
   cohort requires approver with Executive/Admin role") and UC-09, the
   Campaign Manager who builds and submits a campaign is never the same
   role that approves it. Requiring Executive/Admin approval on *every*
   campaign is a superset of "VIP campaigns need escalation" — it satisfies
   the requirement without needing per-campaign conditional routing based on
   cohort value tier; that finer-grained routing is not required by any FR
   and is not implemented.

3. **Member baselines (`baseline_churn_prob`, `baseline_mrr`) are frozen
   exactly once, at `activate()`, from the customer's latest churn
   prediction and current MRR** — never recomputed afterward. Realized lift
   (FR-CLL-02) is only meaningful measured against what the customer looked
   like *when targeted*, not their current (possibly already-improving)
   state. Cohort resolution paginates through `CustomerRepository.search`
   at `MAX_PAGE_SIZE` (200) per page rather than a single unbounded fetch —
   `PageRequest` hard-caps at 200 (`core/pagination.py`), so an earlier draft
   that requested one 5000-row page failed `ValidationError` on every
   activation regardless of cohort size; this was a real bug, not just a
   test artifact (see Bugs below).

4. **The closed loop writes to two independent places, both already reads
   from earlier milestones, rather than a new "labeled outcomes" table:**
   - `action_effectiveness` (M10, `ActionEffectivenessRepository.record_outcome`):
     get-or-create the row keyed by `(action_id, VALUE segment scheme,
     value_tier, risk_band)` — the same key `RecommendationService` already
     reads — increment `attempts`/`successes`, recompute the Bayesian rate.
     `value_tier` comes from `segmentation/lookup.py::customer_value_tier`
     (refactored out of M10's private `_value_tier` so both the
     recommendation scorer and the campaign closed loop share one
     implementation) and `risk_band` is recomputed from the *frozen baseline*
     probability, not the customer's current one.
   - `customers.churned_at`/`status` (FR-CLL-04, `_apply_outcome_label`):
     a `CHURNED` outcome sets `churned_at` to the outcome-recording date
     (idempotent — never overwrites an earlier date) and flips `status` to
     `CustomerStatus.CHURNED`. This is the exact field
     `churn/training.py::build_dataset` already reads to derive labels, so a
     campaign-confirmed churn becomes a training-eligible negative-turned-
     positive example on the next retraining run with no new table or
     migration. A `RETAINED` outcome needs no write: the customer already
     carries no `churned_at`, which is precisely the "survived the
     observation window" negative label once the horizon elapses.

5. **`record_outcomes_bulk` is a lighter-weight alternative to a full CSV
   bulk-import pipeline** — `Mapping[member_id, outcome]` in, applies the
   same per-member effectiveness/label update as `record_outcome`, one
   audit entry for the whole batch. ARCHITECTURE.md's UC-10 mentions "bulk
   import outcomes" as one path to record outcomes at scale; building a
   second full import-job pipeline (column mapping, validation, dry-run)
   identical in shape to M3's customer importer for a single
   `member_id -> outcome` mapping would be pure duplication for no
   additional capability. If a CSV-driven bulk path is ever needed, it can
   parse into this same `Mapping` and call `record_outcomes_bulk` in one
   transaction.

## Bugs found and fixed (real, not just test artifacts)

1. **`CampaignService.create_campaign` built its return DTO before
   `uow.commit()`.** `Campaign.created_at` is a PostgreSQL `server_default`
   (`TimestampMixin`) — it does not exist on the Python object until the row
   is actually inserted. Every other entity that exposes `created_at` in its
   DTO (e.g. `ImportJobDTO`) builds the DTO *after* `commit()`; this one
   call site built it before, so every real `create_campaign` call raised a
   Pydantic `ValidationError` (`created_at` required, got `None`). In-memory
   test fakes never caught this because `InMemoryCampaignRepository.add()`
   stamps `created_at` immediately, which a real session does not. Caught by
   the new tenant-isolation test against real PostgreSQL; fixed by moving
   the `_to_dto(...)` call after `uow.commit()`.

2. **FR-CLL-04 ("outcomes become churn labels for future model retraining")
   was documented but not implemented** — an earlier draft of this file's
   module docstring asserted the label update happened "via the normal
   customer-status update path, not duplicated here," but no code path
   actually wrote to `customers.churned_at`/`status` from a campaign
   outcome. Implemented as `_apply_outcome_label` (decision 4) and covered
   by both a harness unit test and a real-Postgres integration test
   (`test_campaign_closed_loop.py`); the docstring now describes what the
   code actually does.

3. **`_COHORT_PAGE_SIZE` originally 5000** — see decision 3. Fixed to loop
   at `MAX_PAGE_SIZE` (200) per page.

## Consequences

- M12 (ROI Simulator) reads the same `action_effectiveness` table this
  milestone writes to derive its three-band estimates, and its
  scenario-to-campaign conversion (`to_campaign`) creates a `Campaign` row
  the same way `create_campaign` does — `simulation_id` provenance is the
  only schema change M12 needs to add (already deferred there per the
  incremental-column precedent, ADR-0006).
- The full closed-loop path — recommend → campaign → approve → activate →
  outcome → effectiveness update → **changed next-run recommendation
  score** — is exercised end to end against real PostgreSQL in
  `test_campaign_closed_loop.py::test_retained_outcome_raises_next_run_recommendation_score`,
  satisfying M11's stated exit criterion directly rather than by inference
  from separate unit tests.
- Any future milestone that wants outcome-driven churn labels to also
  retrain automatically (rather than requiring an admin to trigger
  `train_model` again) would hook a job off `AuditAction.CAMPAIGN_MEMBER_OUTCOME_RECORDED`
  — not implemented here; M11 only guarantees the label exists at that
  point, not that retraining is scheduled.
