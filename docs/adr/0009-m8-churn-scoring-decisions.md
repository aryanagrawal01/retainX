# ADR-0009: Milestone 8 churn scoring / inference decisions

**Status:** Accepted
**Date:** 2026-07-23

## Context

Milestone 8 delivers churn **inference**: loading the production model and
scoring customers, storing versioned predictions, a batch pipeline, a per-
customer view, and an org-level risk dashboard (FR-CP-02, FR-DASH). This is the
scoring half that ADR-0008 deferred from the architecture's M7. These decisions
refine ARCHITECTURE.md sections 15.5 and 9.4. (Root cause / SHAP / CLV / revenue-
at-risk are the architecture's own M9 and are out of scope here.)

## Decisions

1. **Scoring consumes stored feature snapshots only — never recomputes.** A
   scoring run loads the current production model from the registry, deserializes
   its artifact from the org-partitioned file store, and scores each customer
   from their latest `FeatureSnapshot` (FR-FE-03). **Feature-set version
   compatibility is verified before scoring**: a snapshot whose
   `feature_set_version` differs from the model's is skipped in a batch (counted)
   and raises `IncompatibleFeatureSetError` for a single-customer score. The
   model artifact carries the exact feature order it was trained on, so inputs
   are always vectorized identically to training (shared `feature_row`).

2. **`churn_predictions` is created with only the M8-relevant columns.** Per the
   incremental-column pattern (ADR-0006), migration 0008 adds `probability`,
   `predicted_churn`, `risk_band`, and provenance — `model_id` (FK), plus
   denormalized `model_version`, `feature_set_version`, `feature_snapshot_id`,
   and `scoring_run_id` — with a `prediction_metadata` JSONB. Denormalizing the
   versions makes every prediction a **self-describing, immutable, reproducible
   record** of exactly what produced it. `shap_values`, `reason_codes`, and
   `confidence` from §9.4 belong to the root-cause milestone and are added there,
   not now. The table has ENABLE + FORCE RLS like every business table.

3. **Predictions are append-only history.** Each run inserts new rows; nothing is
   overwritten. "Latest" is the max-`predicted_at` row per customer (DISTINCT
   ON); history is the ordered list. The dashboard reads the latest per customer.

4. **Batch scoring is deterministic and idempotent.** The model is deterministic,
   so a given (model, snapshot) always yields the same probability. Idempotency
   is enforced by skipping any customer whose latest prediction already used the
   same `model_id` **and** `feature_snapshot_id` — re-running over unchanged data
   creates no new rows, while a newer snapshot (or a newly promoted model)
   triggers a re-score. A run reports scored / skipped-unchanged / skipped-
   incompatible counts.

5. **Fixed risk-band thresholds and decision threshold.** Bands use the §15.5
   defaults (low < 0.25 ≤ medium < 0.50 ≤ high < 0.75 ≤ critical) as module
   constants; the predicted class is churn at probability ≥ 0.50. Org-configurable
   thresholds, calibrated **confidence**, and **SHAP** drivers are deliberately
   deferred (confidence/SHAP are the root-cause milestone's remit); a simple
   `feature_completeness` signal is stored in `prediction_metadata` in the
   meantime.

6. **A dedicated `ChurnScoringService`, separate from the training
   `ChurnService`.** Training and inference have distinct concerns and RBAC, so
   they are separate cohesive services; together they realize the architecture's
   ChurnService surface (`score_all`, `get_prediction`, at-risk queue via the
   summary). New permissions `PREDICTION_VIEW` (all roles) and `PREDICTION_RUN`
   (Admin/Analyst), and a `predictions.computed` audit action, gate and record
   every run.

## Consequences

- The root-cause milestone extends `churn_predictions` with SHAP top-N,
  reason codes, and calibrated confidence, and adds org-level driver aggregation;
  nothing about how scoring loads/persists changes.
- Revenue-at-risk (a later milestone) multiplies each customer's stored churn
  probability by their recurring revenue — it consumes these predictions
  directly.
- Because predictions denormalize model + feature-set version and reference the
  exact snapshot scored, every dollar figure downstream is traceable to the
  precise model and data that produced it.
